"""Deterministic production equivalence and independent thermal balances."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from enersyslab.config import Component, SolarRoutingControl
from enersyslab.heat_supply import cascade_interval
from enersyslab.modular_config import load_modular
from enersyslab.pellet import BoilerState
from enersyslab.routing_supervisor import (
    RoutingComponents,
    RoutingLimits,
    RoutingObservations,
    RoutingRequirements,
    RoutingState,
    RoutingSupervisor,
)
from enersyslab.solar_routing import route_heat, route_substation_network
from enersyslab.substation import substation

CP = 4180.0
ROOT = Path(__file__).parents[1]


def component(kind, model, **parameters):
    return Component(
        kind=kind, model=model, medium="water", parameters=parameters
    )


def assembly(*, split=False, piped=True, quadratic=False):
    config = load_modular(ROOT / "examples/modular_heat_supply/scenario.yaml")
    # Deliberately arbitrary identities; only explicit role bindings matter.
    assets = dict(
        roof=component(
            "solar_thermal",
            "simple_collector",
            aperture_area_m2=100,
            optical_efficiency=0.8,
            loss_w_per_m2_k=1,
        ),
        circulation=component(
            "pump", "prescribed_mass_flow", mass_flow_kg_per_s=1
        ),
        branch=component(
            "pump", "prescribed_mass_flow", mass_flow_kg_per_s=0.5
        ),
        pipe=component(
            "thermal_pipe",
            "stationary_thermal_pipe",
            length_m=10,
            linear_loss_w_per_m_k=0.2,
            ambient_temperature_k=293.15,
        ),
    )
    if quadratic:
        assets["roof"] = component(
            "solar_thermal",
            "quadratic_collector",
            reference_area_m2=100,
            reference_area_basis="aperture",
            eta_0=0.8,
            a1_w_per_m2_k=1,
            a2_w_per_m2_k2=0.01,
        )
    design = RoutingComponents(
        solar_collector=assets["roof"],
        solar_pump=assets["circulation"],
        buffer_charge_pump=assets["branch"],
        buffer_discharge_pump=assets["branch"],
        network_pump=config.plant.components["network_pump"],
        station=config.plant.components["station"],
        boilers=tuple(
            config.plant.components[n] for n in ("lead", "follower")
        ),
        specific_heat_j_per_kg_k=CP,
        supply_pipe=assets["pipe"] if piped else None,
        return_pipe=assets["pipe"] if piped else None,
        buffer_collector=assets["roof"] if split else None,
    )
    routing = SolarRoutingControl(
        field_flows={
            name: dict(
                minimum_mass_flow_kg_per_s=0.1,
                maximum_mass_flow_kg_per_s=1 if name == "new" else 0.5,
            )
            for name in ("new", "existing")
        }
    )
    supervisor = RoutingSupervisor(design, routing, config.controls.cascade)
    return design, routing, config.controls.cascade, supervisor


def observations(**updates):
    return replace(
        RoutingObservations(
            303.15, 303.15, 303.15, 303.15, 303.15, 303.15, 293.15, 1000
        ),
        **updates,
    )


def reference_plant(design):
    # Assemble the production reference independently of the new role adapter.
    components = dict(
        solar_pump=design.solar_pump,
        existing_pump=design.buffer_charge_pump,
        buffer_load_pump=design.buffer_discharge_pump,
        load_pump=design.network_pump,
        consumers=design.station,
        boiler=design.boilers[0],
    )
    if design.buffer_collector is None:
        components["collectors"] = design.solar_collector
    else:
        components.update(
            new_collectors=design.solar_collector,
            existing_collectors=design.buffer_collector,
        )
    if design.supply_pipe:
        components.update(
            solar_supply_pipe=design.supply_pipe,
            solar_return_pipe=design.return_pipe,
        )
    return SimpleNamespace(
        components=components,
        media={"water": SimpleNamespace(specific_heat_j_per_kg_k=CP)},
    )


@pytest.mark.parametrize(
    "split,piped", [(False, True), (True, True), (True, False)]
)
@pytest.mark.parametrize("case", ["direct", "buffer", "ptes", "forbidden"])
@pytest.mark.parametrize("quadratic", [False, True])
def test_routing_matches_production_and_conserves_receiver_heat(
    split, piped, case, quadratic
):
    design, routing, _, supervisor = assembly(
        split=split, piped=piped, quadratic=quadratic
    )
    obs = observations()
    req = RoutingRequirements(20000, 323.15, 303.15)
    limits = RoutingLimits(1e6)
    if case == "direct":
        limits = replace(
            limits, buffer_charge_power_w=0, ptes_charge_enabled=False
        )
    elif case == "buffer":
        obs = observations(
            buffer_discharge_temperature_k=313.15,
            buffer_charge_return_temperature_k=313.15,
            buffer_receiving_temperature_k=313.15,
        )
    elif case == "ptes":
        limits = replace(limits, buffer_charge_power_w=0)
    elif case == "forbidden":
        obs = observations(
            ptes_receiving_temperature_k=363.15,
            buffer_receiving_temperature_k=363.15,
        )
    state = RoutingState()
    candidate = supervisor.route(obs, req, state, limits)
    expected = route_heat(
        reference_plant(design),
        routing,
        obs.temperatures,
        obs.ambient_temperature_k,
        obs.irradiance_w_per_m2,
        req.heat_demand_w,
        req.supply_temperature_k,
        req.return_temperature_k,
        buffer_charge_limit=limits.buffer_charge_power_w,
        ptes_charge_enabled=limits.ptes_charge_enabled,
    )
    assert dict(candidate.rates) == expected[0]
    assert candidate.ptes_streams == expected[1]
    assert candidate.remaining_power_w == expected[2]
    r = candidate.rates
    assert r["new_direct"] + r["existing_direct"] == pytest.approx(
        req.heat_demand_w
    )
    assert r["buffer_discharge"] == r["ptes_discharge"] == 0
    if case == "buffer":
        assert r["existing_charge"] > 0
    elif case == "ptes":
        assert r["existing_charge"] == 0
        assert r["new_charge"] > 0
    else:
        assert r["new_charge"] == r["existing_charge"] == 0
    mass, inlet = candidate.ptes_streams[0]
    assert mass * CP * (
        inlet - obs.ptes_charge_return_temperature_k
    ) == pytest.approx(r["new_charge"])
    if not split:
        solar = r["new_collector"]
        sinks = r["new_direct"] + r["new_charge"] + r["existing_charge"]
        losses = r["solar_supply_pipe_loss"] + r["solar_return_pipe_loss"]
        assert solar == pytest.approx(sinks + losses, abs=1e-7)
        total = r["solar_supply_pipe_mass_flow_kg_per_s"]
        branches = sum(
            r[n]
            for n in (
                "new_direct_mass_flow_kg_per_s",
                "new_charge_mass_flow_kg_per_s",
                "existing_charge_mass_flow_kg_per_s",
            )
        )
        assert total == pytest.approx(branches, abs=1e-8)
        direct_mass = r["new_direct_mass_flow_kg_per_s"]
        buffer_mass = r["existing_charge_mass_flow_kg_per_s"]
        ptes_mass = r["new_charge_mass_flow_kg_per_s"]
        outlet = r["solar_supply_pipe_outlet_temperature_k"]
        assert direct_mass * CP * (
            outlet - req.return_temperature_k
        ) == pytest.approx(r["new_direct"], abs=1e-7)
        assert buffer_mass * CP * (
            outlet - obs.buffer_charge_return_temperature_k
        ) == pytest.approx(r["existing_charge"], abs=1e-7)
        assert ptes_mass * CP * (
            outlet - obs.ptes_charge_return_temperature_k
        ) == pytest.approx(r["new_charge"], abs=1e-7)
        if total:
            mixed = (
                direct_mass * req.return_temperature_k
                + buffer_mass * obs.buffer_charge_return_temperature_k
                + ptes_mass * obs.ptes_charge_return_temperature_k
            ) / total
            assert r["solar_return_pipe_inlet_temperature_k"] == pytest.approx(
                mixed, abs=1e-8
            )
    assert state == RoutingState()
    with pytest.raises(TypeError):
        candidate.rates["new_direct"] = -1


@pytest.mark.parametrize("dt,mode", [(5, 0), (20, 0), (5, 2)])
def test_network_preheat_actual_startup_and_production_reference(dt, mode):
    design, routing, control, supervisor = assembly()
    obs = observations(
        irradiance_w_per_m2=0,
        buffer_discharge_temperature_k=318.15,
        ptes_discharge_temperature_k=323.15,
    )
    req = RoutingRequirements(200000, 333.15, 318.15)
    limits = RoutingLimits(
        1e6, buffer_discharge_power_w=12000, ptes_discharge_power_w=20000
    )
    states = (BoilerState(mode=mode), BoilerState())
    actual = supervisor.network_interval(
        obs, req, RoutingState(), limits, states, dt
    )
    held = []

    def pellet(request):
        held.append(
            cascade_interval(
                tuple(c.parameters for c in design.boilers),
                states,
                request,
                control,
                dt,
            )
        )
        return held[-1].heat_power_w

    controls = SimpleNamespace(
        routing=routing,
        controllers={
            "owner": control.model_copy(update={"actuator": "boiler"})
        },
    )
    expected = route_substation_network(
        reference_plant(design),
        controls,
        obs.temperatures,
        obs.ambient_temperature_k,
        obs.irradiance_w_per_m2,
        req.heat_demand_w,
        req.supply_temperature_k,
        buffer_capacity_per_second=1e6,
        pellet_supply=pellet,
        buffer_discharge_limit=12000,
        ptes_discharge_limit=20000,
    )
    assert len(held) == 1
    assert actual.cascade == held[0]
    assert dict(actual.rates) == expected[0]
    assert actual.ptes_streams == expected[1]
    r = actual.rates
    assert 0 < r["buffer_discharge"] <= 12000
    assert 0 < r["ptes_discharge"] <= 20000
    assert r["network_boiler_request_power_w"] > 0
    assert r["delivered"] + r["unmet"] == req.heat_demand_w
    assert r["delivered"] == pytest.approx(
        r["buffer_discharge"]
        + r["ptes_discharge"]
        + actual.cascade.heat_power_w
    )
    flow = r["network_mass_flow_kg_per_s"]
    supply, returned = (
        r["network_supply_temperature_k"],
        r["network_return_temperature_k"],
    )
    assert flow * CP * (supply - returned) == pytest.approx(
        r["delivered"], abs=1e-7
    )
    result = substation(design.station).evaluate(
        supply, flow, CP, req.heat_demand_w
    )
    assert result[1] == pytest.approx(r["delivered"], abs=1e-6)
    mass, inlet = actual.ptes_streams[1]
    assert mass * CP * (
        obs.ptes_discharge_temperature_k - inlet
    ) == pytest.approx(r["ptes_discharge"])
    for before, after, power in zip(
        states, actual.cascade.states, actual.cascade.powers_w, strict=True
    ):
        assert after.useful_energy_j - before.useful_energy_j == pytest.approx(
            power * dt
        )
        assert after.fuel_energy_j == pytest.approx(
            after.useful_energy_j
            + after.start_loss_energy_j
            + after.combustion_loss_energy_j
        )
    if mode == 0 and dt == 5:
        assert actual.cascade.heat_power_w == 0
        assert actual.remaining_power_w > 0
        assert actual.cascade.states[0].mode == 1
    # Discard and retry from committed input; no controller/boiler advancement.
    assert (
        supervisor.network_interval(
            obs, req, RoutingState(), limits, states, dt
        )
        == actual
    )
    assert states == (BoilerState(mode=mode), BoilerState())


def test_storage_preheat_order_and_explicit_inventory_caps():
    _, _, _, supervisor = assembly()
    obs = observations(
        irradiance_w_per_m2=0,
        buffer_discharge_temperature_k=348.15,
        ptes_discharge_temperature_k=353.15,
    )
    req = RoutingRequirements(20000, 333.15, 303.15)
    limits = RoutingLimits(1e6)
    first = supervisor.route(obs, req, RoutingState(), limits)
    assert first.rates["buffer_discharge"] == 20000
    assert first.rates["ptes_discharge"] == first.remaining_power_w == 0
    capped = supervisor.route(
        obs,
        req,
        RoutingState(),
        replace(
            limits, buffer_discharge_power_w=8000, ptes_discharge_power_w=5000
        ),
    )
    assert capped.rates["buffer_discharge"] == 8000
    assert capped.rates["ptes_discharge"] == 5000
    assert capped.remaining_power_w == 7000


def test_explicit_hysteresis_state_and_design_snapshots():
    design, routing, control, supervisor = assembly()
    obs = observations(irradiance_w_per_m2=130)
    req = RoutingRequirements(20000, 323.15, 303.15)
    limits = RoutingLimits(
        1e6, buffer_charge_power_w=0, ptes_charge_enabled=False
    )
    cold = supervisor.route(obs, req, RoutingState(), limits)
    warm_state = RoutingState(solar_direct=True)
    warm = supervisor.route(obs, req, warm_state, limits)
    assert cold.rates["new_direct"] == 0
    assert warm.rates["new_direct"] > 0
    assert warm.state.solar_direct
    # An unaccepted candidate must never replace the committed hysteresis.
    assert supervisor.route(obs, req, RoutingState(), limits) == cold
    design.solar_collector.parameters["aperture_area_m2"] = 1
    routing.maximum_temperature_k = 300
    control.enabled = False
    assert supervisor.route(obs, req, warm_state, limits) == warm


@pytest.mark.parametrize("hot", [310.25, 310.5])
def test_station_discontinuous_ptes_branch_uses_existing_valve_solution(hot):
    design, routing, control, _ = assembly()
    pump = component("pump", "prescribed_mass_flow", mass_flow_kg_per_s=8)
    design = replace(design, network_pump=pump)
    control = control.model_copy(update={"enabled": False})
    supervisor = RoutingSupervisor(design, routing, control)
    obs = observations(
        irradiance_w_per_m2=0,
        ptes_discharge_temperature_k=hot,
        ptes_charge_return_temperature_k=hot,
        ptes_receiving_temperature_k=hot,
        buffer_discharge_temperature_k=293.15,
    )
    actual = supervisor.network_interval(
        obs,
        RoutingRequirements(100000, 333.15, 318.15),
        RoutingState(),
        RoutingLimits(836000),
        (BoilerState(), BoilerState()),
        5,
    )
    mass, inlet = actual.ptes_streams[1]
    assert 0 < mass < 8
    assert inlet == pytest.approx(hot - routing.discharge_margin_k, abs=1e-8)
    assert actual.network.delivered_power_w == pytest.approx(
        mass * CP * (hot - inlet), abs=1e-6
    )
    assert actual.network.unmet_power_w > 0


@pytest.mark.parametrize("demand", [0, 20000, 100000])
def test_common_field_station_and_named_network_observation(demand):
    _, _, _, supervisor = assembly()
    actual = supervisor.network_interval(
        observations(),
        RoutingRequirements(demand, 333.15, 318.15),
        RoutingState(),
        RoutingLimits(1e6),
        (BoilerState(), BoilerState()),
        5,
    )
    r, n = actual.rates, actual.network
    assert n.demand_power_w == demand
    assert n.delivered_power_w + n.unmet_power_w == pytest.approx(demand)
    assert n.delivered_power_w == pytest.approx(
        r["new_direct"]
        + r["existing_direct"]
        + r["buffer_discharge"]
        + r["ptes_discharge"]
        + actual.cascade.heat_power_w,
        abs=1e-7,
    )
    assert n.mass_flow_kg_per_s * CP * (
        n.supply_temperature_k - n.return_temperature_k
    ) == pytest.approx(n.delivered_power_w, abs=1e-6)
    assert r["new_collector"] == pytest.approx(
        r["new_direct"]
        + r["new_charge"]
        + r["existing_charge"]
        + r["solar_supply_pipe_loss"]
        + r["solar_return_pipe_loss"],
        abs=1e-7,
    )
    if demand == 0:
        assert n.mass_flow_kg_per_s == n.boiler_request_power_w == 0
        assert actual.cascade.states == (BoilerState(), BoilerState())


def test_invalid_role_and_limit_contracts_fail_early():
    design, routing, control, _ = assembly()
    with pytest.raises(ValueError, match="Both common"):
        replace(design, return_pipe=None)
    with pytest.raises(ValueError, match="common medium"):
        replace(
            design,
            station=design.station.model_copy(update={"medium": "other"}),
        )
    with pytest.raises(ValueError, match="finite and nonnegative"):
        RoutingLimits(float("nan"))
    with pytest.raises(ValueError, match="nonnegative"):
        RoutingLimits(1, buffer_charge_power_w=-1)
    with pytest.raises(ValueError, match="Heat demand"):
        RoutingRequirements(-1, 333.15, 318.15)
    with pytest.raises(ValueError, match="Irradiance"):
        observations(irradiance_w_per_m2=float("nan"))
    with pytest.raises(ValueError, match="exceeds design"):
        RoutingSupervisor(
            replace(design, solar_pump=design.buffer_charge_pump),
            routing,
            control,
        )
