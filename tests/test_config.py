"""Configuration acceptance tests, including diagnostics through the CLI."""

import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from enersyslab.cli import main
from enersyslab.config import (
    MODEL_REGISTRY,
    Plant,
    Scenario,
    load_configuration,
    read_yaml,
    register_model,
)

EXAMPLE = Path(__file__).parents[1] / "examples/thermal_loop"


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        (None, "Configuration valid: 5 components, 6 connections, 3600 s"),
        (
            "return",
            "unconnected required ports: load.outlet, tank.discharge_in",
        ),
        ("port", "Unknown port 'load.unknown'"),
        ("model", "Unknown model 'unknown'"),
    ],
)
def test_cli_acceptance(tmp_path, fault, message):
    plant = read_yaml(EXAMPLE / "plant.yaml")
    scenario = read_yaml(EXAMPLE / "scenarios/synthetic.yaml")
    if fault == "return":
        plant["connections"].pop()
    elif fault == "port":
        plant["connections"][-1]["from"] = "load.unknown"
    elif fault == "model":
        plant["components"]["heater"]["model"] = "unknown"
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    scenario_path = scenarios / "synthetic.yaml"
    scenario_path.write_text(yaml.safe_dump(scenario))
    result = subprocess.run(
        [sys.executable, "-m", "enersyslab", "validate", str(scenario_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == (1 if fault else 0)
    assert message in (result.stderr if fault else result.stdout)
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("version", "schema_version"),
        ("units", "volume_m3"),
        ("negative", "greater than 0"),
        ("nonfinite", "finite number"),
        ("boolean", "valid number"),
        ("direction", "must be an outlet"),
        ("duplicate", "connected twice"),
        ("medium", "unknown medium"),
        ("incompatible", "Incompatible media"),
        ("kind", "requires kind"),
        ("no_flow", "has no prescribed flow"),
    ],
)
def test_plant_contracts(fault, message):
    plant = read_yaml(EXAMPLE / "plant.yaml")
    tank = plant["components"]["tank"]
    if fault == "version":
        plant["schema_version"] = "9.0"
    elif fault == "units":
        tank["parameters"]["volume_l"] = tank["parameters"].pop("volume_m3")
    elif fault == "negative":
        tank["parameters"]["volume_m3"] = -1
    elif fault == "nonfinite":
        tank["parameters"]["volume_m3"] = float("inf")
    elif fault == "boolean":
        tank["parameters"]["volume_m3"] = True
    elif fault == "direction":
        plant["connections"][0]["from"] = "tank.charge_in"
    elif fault == "duplicate":
        plant["connections"].append(plant["connections"][0])
    elif fault == "medium":
        tank["medium"] = "unknown"
    elif fault == "incompatible":
        plant["media"]["other_water"] = deepcopy(plant["media"]["water"])
        tank["medium"] = "other_water"
    elif fault == "kind":
        tank["kind"] = "pump"
    elif fault == "no_flow":
        del plant["components"]["charge_pump"]
        plant["connections"].pop(1)
        plant["connections"][0]["to"] = "heater.inlet"
    with pytest.raises(ValidationError, match=message):
        Plant.model_validate(plant)


@pytest.mark.parametrize(
    ("section", "component", "values", "message"),
    [
        ("inputs", "unknown", {}, "unknown components"),
        ("initial_state", "tank", {}, "initial_state.tank.*"),
        ("initial_state", "tank", {"temperature_c": 50}, "temperature_k"),
        ("inputs", "load", {}, "heat_demand_w"),
        ("inputs", "heater", {"heat_power_kw": 6.001}, "exceeds nominal"),
    ],
)
def test_scenario_references_and_contracts(
    section, component, values, message
):
    plant, _ = load_configuration(EXAMPLE / "scenarios/synthetic.yaml")
    data = read_yaml(EXAMPLE / "scenarios/synthetic.yaml")
    data[section][component] = values
    with pytest.raises(ValueError, match=message):
        Scenario.model_validate(data).validate_for(plant)


def test_registry_rejects_duplicate():
    with pytest.raises(ValueError, match="already registered"):
        register_model("mixed_water_tank", MODEL_REGISTRY["mixed_water_tank"])


@pytest.mark.parametrize("flow", [0.1, 0.2])
def test_series_flow_drivers_must_agree(flow):
    data = read_yaml(EXAMPLE / "plant.yaml")
    extra = deepcopy(data["components"]["charge_pump"])
    extra["parameters"]["mass_flow_kg_per_s"] = flow
    data["components"]["extra_pump"] = extra
    data["connections"][1]["to"] = "extra_pump.inlet"
    data["connections"].append(
        {"from": "extra_pump.outlet", "to": "heater.inlet"}
    )
    if flow == 0.1:
        Plant.model_validate(data)
    else:
        with pytest.raises(ValidationError, match="Conflicting prescribed"):
            Plant.model_validate(data)


@pytest.mark.parametrize(
    "contents", ["[invalid yaml", "null", "duration_s: -1"]
)
def test_cli_invalid_yaml(tmp_path, capsys, contents):
    path = tmp_path / "invalid.yaml"
    path.write_text(contents)
    assert main(["validate", str(path)]) == 1
    assert "Configuration invalid:" in capsys.readouterr().err


def test_cli_missing_file(tmp_path, capsys):
    assert main(["validate", str(tmp_path / "missing.yaml")]) == 1
    assert "missing.yaml" in capsys.readouterr().err
