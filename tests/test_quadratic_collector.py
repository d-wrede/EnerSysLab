"""Mean-fluid collector curve, incidence correction and flow admission."""

import csv
import json
from math import cos, radians
from pathlib import Path

import pytest
import yaml

from enersyslab.config import (
    Plant,
    QuadraticSolarParameters,
    SolarFieldFlowControl,
    load_configuration,
)
from enersyslab.models import collector_outlet
from enersyslab.simulation import build_simulation
from enersyslab.solar import (
    PlaneIrradiance,
    load_solar,
    potential_collector_outlet,
    sha256,
)
from enersyslab.solar_routing import field_operating_point, route_heat
from enersyslab.weather import WeatherProvider
from tests.test_solar_routing import configuration
from tests.test_thermal_system import synthetic_case

PARAMETERS = dict(
    reference_area_m2=100.0,
    reference_area_basis="aperture",
    eta_0=0.78,
    a1_w_per_m2_k=3.5,
    a2_w_per_m2_k2=0.015,
)


@pytest.mark.parametrize("flow", [0.01, 0.1, 1.0, 10.0])
@pytest.mark.parametrize("a2", [0.0, 0.015])
@pytest.mark.parametrize("inlet,ambient", [(318.15, 293.15), (290.0, 300.0)])
def test_mean_temperature_curve_and_enthalpy_close(flow, a2, inlet, ambient):
    p = dict(PARAMETERS, a2_w_per_m2_k2=a2)
    outlet, power = collector_outlet(p, 800, inlet, ambient, flow, 4180)
    delta = (inlet + outlet) / 2 - ambient
    curve = p["reference_area_m2"] * (
        p["eta_0"] * 800 - p["a1_w_per_m2_k"] * delta - a2 * delta**2
    )
    assert power == pytest.approx(curve, abs=1e-7)
    assert power == pytest.approx(flow * 4180 * (outlet - inlet), abs=1e-7)


@pytest.mark.parametrize("flow,irradiance", [(0, 800), (1, 0), (0, 0)])
def test_stopped_or_dark_collector_has_no_transported_heat(flow, irradiance):
    assert collector_outlet(PARAMETERS, irradiance, 318, 293, flow, 4180) == (
        318,
        0,
    )
    # No environmental heat harvesting even for a colder inlet.
    assert collector_outlet(PARAMETERS, 0, 280, 293, flow, 4180) == (280, 0)


def test_insufficient_radiation_and_lossless_limit():
    assert collector_outlet(PARAMETERS, 10, 350, 280, 1, 4180) == (350, 0)
    p = dict(PARAMETERS, a1_w_per_m2_k=0, a2_w_per_m2_k2=0)
    outlet, power = collector_outlet(p, 800, 318, 293, 1, 4180)
    assert power == pytest.approx(100 * 0.78 * 800)
    assert outlet == pytest.approx(318 + power / 4180)


@pytest.mark.parametrize("angle", [0, 60, 90, 110])
def test_iam_corrects_only_beam_and_defaults_to_one(angle):
    radiation = PlaneIrradiance(600, 200, angle)
    p = dict(PARAMETERS, iam_b0=0.15)
    cosine = cos(radians(angle))
    factor = max(0, 1 - 0.15 * (1 / cosine - 1)) if cosine > 1e-12 else 0
    expected = collector_outlet(
        PARAMETERS, factor * 600 + 200, 318, 293, 1, 4180
    )
    assert collector_outlet(p, radiation, 318, 293, 1, 4180) == pytest.approx(
        expected
    )
    baseline = collector_outlet(PARAMETERS, 800, 318, 293, 1, 4180)
    assert (
        collector_outlet(PARAMETERS, radiation, 318, 293, 1, 4180) == baseline
    )
    assert collector_outlet(p, 800, 318, 293, 1, 4180) == baseline


def test_reduced_flow_reaches_temperature_with_same_thermal_solution():
    limits = SolarFieldFlowControl(
        minimum_mass_flow_kg_per_s=0.1, maximum_mass_flow_kg_per_s=1.0
    )
    assert collector_outlet(PARAMETERS, 500, 318.15, 293.15, 1, 4180)[0] < 340
    flow, outlet, power = field_operating_point(
        PARAMETERS, 500, 293.15, 318.15, 340, 363.15, 4180, limits
    )
    assert 0.1 < flow < 1
    assert outlet == pytest.approx(340, abs=1e-8)
    assert (outlet, power) == collector_outlet(
        PARAMETERS, 500, 318.15, 293.15, flow, 4180
    )
    assert (
        collector_outlet(PARAMETERS, 500, 318.15, 293.15, flow * 1.001, 4180)[
            0
        ]
        < 340
    )
    assert potential_collector_outlet(
        PARAMETERS, 500, 318.15, 293.15, flow, 4180
    ) == (outlet, power)
    assert (
        field_operating_point(
            PARAMETERS, 1, 293.15, 318.15, 340, 363.15, 4180, limits
        )[0]
        == 0
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("reference_area_m2", 0),
        ("reference_area_basis", "unknown"),
        ("eta_0", 1.1),
        ("a1_w_per_m2_k", -1),
        ("a2_w_per_m2_k2", -1),
        ("iam_b0", -0.1),
        ("a2_w_per_m2_k2", float("nan")),
    ],
)
def test_invalid_coefficients(key, value):
    with pytest.raises(ValueError):
        QuadraticSolarParameters.model_validate(
            dict(PARAMETERS, **{key: value})
        )


def test_independent_models_per_field():
    plant, controls = configuration()
    field = plant.components["new_collectors"]
    field.model = "quadratic_collector"
    field.parameters = dict(PARAMETERS, reference_area_m2=2500)
    plant = Plant.model_validate(plant.model_dump(by_alias=True))
    controls.validate_for(plant)
    rates, _, _ = route_heat(
        plant,
        controls.routing,
        (320.15, 321.15, 321.15, 323.15),
        293.15,
        400,
        100000,
        333.15,
        318.15,
    )
    flow = rates["new_direct_mass_flow_kg_per_s"]
    assert flow > 0
    outlet, _ = collector_outlet(
        field.parameters, 400, 318.15, 293.15, flow, 4180
    )
    assert rates["new_direct_outlet_temperature_k"] == pytest.approx(outlet)
    assert rates["new_direct"] > 0


def test_prepared_components_roundtrip_legacy_and_validation(tmp_path):
    path = synthetic_case(tmp_path)
    _, scenario = load_configuration(path)
    weather_path = scenario.weather.weather_csv
    weather = WeatherProvider.from_csv(weather_path)
    solar_path = Path(scenario.weather.solar_csv)
    values = load_solar(solar_path, weather, weather_path)
    assert all(isinstance(value, PlaneIrradiance) for value in values)
    assert all(
        value == value.beam_w_per_m2 + value.diffuse_w_per_m2
        for value in values
    )
    with solar_path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    metadata_path = solar_path.with_suffix(".metadata.json")
    metadata = json.loads(metadata_path.read_text())

    def write_rows(columns):
        with solar_path.open("w", newline="") as stream:
            writer = csv.DictWriter(
                stream, fieldnames=columns, extrasaction="ignore"
            )
            writer.writeheader()
            writer.writerows(rows)
        metadata["solar_sha256"] = sha256(solar_path)
        metadata_path.write_text(json.dumps(metadata))

    rows[0]["incidence_angle_deg"] = "nan"
    write_rows(list(rows[0]))
    with pytest.raises(ValueError, match="components/angle"):
        load_solar(solar_path, weather, weather_path)
    write_rows(["interval_start_s", "poa_w_per_m2"])
    assert load_solar(solar_path, weather, weather_path) == tuple(
        map(float, values)
    )


def test_single_storage_quadratic_yaml_runtime(tmp_path):
    path = synthetic_case(tmp_path)
    plant_path = tmp_path / "plant.yaml"
    plant = yaml.safe_load(plant_path.read_text())
    plant["components"]["collectors"]["model"] = "quadratic_collector"
    plant["components"]["collectors"]["parameters"] = dict(
        PARAMETERS, iam_b0=0.1
    )
    plant_path.write_text(yaml.safe_dump(plant))
    runtime = build_simulation(*load_configuration(path))
    balances = runtime.run().export(tmp_path / "run")
    assert all(balance["within_tolerance"] for balance in balances.values())


def test_active_area_admission_solves_mean_fluid_losses():
    outlet, power = collector_outlet(
        PARAMETERS, 800, 318.15, 293.15, 1, 4180, admission=0.4
    )
    delta = (318.15 + outlet) / 2 - 293.15
    assert power == pytest.approx(
        40 * (0.78 * 800 - 3.5 * delta - 0.015 * delta**2), abs=1e-7
    )
    assert power == pytest.approx(4180 * (outlet - 318.15))


def test_combined_field_uses_prepared_beam_iam_in_routing():
    from tests.test_pipes import configuration as piped_configuration

    plant, controls = piped_configuration()
    field = plant.components["collectors"]
    field.parameters["iam_b0"] = 0.15
    args = (plant, controls.routing, (293.15, 333.15, 313.15, 293.15), 298.15)
    # No demand cap: both storage exchangers can accept the full field power.
    legacy = route_heat(*args, 800, 0, 333.15, 318.15)[0]
    corrected = route_heat(
        *args, PlaneIrradiance(600, 200, 60), 0, 333.15, 318.15
    )[0]
    assert 0 < corrected["new_collector"] < legacy["new_collector"]
    for rates in (legacy, corrected):
        mass = rates["new_mass_flow_kg_per_s"]
        inlet = rates["solar_return_pipe_outlet_temperature_k"]
        outlet = rates["solar_supply_pipe_inlet_temperature_k"]
        assert rates["new_collector"] == pytest.approx(
            mass * 4180 * (outlet - inlet)
        )
        assert rates["new_collector"] == pytest.approx(
            rates["new_charge"]
            + rates["existing_charge"]
            + rates["solar_supply_pipe_loss"]
            + rates["solar_return_pipe_loss"]
        )
    dark = route_heat(*args, 0, 0, 333.15, 318.15)[0]
    assert dark["new_collector"] == dark["new_mass_flow_kg_per_s"] == 0
