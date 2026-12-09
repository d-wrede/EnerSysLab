"""Stationary pipe physics and routed YAML acceptance."""

import json
from math import exp

import numpy as np
import pytest
import yaml

from enersyslab.config import (
    Controls,
    Plant,
    Scenario,
    load_configuration,
    read_yaml,
)
from enersyslab.pipes import ThermalPipe
from enersyslab.results import read_result_json, read_trace
from enersyslab.simulation import build_simulation
from enersyslab.solar_routing import PIPE_NAMES, route_heat
from tests.test_solar_routing import PROJECT, fixture_scenario


def test_stationary_pipe_limits_and_enthalpy():
    pipe = ThermalPipe(400, 0.3, 283.15)
    assert pipe.evaluate(353.15, 0, 4180) == (353.15, 0)
    assert ThermalPipe(400, 0, 283.15).evaluate(353.15, 2, 4180) == (353.15, 0)
    outlet, loss = pipe.evaluate(353.15, 2, 4180)
    assert outlet == pytest.approx(283.15 + 70 * exp(-120 / (2 * 4180)))
    assert loss == pytest.approx(2 * 4180 * (353.15 - outlet))
    assert pipe.evaluate(273.15, 2, 4180)[1] < 0
    assert pipe.evaluate(353.15, 1e-12, 4180)[0] == pytest.approx(283.15)


@pytest.mark.parametrize("flow,cp", [(-1, 4180), (1, 0), (float("nan"), 4180)])
def test_invalid_inputs(flow, cp):
    with pytest.raises(ValueError):
        ThermalPipe(400, 0.3, 283.15).evaluate(353.15, flow, cp)


def configuration():
    plant = Plant.model_validate(
        read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    )
    controls = Controls.model_validate(
        read_yaml(PROJECT / "controls_tempelhof_solar_70.yaml")
    )
    controls.validate_for(plant)
    return plant, controls


def test_shared_pipes_conserve_heat_and_use_actual_flow():
    plant, controls = configuration()
    rates, _, _ = route_heat(
        plant,
        controls.routing,
        (293.15, 333.15, 313.15, 293.15),
        298.15,
        1200,
        250000,
        333.15,
        318.15,
    )
    assert rates["new_direct"] > 0
    assert rates["new_charge"] > 0
    for name in PIPE_NAMES:
        inlet = rates[f"{name}_inlet_temperature_k"]
        flow = rates[f"{name}_mass_flow_kg_per_s"]
        outlet, loss = ThermalPipe(
            **plant.components[name].parameters
        ).evaluate(inlet, flow, 4180)
        assert rates[f"{name}_outlet_temperature_k"] == pytest.approx(outlet)
        assert rates[f"{name}_loss_power_w"] == pytest.approx(loss)
    cold = rates["solar_return_pipe_outlet_temperature_k"]
    hot = rates["solar_supply_pipe_inlet_temperature_k"]
    assert rates["new_collector"] == pytest.approx(flow * 4180 * (hot - cold))
    assert rates["new_collector"] == pytest.approx(
        rates["new_direct"]
        + rates["new_charge"]
        + rates["existing_charge"]
        + sum(rates[f"{n}_loss"] for n in PIPE_NAMES)
    )


def test_supply_pipe_blocks_incompatible_receiver():
    plant, controls = configuration()
    for name in PIPE_NAMES:
        plant.components[name].parameters["linear_loss_w_per_m_k"] = 100.0
    rates, _, _ = route_heat(
        plant,
        controls.routing,
        (323.15, 343.15, 343.15, 323.15),
        298.15,
        1200,
        250000,
        333.15,
        318.15,
    )
    assert rates["new_direct"] == rates["new_charge"] == 0
    for name in PIPE_NAMES:
        assert rates[f"{name}_mass_flow_kg_per_s"] == 0
        assert rates[f"{name}_loss_power_w"] == 0


@pytest.mark.parametrize("buffer", [293.15, 362.15, 363.15])
@pytest.mark.parametrize("buffer_limit", [0.0, 1000.0, float("inf")])
def test_common_field_charges_receivers_without_duplicate_production(
    buffer,
    buffer_limit,
):
    plant, controls = configuration()
    rates, streams, remaining = route_heat(
        plant,
        controls.routing,
        (293.15, 333.15, 313.15, buffer),
        298.15,
        1200,
        250000,
        333.15,
        318.15,
        buffer_charge_limit=buffer_limit,
    )
    assert (
        sum(c.kind == "solar_thermal" for c in plant.components.values()) == 1
    )
    assert rates["existing_direct"] == 0
    assert 0 <= rates["existing_charge"] <= buffer_limit
    assert rates["new_charge"] > 0
    assert rates["new_collector"] == pytest.approx(
        rates["new_direct"]
        + rates["new_charge"]
        + rates["existing_charge"]
        + sum(rates[f"{name}_loss"] for name in PIPE_NAMES)
    )
    flow, inlet = streams[0]
    assert flow * 4180 * (inlet - 293.15) == pytest.approx(rates["new_charge"])
    if buffer == 293.15 and buffer_limit == float("inf"):
        assert rates["existing_charge"] > 0
        branch_flow = rates["existing_charge_mass_flow_kg_per_s"]
        outlet = rates["existing_charge_outlet_temperature_k"]
        assert branch_flow * 4180 * (outlet - buffer) == pytest.approx(
            rates["existing_charge"]
        )
    else:
        assert rates["existing_charge"] == 0


@pytest.mark.parametrize("coefficient", [0.0, 0.3])
def test_tempelhof_piped_yaml_run(tmp_path, coefficient):
    pytest.importorskip("thermal_energy_storage_model")
    path = fixture_scenario(tmp_path, cold=True)
    plant = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    scenario = read_yaml(path)
    scenario["initial_state"]["buffer"] = {"temperatures_deg_c": [20.0] * 5}
    plant["components"]["ptes"]["parameters"]["layers"] = len(
        scenario["initial_state"]["ptes"]["temperatures_deg_c"]
    )
    for name in PIPE_NAMES:
        plant["components"][name]["parameters"]["linear_loss_w_per_m_k"] = (
            coefficient
        )
    plant_path = tmp_path / "plant.yaml"
    plant_path.write_text(yaml.safe_dump(plant))
    scenario = read_yaml(path)
    scenario["initial_state"]["buffer"] = {"temperatures_deg_c": [20.0] * 5}
    scenario.update(
        plant=str(plant_path),
        controls=str(PROJECT / "controls_tempelhof_solar_70.yaml"),
        solver={"initial_dt_s": 75.0, "max_dt_s": 75.0},
    )
    path.write_text(yaml.safe_dump(scenario))
    runtime = build_simulation(*load_configuration(path))
    directory = tmp_path / "run"
    balances = runtime.run().export(directory)
    assert all(v["within_tolerance"] for v in balances.values()), balances
    summary = read_result_json(directory / "routing_summary.json")
    manifest = json.loads((directory / "manifest.json").read_text())
    for name in PIPE_NAMES:
        trace = read_trace(directory / f"{name}.csv")
        reported = summary["pipes"][name]
        assert reported["maximum_mass_flow_kg_per_s"] == max(
            trace["mass_flow_kg_per_s"]
        )
        assert 0 < reported["maximum_mass_flow_kg_per_s"] <= 15.0
        assert reported["cumulative_loss_j"] == pytest.approx(
            sum(trace["dt_s"] * trace["loss_power_w"])
        )
        if coefficient:
            assert reported["cumulative_loss_j"] > 0
        else:
            assert abs(reported["cumulative_loss_j"]) < 1e-5
        assert (
            manifest["results"][name]["channels"]["mass_flow_kg_per_s"]["unit"]
            == "kg/s"
        )


@pytest.mark.parametrize("demand", [0.0, 250000.0])
@pytest.mark.parametrize("buffer", [293.15, 363.15])
def test_closed_shared_charge_branch_preserves_direct_heat(demand, buffer):
    plant, controls = configuration()
    rates, streams, _ = route_heat(
        plant,
        controls.routing,
        (293.15, 333.15, 313.15, buffer),
        298.15,
        1200,
        demand,
        333.15,
        318.15,
        ptes_charge_enabled=False,
    )
    assert rates["new_charge"] == rates["existing_charge"] == 0
    assert rates["new_charge_mass_flow_kg_per_s"] == 0
    assert streams[0][0] == 0
    assert rates["new_direct"] == pytest.approx(demand)
    assert rates["new_collector"] == pytest.approx(
        rates["new_direct"] + sum(rates[f"{name}_loss"] for name in PIPE_NAMES)
    )
    if not demand:
        assert rates["new_mass_flow_kg_per_s"] == 0


def test_minimum_solar_flow_switch_retries_without_committing_state():
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.solar_routing import RoutedStorage
    from enersyslab.adapters.tes_1d_coupled import (
        CircuitCouplingError,
        TwoCircuitStorage,
    )

    scenario = Scenario.model_validate(
        read_yaml(PROJECT / "scenarios/tempelhof_solar_70.yaml")
    )
    plant, controls = configuration()
    plant.components["buffer"].model = "mixed_water_tank"
    plant.components["buffer"].parameters = dict(volume_m3=15, ua_w_per_k=15)
    # Preserve the linear-model switch point of this historical regression.
    collector = plant.components["collectors"]
    collector.model = "simple_collector"
    collector.parameters = dict(
        aperture_area_m2=2718.0, optical_efficiency=0.78, loss_w_per_m2_k=3.5
    )
    # Keep the prescribed return boundary of this switching regression.
    consumer = plant.components["consumers"]
    consumer.model = "synthetic_heating_demand"
    for name in (
        "ua_w_per_k",
        "secondary_return_temperature_k",
        "secondary_capacity_rate_w_per_k",
    ):
        consumer.parameters.pop(name)
    # Synthetic warm pit with a colder bottom, sharing the return header
    # with discharge. Irradiance puts charging just above its minimum flow.
    scenario.initial_state["ptes"] = {
        "temperatures_k": [327.15, 324.15, 322.15, 321.15] + [320.65] * 6,
        "ground_temperature_k": 303.15,
    }
    scenario.initial_state["buffer"] = {"temperature_k": 324.6}
    storage = RoutedStorage(
        plant,
        scenario,
        controls,
        lambda time: (276.0, 258.0, 200000.0, 333.15, 324.0),
    )
    initial_energy = storage.model.get_stored_energy(storage.committed)
    before = storage.snapshot()
    storage.buffer(75)
    storage.ptes_charge_attempted = False
    # The unspecialized Newton solve has no consistent switched branch.
    with pytest.raises(CircuitCouplingError, match="time_s=0, dt_s=75"):
        TwoCircuitStorage.step(storage, 0, 75)
    assert storage.snapshot() == before

    storage.buffer(75)
    assert storage.step(0, 75)[0]
    assert storage.ptes_charge_blocked
    assert storage.pending_routing[1]["new_charge"] == 0
    assert storage.pending_routing[1]["ptes_discharge"] > 0
    candidate = storage.candidate.state.temperatures.copy()
    ground = storage.candidate.state.loss_state.copy()
    final_energy = storage.trial_model.get_stored_energy(
        storage.candidate.state
    )
    powers = storage.interval_data[0]
    assert final_energy - initial_energy == pytest.approx(
        75 * (powers[0] - powers[3] - storage.candidate.Q_loss), abs=1e-3
    )
    # Simulate PathSim rejecting this successful local trial: neither water,
    # soil, buffer, controller state nor energy counters may be committed.
    storage.revert()
    assert not storage.ptes_charge_blocked
    assert storage.snapshot() == before
    storage.buffer(75)
    assert storage.step(0, 75)[0]
    np.testing.assert_array_equal(
        storage.candidate.state.temperatures, candidate
    )
    np.testing.assert_array_equal(storage.candidate.state.loss_state, ground)
    storage.sample(75, 75)
    assert storage.committed.time == 75
    storage.buffer(75)
    assert not storage.ptes_charge_blocked
