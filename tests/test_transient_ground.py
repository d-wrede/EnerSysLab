"""Separate air/soil boundaries, RC conservation, rollback and warm starts."""

import copy
import csv
import json
import pickle
from pathlib import Path

import numpy as np
import pytest
import yaml
from pydantic import ValidationError

from enersyslab.cli import main
from enersyslab.config import (
    GroundParameters,
    StratifiedParameters,
    load_configuration,
    read_yaml,
)
from enersyslab.results import ground_energy_balance
from enersyslab.simulation import build_simulation
from enersyslab.solar import Geometry, prepare_solar
from enersyslab.weather import WeatherProvider
from tests.test_solar_routing import fixture_scenario
from tests.test_storage_geometry import parameters

PROJECT = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"


def ground_parameters(layers=4):
    raw = parameters()
    raw.pop("ua_w_per_k")
    raw.update(
        loss_model="transient_ground",
        u_lid_w_per_m2_k=0.15,
        ground={
            "conductivity_w_per_m_k": 2.0,
            "density_kg_per_m3": 2000.0,
            "specific_heat_j_per_kg_k": 800.0,
            "thickness_m": 2.0,
            "layers": layers,
        },
    )
    return StratifiedParameters.model_validate(raw).model_dump()


def loss_model(layers=4, initial=10.0, upper_side="ground"):
    tes = pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.tes_ground import PitGroundLoss

    p = ground_parameters(layers)
    p["upper_side_boundary"] = upper_side
    geometry = tes.TruncatedPyramidGeometry(2, 2, 4, 4, 3)
    return PitGroundLoss(p, geometry, 0.0, initial, 10.0), geometry


def test_ground_contract_requires_separate_loss_parameters():
    raw = ground_parameters()
    for changes in (
        {"ground": None},
        {"u_lid_w_per_m2_k": None},
        {"ua_w_per_k": 400.0},
        {"u_side_w_per_m2_k": 0.1},
        {"u_floor_w_per_m2_k": 0.1},
        {"loss_model": "constant_ambient"},
    ):
        with pytest.raises(ValidationError):
            StratifiedParameters.model_validate(raw | changes)


def test_air_affects_only_lid_and_upper_side_still_warms_soil():
    loss, geometry = loss_model()
    temperatures = np.array([60.0, 60.0, 60.0])
    areas = geometry.A_wall_nodes(3)
    z = np.array([2.5, 1.5, 0.5])
    state = loss.initial_state(3)
    before = pickle.dumps(state)
    cold = loss.Q_loss_nodes(temperatures, areas, z, state)
    warm_loss = loss.with_air_temperature(20.0)
    warm = warm_loss.Q_loss_nodes(temperatures, areas, z, state)
    np.testing.assert_allclose(warm - cold, [0.15 * 16 * 20, 0, 0])
    # Water-to-soil half-cell conductance = lambda/(dz/2) = 8 W/(m² K).
    expected = -loss.ground_areas * 8 * 50
    expected[0] -= 0.15 * 16 * 60
    np.testing.assert_allclose(cold, expected)
    first = loss.advance(temperatures, areas, z, 1000, state)
    second = warm_loss.advance(temperatures, areas, z, 1000, state)
    np.testing.assert_array_equal(first[1:], second[1:])
    assert np.all(first[1:, 0] > 10)
    np.testing.assert_array_equal(first[1:, 1:-1], 10.0)
    assert pickle.dumps(state) == before
    assert loss.T_far == warm_loss.T_far == 10.0


@pytest.mark.parametrize("upper_side", ["ground", "air"])
def test_soil_warming_and_far_loss_conserve_all_transferred_heat(upper_side):
    loss, geometry = loss_model(upper_side=upper_side)
    temperatures = np.array([60.0, 50.0, 40.0])
    areas = geometry.A_wall_nodes(3)
    state = loss.initial_state(3)
    total_loss = 0.0
    for _ in range(100):
        total_loss -= 10000 * sum(
            loss.Q_loss_nodes(temperatures, areas, None, state)
        )
        state = loss.advance(temperatures, areas, None, 10000, state)
        lid, transfer, stored, far, *_ = loss.observations(state, total_loss)
        check = ground_energy_balance(
            dict(
                ground_transfer_energy_j=transfer,
                ground_stored_energy_j=stored,
                ground_far_energy_j=far,
            )
        )
        assert check["within_tolerance"]
    assert lid > 0 and stored > 0 and far > 0
    active = state[2:] if upper_side == "air" else state[1:]
    assert np.all(active[:, 0] > active[:, -2])
    assert np.all(active[:, -2] > 10)


def test_top_strip_air_boundary_shares_lid_u_without_soil_delay():
    loss, geometry = loss_model(upper_side="air")
    areas = geometry.A_wall_nodes(3)
    temperatures = np.array([60.0, 50.0, 40.0])
    state = loss.initial_state(3)
    assert loss.air_area == areas[0]
    assert loss.ground_areas[0] == 0
    heat = loss.Q_loss_nodes(temperatures, areas, None, state)
    assert heat[0] == pytest.approx(-0.15 * areas[0] * 60)
    warm = loss.with_air_temperature(20)
    assert warm.Q_loss_nodes(temperatures, areas, None, state)[0] == (
        pytest.approx(-0.15 * areas[0] * 40)
    )
    after = loss.advance(temperatures, areas, None, 1000, state)
    np.testing.assert_array_equal(after[1], state[1])
    assert np.all(after[2:, 0] > 10)


@pytest.mark.parametrize("layers", [1, 4, 10])
def test_steady_flux_uses_exact_wall_to_far_distance(layers):
    temperatures = np.array([60.0, 50.0, 40.0])
    centres = (np.arange(layers) + 0.5) / layers
    profile = temperatures[:, None] + (10 - temperatures[:, None]) * centres
    loss, geometry = loss_model(layers, profile)
    state = loss.initial_state(3)
    areas = geometry.A_wall_nodes(3)
    # Steady conduction through 2 m: lambda/L = 1 W/(m² K).
    expected = -loss.ground_areas * (temperatures - 10)
    expected[0] -= 0.15 * 16 * 60
    np.testing.assert_allclose(
        loss.Q_loss_nodes(temperatures, areas, None, state), expected
    )
    after = loss.advance(temperatures, areas, None, 100, state)
    np.testing.assert_allclose(after[:, :-1], state[:, :-1])
    g = GroundParameters.model_validate(ground_parameters(layers)["ground"])
    assert loss.max_dt == g.max_dt_s
    with pytest.raises(ValueError, match="stability"):
        loss.advance(temperatures, areas, None, loss.max_dt * 1.01, state)


def solar_scenario(tmp_path):
    path = fixture_scenario(tmp_path, cold=True)
    source = read_yaml(path)
    plant = read_yaml(PROJECT / "plant_stratified.yaml")
    # Preserve the historical single-store topology for this regression.
    plant["components"]["ptes"] = read_yaml(
        PROJECT / "plant_tempelhof_solar_70.yaml"
    )["components"]["ptes"]
    # Keep this synthetic fixture independent of project grid refinements.
    plant["components"]["ptes"]["parameters"]["layers"] = 5
    source["initial_state"]["ptes"]["temperatures_deg_c"] = [20.0] * 5
    plant_path = tmp_path / "solar_plant.yaml"
    plant_path.write_text(yaml.safe_dump(plant))
    source["plant"] = str(plant_path)
    source["controls"] = str(PROJECT / "controls.yaml")
    source["initial_state"].pop("buffer")
    source["inputs"].pop("buffer")
    path.write_text(yaml.safe_dump(source))
    return path


@pytest.mark.parametrize(
    "fault", ["air", "far", "initial", "profile", "step", "weather"]
)
def test_scenario_rejects_ambiguous_or_missing_ground_boundaries(
    tmp_path, fault
):
    path = solar_scenario(tmp_path)
    raw = read_yaml(path)
    if fault == "air":
        raw["inputs"]["ptes"]["ambient_temperature_deg_c"] = 10.0
    elif fault == "far":
        raw["inputs"]["ptes"].pop("far_ground_temperature_deg_c")
    elif fault == "initial":
        raw["initial_state"]["ptes"].pop("ground_temperature_deg_c")
    elif fault == "profile":
        raw["initial_state"]["ptes"].pop("ground_temperature_deg_c")
        raw["initial_state"]["ptes"]["ground_temperatures_deg_c"] = [[10.0]]
    elif fault == "step":
        raw["solver"]["max_dt_s"] = 1e6
    else:
        raw.pop("weather")
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ValueError):
        load_configuration(path)


def test_weather_soil_balance_and_exported_warm_state_roundtrip(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    path = solar_scenario(tmp_path)
    weather_path = tmp_path / "weather.csv"
    with weather_path.open() as stream:
        rows = list(csv.DictReader(stream))
    for i, row in enumerate(rows):
        row["temperature_k"] = 273.15 + 10 * i
    with weather_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    prepare_solar(
        weather_path,
        tmp_path / "solar.csv",
        Geometry(
            latitude_deg=49.0,
            longitude_deg=10.0,
            tilt_deg=0.0,
            azimuth_deg=180.0,
            albedo=0.2,
        ),
    )
    plant, scenario = load_configuration(path)
    runtime = build_simulation(plant, scenario)
    assert runtime.storage.ambient_at(0) == 273.15  # Synthetic TRY, not 10 °C.
    runtime.run()
    times, data = runtime.scope.read()
    weather = WeatherProvider.from_csv(weather_path)
    air_channel = runtime.channels.index("lid_ambient_temperature_k")
    np.testing.assert_allclose(
        data[air_channel, 1:],
        [weather.at(time).temperature_k for time in times[:-1]],
    )
    assert runtime.storage.ambient_at(3600) == 278.15
    assert runtime.storage.ambient_at(7200) == 288.15
    directory = tmp_path / "saved"
    balance = runtime.export(directory)["ptes"]
    assert balance["within_tolerance"] and balance["ground_within_tolerance"]
    saved = read_yaml(directory / "restart_state.yaml")
    ground = np.array(
        saved["initial_state"]["ptes"]["ground_temperatures_deg_c"]
    )
    assert ground.shape == (5, 10)
    np.testing.assert_array_equal(ground[0], 10.0)  # Inactive air-side row.
    assert np.all(ground[1:, 0] > 10)
    assert np.all(ground[:, -1] == 10)
    metadata = json.loads((directory / "manifest.json").read_text())
    exported_ground = metadata["results"]["ptes"]["ground"]
    assert exported_ground["active_chains"] == [False, True, True, True, True]
    np.testing.assert_allclose(
        exported_ground["distances_m"], np.arange(10) + 0.5
    )
    for i, row in enumerate(exported_ground["channels"]):
        for j, channel in enumerate(row):
            assert channel == f"ground_layer_{i}_cell_{j}_temperature_deg_c"
            np.testing.assert_allclose(
                data[
                    runtime.channels.index(
                        f"ground_layer_{i}_cell_{j}_temperature_k"
                    ),
                    -1,
                ],
                ground[i, j] + 273.15,
                rtol=0,
                atol=1e-12,
            )
    original = path.read_bytes()
    resumed = build_simulation(
        *load_configuration(path, initial_state_from=directory)
    )
    assert path.read_bytes() == original
    assert directory.joinpath("restart_state.yaml").resolve() in (
        resumed.scenario._source_files
    )
    np.testing.assert_allclose(
        resumed.storage.committed.loss_state[1:, :-1],
        ground,
        rtol=0,
        atol=1e-12,
    )
    np.testing.assert_allclose(
        resumed.storage.committed.temperatures,
        runtime.storage.committed.temperatures,
        rtol=0,
        atol=1e-12,
    )
    assert np.all(resumed.storage.committed.loss_state[:, -1] == 0)
    assert (
        main(
            [
                "simulate",
                str(path),
                "--initial-state-from",
                str(directory),
                "--duration-s",
                "75",
                "--output",
                str(tmp_path / "second"),
            ]
        )
        == 0
    )
    with (tmp_path / "second" / "ptes.csv").open() as stream:
        initial = next(csv.DictReader(stream))
    assert float(initial["time_s"]) == float(initial["dt_s"]) == 0
    assert float(initial["solar_energy_kwh"]) == 0
    assert float(initial["layer_0_temperature_deg_c"]) == pytest.approx(
        saved["initial_state"]["ptes"]["temperatures_deg_c"][0]
    )
    manifest = json.loads((directory / "manifest.json").read_text())
    normalized = copy.deepcopy(manifest["scenario"])
    assert normalized["inputs"]["ptes"]["far_ground_temperature_deg_c"] == 10


@pytest.mark.parametrize("grid", ["water", "ground"])
def test_restart_grid_mismatch_reports_saved_profiles(tmp_path, grid, capsys):
    path = solar_scenario(tmp_path)
    water = [54.0, 51.5, 50.0, 48.5, 47.5]
    ground = [[10.0] * 10 for _ in water]
    if grid == "water":
        water.append(46.0)
    else:
        ground[0].append(11.0)
    restart = tmp_path / "restart_state.yaml"
    restart.write_text(
        yaml.safe_dump(
            {
                "schema_version": "0.2",
                "initial_state": {
                    "ptes": {
                        "temperatures_deg_c": water,
                        "ground_temperatures_deg_c": ground,
                    }
                },
            }
        )
    )
    assert (
        main(["validate", str(path), "--initial-state-from", str(restart)])
        == 1
    )
    error = capsys.readouterr().err
    assert "expected 5" in error
    profiles = yaml.safe_load(error[error.index("temperatures_deg_c:") :])
    assert profiles["temperatures_deg_c"] == pytest.approx(water)
    np.testing.assert_equal(profiles["ground_temperatures_deg_c"], ground)


@pytest.mark.parametrize("fault", ["unknown", "model", "empty", "version"])
def test_restart_rejects_incompatible_sources(tmp_path, fault):
    path = solar_scenario(tmp_path)
    source = {
        "schema_version": "0.2",
        "initial_state": {"ptes": {"temperature_deg_c": 50.0}},
    }
    if fault == "unknown":
        source["initial_state"] = {"missing": {"temperature_deg_c": 50.0}}
    elif fault == "empty":
        source["initial_state"] = {}
    elif fault == "version":
        source["schema_version"] = "9.0"
    restart = tmp_path / "restart_state.yaml"
    restart.write_text(yaml.safe_dump(source))
    with pytest.raises(ValueError):
        load_configuration(path, initial_state_from=restart)


def test_full_ground_observations_keep_row_and_cell_identity():
    profile = np.arange(12, dtype=float).reshape(3, 4) + 10
    loss, _ = loss_model(initial=profile)
    state = loss.initial_state(3)
    before = state.copy()
    observations = loss.observations(state, 0)
    np.testing.assert_allclose(observations[4:7], profile[:, 0] + 273.15)
    np.testing.assert_allclose(observations[7:], (profile + 273.15).ravel())
    np.testing.assert_array_equal(state, before)
