"""Synthetic acceptance for two-field direct heat and the existing buffer."""

from pathlib import Path

import numpy as np
import pytest
import yaml

from enersyslab.config import Controls, Plant, load_configuration, read_yaml
from enersyslab.simulation import build_simulation
from enersyslab.solar_routing import route_heat
from tests.test_demand_profile import write_demand
from tests.test_thermal_system import synthetic_case

PROJECT = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"


def configuration():
    plant = Plant.model_validate(
        read_yaml(PROJECT / "plant_tempelhof_direct_buffer.yaml")
    )
    controls = Controls.model_validate(
        read_yaml(PROJECT / "controls_tempelhof_direct_buffer.yaml")
    )
    controls.validate_for(plant)
    return plant, controls


def test_direct_priority_and_combined_cap():
    plant, controls = configuration()
    rates, streams, left = route_heat(
        plant,
        controls.routing,
        (323.15, 343.15, 343.15, 323.15),
        298.15,
        1200,
        250000,
        333.15,
        318.15,
    )
    assert rates["existing_direct"] > 0
    assert rates["new_direct"] > 0
    assert rates["existing_direct"] + rates["new_direct"] == 250000
    assert left == 0
    assert rates["buffer_discharge"] == rates["ptes_discharge"] == 0
    assert rates["new_charge"] > 0
    flow, inlet = streams[0]
    assert flow * 4180 * (inlet - 323.15) == pytest.approx(rates["new_charge"])
    assert (
        flow
        <= plant.components["solar_pump"].parameters["mass_flow_kg_per_s"]
        + 1e-12
    )


def test_charge_below_network_temperature():
    plant, controls = configuration()
    # Legacy fixed-flow mode remains available when no bounds are configured.
    controls.routing.field_flows = {}
    rates, _, _ = route_heat(
        plant,
        controls.routing,
        (293.15, 293.15, 293.15, 293.15),
        293.15,
        400,
        100000,
        333.15,
        308.15,
    )
    assert rates["existing_outlet_temperature_k"] < 335.15
    assert rates["new_outlet_temperature_k"] < 335.15
    assert rates["existing_direct"] == rates["new_direct"] == 0
    assert rates["existing_charge"] > 0
    assert rates["new_charge"] > 0
    assert rates["buffer_discharge"] == rates["ptes_discharge"] == 0


def test_buffer_precedes_ptes_and_temperature_assumptions():
    plant, controls = configuration()
    args = (
        plant,
        controls.routing,
        (323.15, 343.15, 343.15, 343.15),
        273.15,
        0,
        100000,
        333.15,
        318.15,
    )
    rates, _, left = route_heat(*args)
    assert rates["buffer_discharge"] == 100000
    assert rates["ptes_discharge"] == left == 0
    controls.routing.discharge_margin_k = 30
    rates, _, left = route_heat(*args)
    assert rates["buffer_discharge"] == rates["ptes_discharge"] == 0
    assert left == 100000


def fixture_scenario(tmp_path, *, cold=False):
    path = synthetic_case(tmp_path, house=True)
    scenario = read_yaml(PROJECT / "scenarios/tempelhof_direct_buffer.yaml")
    scenario.update(
        plant=str(PROJECT / "plant_tempelhof_direct_buffer.yaml"),
        controls=str(PROJECT / "controls_tempelhof_direct_buffer.yaml"),
        duration_s=10800.0,
        weather={"weather_csv": "weather.csv", "solar_csv": "solar.csv"},
        demand_csv="demand.csv",
        solver={"initial_dt_s": 5000.0, "max_dt_s": 5000.0},
    )
    if cold:
        scenario["initial_state"] = {
            "ptes": {
                "temperatures_deg_c": [20.0] * 10,
                "ground_temperature_deg_c": 10.0,
            },
            "buffer": {"temperature_deg_c": 20.0},
        }
    write_demand(
        tmp_path / "demand.csv",
        [[i * 3600, 100000, 353.15, 318.15] for i in range(3)],
    )
    path.write_text(yaml.safe_dump(scenario))
    return path


def test_yaml_pellet_fallback_balances_reset_and_rollback(
    tmp_path, monkeypatch
):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.tes_1d import ProbeSimulation

    plant, scenario = load_configuration(fixture_scenario(tmp_path, cold=True))
    monkeypatch.chdir(tmp_path)
    runtime = build_simulation(plant, scenario)
    old = runtime.simulation
    # Exercise PathSim hourly-event backtracking with both stores.
    runtime.simulation = ProbeSimulation(
        runtime.storage,
        old.blocks,
        old.connections,
        events=old.events,
        Solver=type(old.engine),
        log=False,
        dt=5000,
        dt_max=5000,
    )
    original = runtime.storage.snapshot

    def snapshot():
        return dict(
            original(),
            buffer_temperature=runtime.storage.buffer_temperature,
            routing_energies=runtime.storage.routing_energies.tolist(),
        )

    runtime.storage.snapshot = snapshot
    balances = runtime.run().export(tmp_path / "run")
    assert all(v["within_tolerance"] for v in balances.values())
    times, first = runtime.scope.read()
    channels = runtime.storage.channels

    def energy(name):
        return first[channels.index(f"routing_{name}_energy_j")]

    first_hour = np.flatnonzero(times <= 3600)[-1]
    assert energy("pellet")[first_hour] == pytest.approx(100000 * 3600)
    assert energy("buffer_discharge")[first_hour] == 0
    assert energy("ptes_discharge")[first_hour] == 0
    assert energy("existing_direct")[-1] > 0
    assert energy("new_charge")[-1] > 0
    rejected = [a for a in runtime.simulation.attempts if not a["accepted"]]
    assert rejected
    assert all(a["before"] == a["after"] for a in rejected)
    assert first.shape[0] == len(set(channels))
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[1], first)


def test_invalid_routing_configuration():
    plant, controls = configuration()
    controls.routing = None
    with pytest.raises(ValueError, match="requires routing"):
        controls.validate_for(plant)
    plant, controls = configuration()
    plant.components["existing_collectors"].model = "biomass_boiler_simple"
    with pytest.raises(ValueError, match="roles"):
        controls.validate_for(plant)


def test_serial_storage_preheating_cannot_duplicate_temperature_lift():
    plant, controls = configuration()
    rates, streams, left = route_heat(
        plant,
        controls.routing,
        (323.15, 323.15, 323.15, 323.15),
        273.15,
        0,
        100000,
        333.15,
        318.15,
    )
    assert rates["buffer_discharge"] == pytest.approx(100000 / 3)
    assert rates["ptes_discharge"] == 0
    assert streams[1][0] == 0
    assert left == pytest.approx(200000 / 3)


@pytest.mark.parametrize("ua", [0.0, 15.0])
def test_existing_mixed_model_constant_exchanger_power(ua):
    from enersyslab.models import MixedWaterTank

    tank = MixedWaterTank(15, 1000, 4180, ua)
    final = tank.constant_power_temperature(3600, 323.15, 10000, 293.15)
    if ua:
        equivalent = tank.constant_inlet_temperature(
            3600, 323.15, (), 293.15 + 10000 / ua
        )
    else:
        equivalent = 323.15 + 3600 * 10000 / tank.capacity_j_per_k
    assert final == pytest.approx(equivalent)


def test_two_saved_variants_compare_with_identical_synthetic_forcing(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    import runpy

    path = fixture_scenario(tmp_path, cold=True)
    source = read_yaml(path)
    source["solver"] = {"initial_dt_s": 75.0, "max_dt_s": 75.0}
    source["duration_s"] = 7200.0
    path.write_text(yaml.safe_dump(source))
    variant = tmp_path / "variant"
    build_simulation(*load_configuration(path)).run().export(variant)
    plant = read_yaml(PROJECT / "plant_stratified.yaml")
    # Preserve the historical single-store topology for this regression.
    plant["components"]["ptes"] = read_yaml(
        PROJECT / "plant_tempelhof_solar_70.yaml"
    )["components"]["ptes"]
    # Compare both variants on the same synthetic ten-layer grid.
    plant["components"]["ptes"]["parameters"]["layers"] = 10
    plant_path = tmp_path / "baseline_plant.yaml"
    plant_path.write_text(yaml.safe_dump(plant))
    source.update(
        plant=str(plant_path),
        controls=str(PROJECT / "controls.yaml"),
    )
    source["initial_state"].pop("buffer")
    source["inputs"].pop("buffer")
    path.write_text(yaml.safe_dump(source))
    baseline = tmp_path / "baseline"
    build_simulation(*load_configuration(path)).run().export(baseline)
    compare = runpy.run_path(
        PROJECT.parents[2] / "scripts/compare_tempelhof_direct_buffer.py"
    )["compare"]
    report = compare(baseline, variant, tmp_path / "comparison")
    assert all(report["forcing_checks"].values())
    assert report["solites_reference_percent"] == 70.7
    assert (tmp_path / "comparison/ptes_comparison.png").is_file()
    import json

    manifest = json.loads((variant / "manifest.json").read_text())
    manifest["hashes"][manifest["scenario"]["demand_csv"]] = "wrong"
    (variant / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="boundaries differ"):
        compare(baseline, variant, tmp_path / "bad-comparison")


def test_hot_buffer_cannot_block_direct_field_operation():
    plant, controls = configuration()
    rates, _, _ = route_heat(
        plant,
        controls.routing,
        (323.15, 343.15, 343.15, 363.15),
        298.15,
        1200,
        250000,
        333.15,
        318.15,
    )
    assert rates["existing_direct"] > 0
    assert rates["existing_charge"] == 0
    assert rates["existing_direct"] + rates["new_direct"] <= 250000


def test_direct_and_charging_share_field_fraction():
    from enersyslab.models import collector_power

    plant, controls = configuration()
    rates, _, _ = route_heat(
        plant,
        controls.routing,
        (293.15, 333.15, 293.15, 293.15),
        298.15,
        1200,
        50000,
        333.15,
        318.15,
    )
    parameters = plant.components["existing_collectors"].parameters
    direct_full = collector_power(parameters, 1200, 318.15, 298.15)
    charge_full = collector_power(parameters, 1200, 293.15, 298.15)
    fraction = rates["existing_direct"] / direct_full
    assert 0 < fraction < 1
    assert rates["existing_charge"] == pytest.approx(
        (1 - fraction) * charge_full
    )
