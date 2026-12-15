"""Synthetic physics, control and PathSim weather-boundary regressions."""

import csv
from pathlib import Path

import numpy as np
import pytest
import yaml

from enersyslab.config import Controls, Plant, load_configuration, read_yaml
from enersyslab.controllers import boiler_command, solar_command
from enersyslab.models import collector_power, delivered_heat, heating_demand
from enersyslab.simulation import build_simulation
from enersyslab.solar import Geometry, plane_irradiance, prepare_solar
from enersyslab.weather import WeatherHour

PROJECT = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"


def synthetic_case(tmp_path, source=PROJECT, *, house=False):
    plant = read_yaml(source / "plant.yaml")
    if not house:
        plant["components"]["load_pump"]["parameters"].pop(
            "mixing_bypass", None
        )
    plant["components"]["ptes"]["parameters"].update(
        volume_m3=1.0, ua_w_per_k=2000.0
    )
    power_key, power = (
        ("nominal_heat_power_kw", 50.0)
        if plant["schema_version"] == "0.2"
        else ("nominal_heat_power_w", 50000.0)
    )
    plant["components"]["boiler"]["parameters"][power_key] = power
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    controls = read_yaml(source / "controls.yaml")
    if not house:
        controls["controllers"].pop("house", None)
    (tmp_path / "controls.yaml").write_text(yaml.safe_dump(controls))
    with (tmp_path / "weather.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(WeatherHour.__dataclass_fields__)
        for i, diffuse in enumerate((0.0, 800.0, 100.0)):
            writer.writerow(
                [
                    i * 3600,
                    (i + 1) * 3600,
                    i * 3600 + 1800,
                    273.15,
                    0.0,
                    diffuse,
                ]
            )
    prepare_solar(
        tmp_path / "weather.csv",
        tmp_path / "solar.csv",
        Geometry(
            latitude_deg=49.0,
            longitude_deg=10.0,
            tilt_deg=0.0,
            azimuth_deg=180.0,
            albedo=0.2,
        ),
    )
    scenario = read_yaml(source / "scenarios/try_typical.yaml")
    scenario.update(
        plant="plant.yaml",
        controls="controls.yaml",
        duration_s=10800.0,
        weather={"weather_csv": "weather.csv", "solar_csv": "solar.csv"},
        solver={
            "initial_dt_s": 5000.0,
            "max_dt_s": 5000.0,
            "absolute_tolerance": 1e-8,
            "relative_tolerance": 1e-8,
        },
    )
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump(scenario))
    return path


def test_models_and_local_commands():
    plant = Plant.model_validate(
        read_yaml(PROJECT / "plant.yaml")
    ).model_dump()["components"]
    p = plant["consumers"]["parameters"]
    demand, supply = heating_demand(p, p["design_outdoor_temperature_k"])
    assert demand == 670000
    assert supply == p["design_supply_temperature_k"]
    assert heating_demand(p, 300.0)[0] == p["base_demand_w"]
    assert delivered_heat(10000, 300, 340, 310, 1, 4180) == 0
    assert delivered_heat(10000, 325, 340, 310, 1, 4180) == 5000
    assert delivered_heat(10000, 350, 340, 310, 1, 4180) == 10000
    assert boiler_command(320, 340, 350, 1, 4180) == 83600
    assert boiler_command(350, 340, 350, 1, 4180) == 0
    assert solar_command(362, 363, 2) == 0.5
    assert solar_command(364, 363, 2) == 0
    assert solar_command(330, 363, 2) == 1
    assert collector_power(plant["collectors"]["parameters"], 0, 350, 280) == 0


def test_transposition_horizontal_and_south_facing():
    hour = WeatherHour(
        171 * 86400 + 11 * 3600,
        171 * 86400 + 12 * 3600,
        171 * 86400 + 11.5 * 3600,
        293.15,
        600,
        100,
    )
    geometry = Geometry(
        latitude_deg=49.0,
        longitude_deg=15.0,
        tilt_deg=0.0,
        azimuth_deg=180.0,
        albedo=0.2,
    )
    assert plane_irradiance(hour, geometry) == pytest.approx(700)
    geometry.tilt_deg = 40
    tilted = plane_irradiance(hour, geometry)
    assert 680 < tilted < 760
    geometry.azimuth_deg = 0
    assert plane_irradiance(hour, geometry) < tilted


def test_hourly_events_energy_rollback_and_repeatability(tmp_path):
    path = synthetic_case(tmp_path)
    plant, scenario = load_configuration(path)
    runtime = build_simulation(plant, scenario)
    attempts = []
    timestep = runtime.simulation._timestep

    def observed(*args, **kwargs):
        outcome = timestep(*args, **kwargs)
        attempts.append(outcome[0])
        return outcome

    runtime.simulation._timestep = observed
    runtime.run()
    times, data = runtime.scope.read()
    assert not all(attempts)
    assert len(times) == sum(attempts) + 1
    np.testing.assert_allclose(
        np.diff(times), runtime.scope.step_sizes[1:], atol=1e-10
    )
    assert times[-1] == pytest.approx(10800)
    assert np.min(np.abs(times - 3600)) < 1e-8
    assert np.min(np.abs(times - 7200)) < 1e-8
    assert data[runtime.channels.index("incident_energy_j_per_m2"), -1] == (
        pytest.approx(900 * 3600, abs=1e-5)
    )
    assert data[3, -1] == pytest.approx(430000 * 10800, rel=1e-10)
    assert data[5, -1] > 0
    result = runtime.export(tmp_path / "result")["ptes"]
    assert result["within_tolerance"]
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[0], times)
    np.testing.assert_array_equal(runtime.scope.read()[1], data)
    # Reduced collector area must change the actual integrated plant behavior.
    plant.components["collectors"].parameters["aperture_area_m2"] = 1.0
    altered = build_simulation(plant, scenario).run().scope.read()[1]
    assert altered[1, -1] < data[1, -1]


def test_controller_ownership_and_weather_coverage(tmp_path):
    path = synthetic_case(tmp_path)
    plant, scenario = load_configuration(path)
    config = read_yaml(tmp_path / "controls.yaml")
    config["controllers"]["duplicate"] = config["controllers"]["solar"]
    with pytest.raises(ValueError, match="Multiple controllers"):
        Controls.model_validate(config).validate_for(plant)
    scenario.duration_s = 10801.0
    with pytest.raises(ValueError, match="coverage"):
        build_simulation(plant, scenario)


def test_invalid_circuit_and_stale_solar_are_rejected(tmp_path):
    path = synthetic_case(tmp_path)
    plant, _ = load_configuration(path)
    from enersyslab.thermal import circuit_paths

    # Cross the two return connections: still a closed validated water network,
    # but outside the reduced adapter's matching-tank-path contract.
    raw = plant.model_dump(by_alias=True)
    returns = [c for c in raw["connections"] if c["to"].startswith("ptes.")]
    returns[0]["to"], returns[1]["to"] = returns[1]["to"], returns[0]["to"]
    raw["components"]["solar_pump"]["parameters"]["mass_flow_kg_per_s"] = 8.0
    crossed = type(plant).model_validate(raw)
    with pytest.raises(ValueError, match="matching tank inlet"):
        circuit_paths(crossed)
    weather_path = tmp_path / "weather.csv"
    weather_path.write_text(weather_path.read_text().replace("800.0", "801.0"))
    with pytest.raises(ValueError, match="different weather"):
        load_configuration(path)


def test_stratified_configuration_without_optional_import(tmp_path):
    path = synthetic_case(tmp_path)
    raw = read_yaml(PROJECT / "plant_stratified.yaml")
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(raw))
    scenario = read_yaml(path)
    layers = raw["components"]["ptes"]["parameters"]["layers"]
    scenario["initial_state"]["ptes"] = {"temperatures_deg_c": [60.0] * layers}
    path.write_text(yaml.safe_dump(scenario))
    plant, _ = load_configuration(path)
    assert plant.components["ptes"].model == "stratified_water_1d"
    scenario["initial_state"]["ptes"]["temperatures_deg_c"].pop()
    path.write_text(yaml.safe_dump(scenario))
    with pytest.raises(ValueError, match="profile must match"):
        load_configuration(path)
    from enersyslab.config import Plant

    raw["components"]["ptes"]["parameters"]["charge_in_height_m"] = 11.0
    with pytest.raises(ValueError, match="height exceeds"):
        Plant.model_validate(raw)
    raw["components"]["ptes"]["parameters"]["charge_in_height_m"] = 0.0
    with pytest.raises(ValueError, match="top/bottom"):
        Plant.model_validate(raw)
