"""Versioned YAML units normalize once to the existing SI contracts."""

from copy import deepcopy
from pathlib import Path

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
from enersyslab.simulation import build_simulation
from enersyslab.solar import sha256
from tests.test_thermal_system import PROJECT, synthetic_case

LEGACY = Path(__file__).parent / "fixtures/config_v0_1"


@pytest.mark.parametrize(
    ("name", "schema"),
    [
        ("plant.yaml", Plant),
        ("plant_stratified.yaml", Plant),
        ("controls.yaml", Controls),
        ("controls_ptes_comparison.yaml", Controls),
        ("scenarios/try_typical.yaml", Scenario),
        ("scenarios/try_mixed_comparison.yaml", Scenario),
        ("scenarios/try_stratified.yaml", Scenario),
    ],
)
def test_tempelhof_canonical_equivalence(name, schema):
    old = schema.model_validate(read_yaml(LEGACY / name))
    raw = read_yaml(PROJECT / name)
    unchanged = deepcopy(raw)
    new = schema.model_validate(raw)
    assert raw == unchanged
    # Application defaults evolved after the units migration.
    comparison = new.model_copy(deep=True)
    if name in ("plant.yaml", "plant_stratified.yaml"):
        comparison.components["load_pump"].parameters["mixing_bypass"] = False
    if name == "controls.yaml":
        comparison.controllers.pop("house")
    assert comparison.model_dump(by_alias=True) == old.model_dump(
        by_alias=True
    )
    # Runtime builders and CLI overrides revalidate serialized configurations.
    assert schema.model_validate(new.model_dump(by_alias=True)) == new
    assert new.schema_version == "0.1"


def test_absolute_temperature_offset_differences_and_unchanged_si_units():
    raw = read_yaml(PROJECT / "plant.yaml")
    raw["components"]["consumers"]["parameters"].update(
        indoor_temperature_deg_c=0.0, design_outdoor_temperature_deg_c=-20.0
    )
    plant = Plant.model_validate(raw)
    demand = plant.components["consumers"].parameters
    assert demand["indoor_temperature_k"] == pytest.approx(273.15)
    assert demand["design_outdoor_temperature_k"] == pytest.approx(253.15)
    assert demand["heating_limit_k"] == pytest.approx(288.15)
    assert demand["base_demand_w"] == 30000.0
    assert (
        plant.components["boiler"].parameters["nominal_heat_power_w"] == 500000
    )
    assert plant.media["water"].specific_heat_j_per_kg_k == 4180.0
    assert plant.components["ptes"].parameters["volume_m3"] == 5000.0
    assert (
        plant.components["solar_pump"].parameters["mass_flow_kg_per_s"] == 15.0
    )
    controls = Controls.model_validate(read_yaml(PROJECT / "controls.yaml"))
    assert controls.controllers["solar"].maximum_temperature_k == 363.15
    assert controls.controllers["solar"].proportional_band_k == 2.0
    scenario = Scenario.model_validate(
        {
            "schema_version": "0.2",
            "plant": "plant.yaml",
            "duration_s": 60.0,
            "initial_state": {"ptes": {"temperatures_deg_c": [0.0, 60.0]}},
            "inputs": {
                "ptes": {"ambient_temperature_deg_c": -5.0},
                "heater": {"heat_power_kw": 6.0},
                "load": {
                    "heat_demand_kw": 4.0,
                    "required_supply_temperature_deg_c": 40.0,
                },
            },
            "solver": {"max_dt_s": 30.0},
        }
    )
    assert scenario.initial_state["ptes"]["temperatures_k"] == [273.15, 333.15]
    assert scenario.inputs["ptes"]["ambient_temperature_k"] == 268.15
    assert scenario.inputs["heater"]["heat_power_w"] == 6000.0
    assert scenario.inputs["load"] == {
        "heat_demand_w": 4000.0,
        "required_supply_temperature_k": 313.15,
    }
    assert scenario.solver.max_dt_s == 30.0


@pytest.mark.parametrize(
    "value", [True, "20.0", float("inf"), float("nan"), -273.15]
)
def test_converted_values_keep_strict_physical_validation(value):
    data = read_yaml(PROJECT / "controls.yaml")
    data["controllers"]["solar"]["maximum_temperature_deg_c"] = value
    with pytest.raises(ValueError):
        Controls.model_validate(data)


@pytest.mark.parametrize("duplicate", [False, True])
@pytest.mark.parametrize(
    ("name", "schema", "section", "component", "legacy", "modern", "value"),
    [
        (
            "plant.yaml",
            Plant,
            "components",
            "boiler",
            "nominal_heat_power_w",
            "nominal_heat_power_kw",
            500000.0,
        ),
        (
            "controls.yaml",
            Controls,
            "controllers",
            "solar",
            "maximum_temperature_k",
            "maximum_temperature_deg_c",
            363.15,
        ),
        (
            "scenarios/try_typical.yaml",
            Scenario,
            "initial_state",
            "ptes",
            "temperature_k",
            "temperature_deg_c",
            333.15,
        ),
    ],
)
def test_v02_rejects_legacy_and_duplicate_units(
    duplicate, name, schema, section, component, legacy, modern, value
):
    data = read_yaml(PROJECT / name)
    fields = data[section][component]
    if section == "components":
        fields = fields["parameters"]
    fields[legacy] = value
    if not duplicate:
        fields.pop(modern)
    with pytest.raises(ValueError, match="specify each quantity exactly once"):
        schema.model_validate(data)


@pytest.mark.parametrize("stratified", [False, True])
def test_legacy_and_migrated_runs_and_manifest(tmp_path, stratified):
    if stratified:
        pytest.importorskip("thermal_energy_storage_model")
    configurations, traces, balances = [], [], []
    for source in (LEGACY, PROJECT):
        path = synthetic_case(tmp_path, source=source)
        if stratified:
            raw = read_yaml(source / "plant_stratified.yaml")
            raw["components"]["load_pump"]["parameters"].pop(
                "mixing_bypass", None
            )
            (tmp_path / "plant.yaml").write_text(yaml.safe_dump(raw))
            scenario = read_yaml(source / "scenarios/try_stratified.yaml")
            scenario.update(
                plant="plant.yaml",
                controls="controls.yaml",
                duration_s=150.0,
                weather={
                    "weather_csv": "weather.csv",
                    "solar_csv": "solar.csv",
                },
            )
            path.write_text(yaml.safe_dump(scenario))
        plant, scenario = load_configuration(path)
        configurations.append((plant.model_dump(), scenario.model_dump()))
        runtime = build_simulation(plant, scenario).run()
        times, data = runtime.scope.read()
        traces.append((times.copy(), data.copy()))
        balances.append(runtime.export(tmp_path / "result"))
        assert balances[-1]["ptes"]["within_tolerance"]
        manifest = runtime.manifest
        assert manifest["plant"] == plant.model_dump(by_alias=True)
        assert manifest["scenario"] == scenario.model_dump()
        assert (
            manifest["controls"]
            == Controls.model_validate(
                read_yaml(tmp_path / "controls.yaml")
            ).model_dump()
        )
        for name in ("plant.yaml", "scenario.yaml", "controls.yaml"):
            source_path = tmp_path / name
            assert manifest["sha256"][str(source_path)] == sha256(source_path)
    assert configurations[0] == configurations[1]
    np.testing.assert_allclose(traces[0][0], traces[1][0], rtol=0, atol=1e-8)
    np.testing.assert_allclose(
        traces[0][1], traces[1][1], rtol=1e-8, atol=1e-6
    )
    assert balances[0]["ptes"] == pytest.approx(balances[1]["ptes"])


def test_boiler_start_energy_kwh_normalizes_once():
    path = PROJECT / "plant_tempelhof_solar_70.yaml"
    raw = read_yaml(path)
    plant = Plant.model_validate(raw)
    assert raw["components"]["boiler"]["parameters"]["start_energy_kwh"] == 5
    assert (
        plant.components["boiler"].parameters["start_energy_j"] == 18_000_000
    )
    assert Plant.model_validate(plant.model_dump(by_alias=True)) == plant


@pytest.mark.parametrize("value", [True, "5", -1, float("nan"), float("inf")])
def test_boiler_start_energy_validates_in_display_units(value):
    raw = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    raw["components"]["boiler"]["parameters"]["start_energy_kwh"] = value
    with pytest.raises(ValueError):
        Plant.model_validate(raw)


@pytest.mark.parametrize("duplicate", [False, True])
def test_boiler_v02_rejects_joules_and_duplicate_start_energy(duplicate):
    raw = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    fields = raw["components"]["boiler"]["parameters"]
    fields["start_energy_j"] = 18_000_000
    if not duplicate:
        fields.pop("start_energy_kwh")
    with pytest.raises(ValueError, match="requires start_energy_kwh"):
        Plant.model_validate(raw)
