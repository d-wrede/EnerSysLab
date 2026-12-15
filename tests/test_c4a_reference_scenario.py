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
BASELINE = ROOT / "scenarios/modular_solar_70_engineering.yaml"


def test_reference_preserves_c3_except_stationary_boiler_efficiency():
    reference = load_modular(ENTRY)
    baseline = load_modular(BASELINE)
    expected = baseline.model_dump()
    for name in ("boiler", "boiler_2"):
        parameters = expected["plant"]["components"][name]["parameters"]
        parameters.update(minimum_load_efficiency=0.9, nominal_efficiency=0.9)
    # Human-readable inputs must normalize to the existing SI basis.
    assert reference.plant.model_dump() == expected["plant"]
    assert reference.controls == baseline.controls
    # Uniform soil uses the supported scalar initializer in the new YAML.
    soil = expected["scenario"]["initial_state"]["ptes"]
    assert soil["ground_temperatures_k"] == [[303.15] * 10 for _ in range(10)]
    soil.update(ground_temperature_k=303.15, ground_temperatures_k=None)
    assert reference.scenario.model_dump() == expected["scenario"]
    assert reference.scenario.max_dt_s == 300
    assert "benchmarks" not in ENTRY.read_text()
    for section in ("plants", "controls"):
        assert (
            "benchmarks/"
            not in (ROOT / section / "solar_70_reference.yaml").read_text()
        )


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
def test_reference_synthetic_cold_and_solar_intervals(irradiance, demand):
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
