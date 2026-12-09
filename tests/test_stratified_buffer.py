"""Solar-70 replacement buffer: layer physics, conservation and lifecycle."""

import hashlib
import json
from math import pi, sqrt

import numpy as np
import pytest
import yaml

from enersyslab.config import load_configuration, read_yaml
from enersyslab.results import read_trace
from enersyslab.simulation import build_simulation
from tests.test_demand_profile import write_demand
from tests.test_pellet_cascade import write_case


@pytest.mark.parametrize("mode", ["charge", "discharge", "idle"])
def test_stratified_buffer_physics_export_restart_and_rejection(
    tmp_path, mode
):
    pytest.importorskip("thermal_energy_storage_model")
    path = write_case(tmp_path)
    raw = read_yaml(path)
    raw["duration_s"] = 900
    profile = [80, 65, 50, 35, 20] if mode == "discharge" else [50] * 5
    raw["initial_state"]["buffer"] = {"temperatures_deg_c": profile}
    path.write_text(yaml.safe_dump(raw))
    demand = 150000 if mode == "discharge" else 0
    write_demand(
        tmp_path / "demand.csv",
        [[i * 3600, demand, 333.15, 318.15] for i in range(6)],
    )
    # Legacy total-only irradiance is sufficient for this synthetic case.
    (tmp_path / "solar.csv").write_text(
        "interval_start_s,poa_w_per_m2\n"
        + "".join(
            f"{i * 3600},{1000 if mode == 'charge' else 0}\n" for i in range(6)
        )
    )
    metadata_path = tmp_path / "solar.metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["solar_sha256"] = hashlib.sha256(
        (tmp_path / "solar.csv").read_bytes()
    ).hexdigest()
    metadata_path.write_text(json.dumps(metadata))
    plant, scenario = load_configuration(path)
    parameters = plant.components["buffer"].parameters
    assert parameters["layers"] == 5
    assert parameters["volume_m3"] == 15
    assert parameters["height_m"] == 3
    assert parameters["ua_w_per_k"] == 15
    assert 2 * sqrt(15 / (pi * 3)) == pytest.approx(2.52313, abs=1e-5)
    runtime = build_simulation(plant, scenario)
    storage = runtime.storage
    before = storage.snapshot()
    storage.buffer(75)
    storage.step(0, 75)
    candidate = storage.buffer_storage.candidate.state.temperatures.copy()
    # Rejection must preserve the external model and all committed state.
    storage.revert()
    assert storage.snapshot() == before
    storage.buffer(75)
    storage.step(0, 75)
    np.testing.assert_array_equal(
        storage.buffer_storage.candidate.state.temperatures, candidate
    )
    storage.revert()
    directory = tmp_path / "results"
    balances = runtime.run().export(directory)
    assert all(v["within_tolerance"] for v in balances.values()), balances
    trace = read_trace(directory / "buffer.csv")
    layers = np.array([trace[f"layer_{i}_temperature_k"] for i in range(5)])
    np.testing.assert_allclose(layers[:, 0], np.array(profile) + 273.15)
    assert trace["time_s"][-1] == 900
    assert np.all(np.diff(trace["time_s"]) == trace["dt_s"][1:])
    if mode == "charge":
        assert trace["charge_energy_j"][-1] > 0
        assert layers[0, -1] > layers[-1, -1] + 1
    elif mode == "discharge":
        assert trace["discharge_energy_j"][-1] > 0
        assert layers[0, -1] > trace["mean_temperature_k"][-1]
        assert layers[0, -1] < layers[0, 0]
    else:
        assert trace["charge_energy_j"][-1] == 0
        assert trace["discharge_energy_j"][-1] == 0
        assert trace["stored_energy_j"][-1] < trace["stored_energy_j"][0]
    inventory = 1000 * 4180 * 3 * np.sum(layers[:, -1] - layers[:, 0])
    assert inventory == pytest.approx(
        trace["charge_energy_j"][-1]
        - trace["discharge_energy_j"][-1]
        - trace["loss_energy_j"][-1],
        abs=1e-3,
    )
    _, restart = load_configuration(path, initial_state_from=directory)
    np.testing.assert_allclose(
        restart.initial_state["buffer"]["temperatures_k"], layers[:, -1]
    )
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["results"]["buffer"]["model"] == "stratified_water_1d"
    assert (
        "layer_4_temperature_deg_c"
        in manifest["results"]["buffer"]["channels"]
    )
    first = runtime.scope.read()[1].copy()
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[1], first)
