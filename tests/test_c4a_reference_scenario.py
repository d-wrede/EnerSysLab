"""Protect the independent C4 plant and its deliberate C3 differences."""

from pathlib import Path

import pytest

from enersyslab.modular_config import (
    ModularConfiguration,
    RoutedForcing,
    load_modular,
)
from enersyslab.pellet import BoilerState, boiler_interval

ROOT = Path(__file__).parents[1] / "projects/schloss_tempelhof"
ENTRY = ROOT / "scenarios/solar_70_reference.yaml"
BASELINE = (
    Path(__file__).parents[1]
    / "tests/fixtures/tempelhof_legacy/scenarios"
    / "modular_solar_70_engineering.yaml"
)


def test_reference_integrates_c4_without_changing_c3_design():
    reference = load_modular(ENTRY)
    baseline = load_modular(BASELINE)
    for name in ("ptes", "buffer", "network_supply_pump", "solar_pump"):
        assert (
            reference.plant.components[name] == baseline.plant.components[name]
        )
    for name in ("boiler", "boiler_2"):
        parameters = reference.plant.components[name].parameters
        assert parameters["nominal_heat_power_w"] == 250000
        assert parameters["minimum_load_efficiency"] == 0.9
        assert parameters["nominal_efficiency"] == 0.9
    collector = reference.plant.components["collectors"].parameters
    assert collector["reference_area_m2"] == 3020
    assert collector["reference_area_basis"] == "gross"
    assert (
        reference.controls.assemblies["thermal"].controllers["pellet"].model
        == "buffer_cascade"
    )
    for name in ("buffer", "boiler", "boiler_2"):
        assert (
            reference.scenario.initial_state[name]
            == baseline.scenario.initial_state[name]
        )
    soil = reference.scenario.initial_state["ptes"]
    assert soil.ground_temperature_k == 303.15
    assert baseline.scenario.initial_state["ptes"].ground_temperatures_k == [
        [303.15] * 10 for _ in range(10)
    ]
    assert reference.scenario.max_dt_s == 300
    assert "benchmarks" not in ENTRY.read_text()


@pytest.mark.parametrize("name", ["boiler", "boiler_2"])
@pytest.mark.parametrize("power", [75000, 100000, 162500, 250000])
def test_stationary_efficiency_and_startup_are_separate(name, power):
    parameters = load_modular(ENTRY).plant.components[name].parameters
    running, actual = boiler_interval(
        parameters, BoilerState(mode=2), power, 300
    )
    assert actual == power
    assert running.useful_energy_j / running.fuel_energy_j == pytest.approx(
        0.9
    )
    starting, actual = boiler_interval(parameters, BoilerState(), power, 900)
    assert starting.starts == 1
    assert starting.start_loss_energy_j == 18e6
    assert actual * 900 == pytest.approx(power * 300)
    assert starting.fuel_energy_j == pytest.approx(power * 300 / 0.9 + 18e6)


@pytest.mark.parametrize("irradiance,demand", [(0, 600000), (800, 30000)])
def test_reference_synthetic_cold_and_solar_intervals(
    irradiance, demand, monkeypatch
):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.modular_runtime import build_modular

    data = load_modular(ENTRY).model_dump()
    scenario = data["scenario"]
    scenario["duration_s"] = 1800
    scenario["sources"] = {}
    scenario["storage_inputs"]["ptes"].update(
        ambient_temperature_source="constant", ambient_temperature_k=293.15
    )
    scenario["inputs"]["thermal"] = [
        RoutedForcing(
            time_s=0,
            irradiance_w_per_m2=irradiance,
            heat_demand_w=demand,
        ).model_dump()
    ]
    if irradiance:
        from enersyslab.routed_assembly import RoutedAssembly
        from enersyslab.solar import PlaneIrradiance

        original = RoutedAssembly.hold

        def hold(self, *args):
            original(self, *args)
            self.irradiance = PlaneIrradiance(irradiance, 0, 0)

        monkeypatch.setattr(RoutedAssembly, "hold", hold)
    runtime = build_modular(ModularConfiguration.model_validate(data))
    result = runtime.run()["assemblies"]["thermal"]
    assert result["passed"]
    for gate in result["balances"].values():
        assert abs(gate["residual_j"]) <= gate["tolerance_j"]
    assert result["accepted_intervals"] >= 6
    assert result["energies_j"]["delivered"] > 0
    if irradiance:
        assert result["energies_j"]["ptes_charge"] > 0
    else:
        assert result["energies_j"]["pellet"] > 0
