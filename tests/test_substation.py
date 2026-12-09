"""Finite-UA consumer physics and conservative integrated PTES feedback."""

import json
from math import exp

import numpy as np
import pytest
import yaml

from enersyslab.config import Controls, Plant, load_configuration, read_yaml
from enersyslab.results import read_trace
from enersyslab.simulation import build_simulation
from enersyslab.solar_routing import route_substation_network
from enersyslab.substation import AggregateSubstation
from tests.test_demand_profile import write_demand
from tests.test_solar_routing import PROJECT, fixture_scenario
from tests.test_thermal_system import synthetic_case


def test_equal_capacity_counterflow_and_full_load():
    station = AggregateSubstation(4180, 303.15, 4180)
    # NTU=1, Cr=1 -> effectiveness=1/2, capacity=83.6 kW.
    returned, delivered, unmet, capacity = station.evaluate(
        343.15, 1, 4180, 50000
    )
    assert capacity == pytest.approx(83600)
    assert (delivered, unmet) == (50000, 0)
    assert returned == pytest.approx(343.15 - 50000 / 4180)
    assert 4180 * (343.15 - returned) == pytest.approx(delivered)


def test_unequal_capacity_low_supply_and_zero_flow():
    station = AggregateSubstation(10000, 308.15, 20000)
    primary = 4180
    ratio, ntu = primary / 20000, 10000 / primary
    epsilon = (1 - exp(-ntu * (1 - ratio))) / (
        1 - ratio * exp(-ntu * (1 - ratio))
    )
    returned, delivered, unmet, capacity = station.evaluate(
        313.15, 1, 4180, 100000
    )
    assert capacity == pytest.approx(epsilon * primary * 5)
    assert delivered == capacity
    assert unmet == pytest.approx(100000 - capacity)
    assert 308.15 < returned < 313.15
    assert station.evaluate(303.15, 1, 4180, 100000) == (303.15, 0, 100000, 0)
    assert station.evaluate(343.15, 0, 4180, 100000) == (343.15, 0, 100000, 0)
    assert station.evaluate(343.15, 1, 4180, 0)[1:3] == (0, 0)


@pytest.mark.parametrize(
    "flow,cp,demand",
    [
        (-1, 4180, 1),
        (1, 0, 1),
        (1, 4180, -1),
        (float("nan"), 4180, 1),
        (1, 4180, float("inf")),
    ],
)
def test_invalid_runtime_inputs(flow, cp, demand):
    with pytest.raises(ValueError):
        AggregateSubstation(10000, 308.15, 20000).evaluate(
            333.15, flow, cp, demand
        )


def station_assembly():
    """Hold network generation fixed while testing consumer feedback."""
    plant = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    plant["components"]["boiler"] = dict(
        kind="heat_generator",
        model="biomass_boiler_simple",
        medium="water",
        parameters=dict(nominal_heat_power_kw=500.0, efficiency=0.85),
    )
    if plant["components"].pop("boiler_2", None) is not None:
        plant["connections"] = [
            dict(edge, **{"from": "boiler.outlet"})
            if edge["from"] == "boiler_2.outlet"
            else edge
            for edge in plant["connections"]
            if edge["to"] != "boiler_2.inlet"
        ]
    # Preserve the mixed buffer while isolating the station/valve response.
    plant["components"]["buffer"] = read_yaml(
        PROJECT / "plant_tempelhof_direct_buffer.yaml"
    )["components"]["buffer"]
    # These legacy valve/return tests deliberately retain fixed circulation.
    pump = plant["components"]["network_supply_pump"]["parameters"]
    pump.pop("minimum_mass_flow_kg_per_s")
    pump.pop("maximum_mass_flow_kg_per_s")
    controls = read_yaml(PROJECT / "controls_tempelhof_solar_70.yaml")
    controls["controllers"]["pellet"] = dict(
        model="boiler_supply",
        actuator="boiler",
        enabled=True,
        maximum_temperature_deg_c=80.0,
    )
    return plant, controls


def configuration():
    raw_plant, raw_controls = station_assembly()
    plant = Plant.model_validate(raw_plant)
    controls = Controls.model_validate(raw_controls)
    controls.validate_for(plant)
    return plant, controls


@pytest.mark.parametrize("demand", [0, 100000, 600000])
@pytest.mark.parametrize("boiler", [True, False])
def test_network_closes_with_actual_supply(demand, boiler):
    plant, controls = configuration()
    controls.controllers["pellet"].enabled = boiler
    rates, streams = route_substation_network(
        plant,
        controls,
        (313.15, 321.55, 321.55, 293.15),
        273.15,
        0,
        demand,
        333.15,
        buffer_capacity_per_second=1e6,
    )
    assert rates["demand"] == rates["delivered"] + rates["unmet"]
    supply = rates["network_supply_temperature_k"]
    returned = rates["network_return_temperature_k"]
    flow = rates["network_mass_flow_kg_per_s"]
    assert flow * 4180 * (supply - returned) == pytest.approx(
        rates["delivered"], abs=1e-5
    )
    assert rates["delivered"] <= demand
    assert streams[1][1] == pytest.approx(returned)  # Cold buffer is bypassed.
    if boiler and demand == 600000:
        assert rates["ptes_discharge"] > 0
        assert returned < 318.15  # Prescribed historical return was 45 C.
    if not boiler and demand:
        assert supply < 333.15
        if demand == 600000:
            assert rates["unmet"] > 0


@pytest.mark.parametrize("hot", [310.25, 310.5])
def test_ptes_valve_throttles_at_minimum_discharge_lift(hot):
    plant, controls = configuration()
    controls.controllers["pellet"].enabled = False
    rates, streams = route_substation_network(
        plant,
        controls,
        (hot, hot, hot, 293.15),
        273.15,
        0,
        100000,
        333.15,
        buffer_capacity_per_second=836000,
    )
    station = AggregateSubstation(100000, 308.15, 40000)
    primary = 8 * 4180
    conductance = station.conductance(8, 4180)
    returned = hot - controls.routing.discharge_margin_k
    # Independent exchanger/network balance with the valve at its minimum
    # admissible temperature lift. Full flow would overheat this return.
    expected = conductance * (returned - 308.15) / (1 - conductance / primary)
    assert 0 < streams[1][0] < 8
    assert streams[1][1] == pytest.approx(returned, abs=1e-10)
    assert rates["ptes_discharge"] == pytest.approx(expected, abs=1e-5)
    assert rates["delivered"] == pytest.approx(expected, abs=1e-5)
    assert streams[1][0] * 4180 * (hot - streams[1][1]) == pytest.approx(
        expected, abs=1e-5
    )
    supply = rates["network_supply_temperature_k"]
    actual_return, delivered, unmet, _ = station.evaluate(
        supply, 8, 4180, 100000
    )
    assert actual_return == pytest.approx(returned, abs=1e-10)
    assert delivered == pytest.approx(rates["delivered"], abs=1e-6)
    assert unmet == pytest.approx(rates["unmet"], abs=1e-6)


def test_yaml_ptes_discharge_threshold_balances_and_replays(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    path = fixture_scenario(tmp_path, cold=True)
    raw_plant, raw_controls = station_assembly()
    raw_controls["controllers"]["pellet"]["enabled"] = False
    plant_path = tmp_path / "plant.yaml"
    controls_path = tmp_path / "controls.yaml"
    plant_path.write_text(yaml.safe_dump(raw_plant))
    controls_path.write_text(yaml.safe_dump(raw_controls))
    scenario = read_yaml(path)
    scenario.update(
        plant=str(plant_path),
        controls=str(controls_path),
        duration_s=900.0,
        solver={"initial_dt_s": 75.0, "max_dt_s": 75.0},
    )
    scenario["initial_state"]["ptes"]["temperatures_deg_c"] = [37.35] * 10
    scenario["initial_state"]["buffer"]["temperature_deg_c"] = 20.0
    write_demand(
        tmp_path / "demand.csv",
        [[i * 3600, 100000, 333.15, 318.15] for i in range(3)],
    )
    path.write_text(yaml.safe_dump(scenario))
    runtime = build_simulation(*load_configuration(path))
    balances = runtime.run().export(tmp_path / "run")
    assert all(v["within_tolerance"] for v in balances.values()), balances
    trace = read_trace(tmp_path / "run/consumers.csv")
    assert np.all(trace["delivered_power_w"][1:] > 0)
    assert np.all(trace["unmet_power_w"][1:] > 0)
    first = runtime.scope.read()[1].copy()
    before = runtime.storage.snapshot()
    runtime.storage.buffer(75)
    assert runtime.storage.step(900, 75)[0]
    runtime.storage.revert()
    assert runtime.storage.snapshot() == before
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[1], first)


@pytest.mark.parametrize(
    "parameter", ["ua_w_per_k", "secondary_capacity_rate_w_per_k"]
)
def test_yaml_rejects_nonpositive_design(parameter):
    raw = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    raw["components"]["consumers"]["parameters"][parameter] = 0.0
    with pytest.raises(ValueError):
        Plant.model_validate(raw)


def test_yaml_integrated_return_changes_ptes_discharge_and_balances(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    path = fixture_scenario(tmp_path, cold=True)
    scenario = read_yaml(path)
    scenario.update(
        controls=str(PROJECT / "controls_tempelhof_solar_70.yaml"),
        duration_s=900.0,
        solver={"initial_dt_s": 75.0, "max_dt_s": 75.0},
    )
    scenario["initial_state"]["ptes"]["temperatures_deg_c"] = [48.4] * 10
    write_demand(
        tmp_path / "demand.csv",
        [[i * 3600, 600000, 333.15, 318.15] for i in range(3)],
    )
    _, raw_controls = station_assembly()
    controls_path = tmp_path / "controls.yaml"
    controls_path.write_text(yaml.safe_dump(raw_controls))
    scenario["controls"] = str(controls_path)
    results = {}
    for secondary in (35.0, 45.0):
        plant, _ = station_assembly()
        plant["components"]["consumers"]["parameters"][
            "secondary_return_temperature_deg_c"
        ] = secondary
        plant_path = tmp_path / f"plant_{secondary}.yaml"
        plant_path.write_text(yaml.safe_dump(plant))
        scenario["plant"] = str(plant_path)
        path.write_text(yaml.safe_dump(scenario))
        runtime = build_simulation(*load_configuration(path))
        output = tmp_path / f"run_{secondary}"
        balances = runtime.run().export(output)
        assert all(v["within_tolerance"] for v in balances.values()), balances
        trace = read_trace(output / "consumers.csv")
        summary = json.loads((output / "routing_summary.json").read_text())
        results[secondary] = summary, trace
        assert np.all(trace["mass_flow_kg_per_s"][1:] == 8)
        assert np.all(trace["return_temperature_k"][1:] > secondary + 273.15)
        assert summary["demand"] == pytest.approx(600000 * 900 / 3.6e9)
        assert summary["delivered"] + summary["unmet"] == pytest.approx(
            summary["demand"]
        )
        # A second run starts with clean state and energy counters.
        before = runtime.storage.snapshot()
        energies = runtime.storage.routing_energies.copy()
        runtime.storage.buffer(75)
        assert runtime.storage.step(900, 75)[0]
        runtime.storage.revert()
        assert runtime.storage.snapshot() == before
        np.testing.assert_array_equal(
            runtime.storage.routing_energies, energies
        )
        first = runtime.scope.read()[1].copy()
        runtime.run()
        np.testing.assert_array_equal(runtime.scope.read()[1], first)
    cold, warm = results[35.0][0], results[45.0][0]
    assert cold["ptes_discharge"] > warm["ptes_discharge"]
    assert cold["delivered"] > warm["delivered"]
    assert cold["final_layers_deg_c"][-1] < warm["final_layers_deg_c"][-1]


@pytest.mark.parametrize("house", [False, True])
def test_same_consumer_ports_in_single_storage_runtime(tmp_path, house):
    path = synthetic_case(tmp_path, house=house)
    plant_path = tmp_path / "plant.yaml"
    raw = read_yaml(plant_path)
    load = raw["components"]["consumers"]
    load["model"] = "aggregate_heat_substation"
    load["parameters"].update(
        ua_w_per_k=10000.0,
        secondary_return_temperature_deg_c=30.0,
        secondary_capacity_rate_w_per_k=10000.0,
    )
    plant_path.write_text(yaml.safe_dump(raw))
    runtime = build_simulation(*load_configuration(path))
    balances = runtime.run().export(tmp_path / "run")
    assert all(v["within_tolerance"] for v in balances.values()), balances


@pytest.mark.parametrize("demand", [0, 1000, 171255.67633832738, 900000])
def test_station_selects_bounded_flow_at_setpoint(demand):
    station = AggregateSubstation(100000, 308.15, 40000)
    flow = station.operating_flow(333.15, 4180, demand, 0.5, 8)
    if demand == 0:
        assert flow == 0
    elif demand == 1000:
        assert flow == 0.5
    elif demand == 900000:
        assert flow == 8
        assert station.evaluate(333.15, flow, 4180, demand)[2] > 0
    else:
        assert 0.5 < flow < 8
        assert station.evaluate(333.15, flow, 4180, demand)[
            3
        ] == pytest.approx(demand, abs=1e-6)
        assert station.evaluate(333.15, flow - 0.001, 4180, demand)[2] > 0


@pytest.mark.parametrize(
    "low,high", [(0, 8), (1, 0), (9, 8), (1, 9), (None, 8), (1, None)]
)
def test_yaml_rejects_invalid_network_pump_range(low, high):
    raw = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    raw["components"]["network_supply_pump"]["parameters"].update(
        minimum_mass_flow_kg_per_s=low, maximum_mass_flow_kg_per_s=high
    )
    with pytest.raises(ValueError):
        Plant.model_validate(raw)


def test_yaml_rejects_unsupported_variable_pump():
    raw = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    raw["components"]["solar_pump"]["parameters"].update(
        minimum_mass_flow_kg_per_s=1, maximum_mass_flow_kg_per_s=8
    )
    with pytest.raises(ValueError, match="routed substation load_pump"):
        Plant.model_validate(raw)
