"""Empirical circulation selects flow, never overwrites physical return."""

import pytest

from enersyslab.substation import AggregateSubstation, circulation_command

PARAMETERS = dict(
    ua_w_per_k=1e6,
    secondary_return_temperature_k=308.15,
    secondary_capacity_rate_w_per_k=1e6,
    flow_strategy="return_signal",
)


@pytest.mark.parametrize(
    "demand,reference,expected",
    [
        (100000, 323.15, 100000 / 41800),
        (250000, 318.15, 250000 / 62700),
        (500000, 323.15, 8),
        (0, 323.15, 0),
    ],
)
def test_direct_flow_and_energy(demand, reference, expected):
    command = circulation_command(
        PARAMETERS, 333.15, 4180, demand, 0.5, 8, return_reference=reference
    )
    assert command.mass_flow_kg_per_s == pytest.approx(expected)
    station = AggregateSubstation(1e6, 308.15, 1e6)
    returned, delivered, unmet, _ = station.evaluate(
        333.15, expected, 4180, demand
    )
    assert delivered + unmet == demand
    assert expected * 4180 * (333.15 - returned) == pytest.approx(delivered)
    if demand and not command.pump_limited:
        assert returned == pytest.approx(reference)
    assert command.pump_limited == (demand == 500000)


def test_curve_edges_and_exclusive_sources():
    p = dict(
        PARAMETERS,
        flow_strategy="return_curve",
        outdoor_temperatures_k=[261.15, 273.15, 283.15, 293.15],
        return_temperatures_k=[318.15, 320.15, 322.15, 325.15],
    )
    for outdoor, expected in [(250, 318.15), (267.15, 319.15), (300, 325.15)]:
        c = circulation_command(
            p, 333.15, 4180, 100000, 0.5, 8, outdoor=outdoor
        )
        assert c.return_reference_temperature_k == pytest.approx(expected)
    with pytest.raises(ValueError):
        circulation_command(
            p,
            333.15,
            4180,
            100000,
            0.5,
            8,
            outdoor=273.15,
            return_reference=320,
        )


def test_low_supply_ua_and_invalid_lift():
    c = circulation_command(
        PARAMETERS, 310, 4180, 100000, 0.5, 8, return_reference=320
    )
    assert c.invalid_temperature_lift
    assert c.mass_flow_kg_per_s == 8
    for supply, ua in [(300, 1e6), (333.15, 100)]:
        station = AggregateSubstation(ua, 308.15, 1e6)
        returned, delivered, unmet, capacity = station.evaluate(
            supply, 8, 4180, 100000
        )
        assert delivered == capacity
        assert unmet > 0
        assert 8 * 4180 * (supply - returned) == pytest.approx(delivered)


def test_existing_strategy_unchanged():
    p = dict(PARAMETERS, flow_strategy="minimum_flow")
    station = AggregateSubstation(1e6, 308.15, 1e6)
    assert circulation_command(
        p, 333.15, 4180, 100000, 0.5, 8
    ).mass_flow_kg_per_s == station.operating_flow(
        333.15, 4180, 100000, 0.5, 8
    )


@pytest.mark.parametrize("enabled", [True, False])
def test_routed_curve_preserves_actual_enthalpy(enabled):
    from enersyslab.config import Controls, Plant
    from enersyslab.solar_routing import route_substation_network
    from tests.test_substation import station_assembly

    raw, controls = station_assembly()
    raw["components"]["network_supply_pump"]["parameters"].update(
        minimum_mass_flow_kg_per_s=0.5, maximum_mass_flow_kg_per_s=8
    )
    raw["components"]["consumers"]["parameters"].update(
        flow_strategy="return_curve",
        outdoor_temperatures_deg_c=[-12, 0, 10, 20],
        return_temperatures_deg_c=[45, 47, 49, 52],
    )
    controls["controllers"]["pellet"]["enabled"] = enabled
    plant = Plant.model_validate(raw)
    rates, _ = route_substation_network(
        plant,
        Controls.model_validate(controls),
        (313.15, 321.55, 321.55, 293.15),
        283.15,
        0,
        100000,
        333.15,
        buffer_capacity_per_second=1e6,
    )
    assert rates["network_return_reference_temperature_k"] == pytest.approx(
        322.15
    )
    assert rates["network_mass_flow_kg_per_s"] == pytest.approx(
        100000 / (4180 * 11)
    )
    assert rates["delivered"] == pytest.approx(
        rates["network_mass_flow_kg_per_s"]
        * 4180
        * (
            rates["network_supply_temperature_k"]
            - rates["network_return_temperature_k"]
        )
    )


@pytest.mark.parametrize(
    "points",
    [
        ([273.15], [320.15]),
        ([273.15, 273.15], [320.15, 321.15]),
        ([273.15, 283.15], [320.15]),
        ([273.15, float("nan")], [320.15, 321.15]),
    ],
)
def test_configuration_rejects_invalid_curves(points):
    from enersyslab.config import SubstationParameters
    from tests.test_substation import station_assembly

    raw, _ = station_assembly()
    from enersyslab.config import Plant

    plant = Plant.model_validate(raw)
    parameters = dict(
        plant.components["consumers"].parameters,
        flow_strategy="return_curve",
        outdoor_temperatures_k=points[0],
        return_temperatures_k=points[1],
    )
    with pytest.raises(ValueError):
        SubstationParameters.model_validate(parameters)


def test_curve_skips_minimum_flow_search(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError(
            "Empirical flow must not search exchanger conductance"
        )

    monkeypatch.setattr(AggregateSubstation, "operating_flow", forbidden)
    circulation_command(
        PARAMETERS, 333.15, 4180, 100000, 0.5, 8, return_reference=323.15
    )


def test_supervisor_consumes_existing_return_requirement():
    from dataclasses import replace

    from enersyslab.pellet import BoilerState
    from enersyslab.routing_supervisor import (
        RoutingLimits,
        RoutingRequirements,
        RoutingState,
        RoutingSupervisor,
    )
    from tests.test_routing_supervisor import assembly, observations

    design, routing, control, _ = assembly()
    station = design.station.model_copy(deep=True)
    station.parameters["flow_strategy"] = "return_signal"
    supervisor = RoutingSupervisor(
        replace(design, station=station), routing, control
    )
    candidate = supervisor.network_interval(
        observations(),
        RoutingRequirements(100000, 333.15, 323.15),
        RoutingState(),
        RoutingLimits(1e6),
        (BoilerState(), BoilerState()),
        5,
    )
    assert candidate.rates["network_return_reference_temperature_k"] == 323.15
    assert candidate.network.mass_flow_kg_per_s == pytest.approx(
        100000 / 41800
    )
