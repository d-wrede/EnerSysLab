"""Exact scalar/bundled transfer equivalence through real PathSim attempts."""

import copy
import runpy
from pathlib import Path

import numpy as np
import pytest
import yaml

from enersyslab.config import load_configuration, read_yaml
from enersyslab.simulation import build_simulation
from tests.test_solar_pump import pump_case
from tests.test_solar_routing import PROJECT, fixture_scenario
from tests.test_transient_ground import solar_scenario

legacy_transfers = runpy.run_path(
    Path(__file__).parents[1] / "scripts/benchmark_transfers.py"
)["legacy_transfers"]


def channels(runtime):
    if hasattr(runtime, "channels"):
        return runtime.channels
    return runtime.storage.channels


def state(runtime):
    storage = runtime.storage
    if storage is None:
        return None
    result = storage.snapshot()
    if hasattr(storage, "routing_energies"):
        result.update(
            buffer_temperature=storage.buffer_temperature,
            routing_energies=storage.routing_energies.tolist(),
        )
    return result


def run_observed(runtime):
    attempts = []
    original = runtime.simulation._timestep

    def timestep(*args, **kwargs):
        before = state(runtime)
        result = original(*args, **kwargs)
        after = state(runtime)
        if not result[0]:
            assert before == after
        outputs = runtime.simulation.blocks[0].outputs.to_array().tolist()
        calls = getattr(runtime.storage, "calls", None)
        attempts.append((result, before, after, outputs, calls))
        return result

    runtime.simulation._timestep = timestep
    try:
        runtime.run()
    finally:
        runtime.simulation._timestep = original
    times, data = runtime.scope.read()
    assert len(times) == sum(bool(a[0][0]) for a in attempts) + 1
    assert times[0] == 0
    assert times[-1] == runtime.scenario.duration_s
    assert np.all(np.diff(times) > 0)
    assert any(not a[0][0] for a in attempts)
    assert data.shape[0] == len(channels(runtime))
    return dict(
        times=times.copy(),
        data=data.copy(),
        dt=np.array(runtime.scope.step_sizes),
        observations=copy.deepcopy(getattr(runtime.scope, "observations", [])),
        attempts=attempts,
        final=state(runtime),
        switches=copy.deepcopy(
            getattr(getattr(runtime, "pump", None), "switches", [])
        ),
    )


def assert_trace_equal(left, right):
    for key in ("times", "data", "dt"):
        np.testing.assert_array_equal(left[key], right[key])
    for key in ("observations", "attempts", "final", "switches"):
        assert left[key] == right[key], key


@pytest.mark.parametrize(
    "kind", ["mixed", "stratified", "ground", "routed", "piped"]
)
def test_legacy_and_production_transfers(tmp_path, kind):
    if kind != "mixed":
        pytest.importorskip("thermal_energy_storage_model")
    if kind in ("mixed", "stratified"):
        path = pump_case(
            tmp_path, stratified=kind == "stratified", irradiance=(0, 800, 0)
        )
    elif kind == "ground":
        path = solar_scenario(tmp_path)
    else:
        path = fixture_scenario(tmp_path, cold=True)
        if kind == "piped":
            raw = read_yaml(path)
            piped_plant = PROJECT / "plant_tempelhof_solar_70.yaml"
            common_field = "collectors" in read_yaml(piped_plant)["components"]
            controls = (
                "controls_tempelhof_solar_70.yaml"
                if common_field
                else "controls_tempelhof_direct_buffer.yaml"
            )
            raw["initial_state"]["buffer"] = {
                "temperatures_deg_c": [20.0] * 5,
            }
            raw.update(
                plant=str(piped_plant),
                controls=str(PROJECT / controls),
            )
            path.write_text(yaml.safe_dump(raw))
    plant, scenario = load_configuration(path)
    production = build_simulation(plant, scenario)
    legacy = legacy_transfers(build_simulation(plant, scenario))
    assert channels(production) == channels(legacy)
    assert len(production.simulation.connections) == (
        1 if kind in ("routed", "piped") else 4
    )
    first = run_observed(legacy)
    second = run_observed(production)
    assert_trace_equal(first, second)
    assert_trace_equal(second, run_observed(production))
    assert_trace_equal(first, run_observed(legacy))
    names = channels(production)
    solar = (
        "routing_new_charge_energy_j"
        if kind in ("routed", "piped")
        else "solar_energy_j"
    )
    assert second["data"][names.index(solar), -1] > 0
    if kind in ("mixed", "stratified"):
        assert [s[1] for s in second["switches"]] == [1, 0]
    for time in (3600, 7200):
        assert time in second["times"]
    directories = [tmp_path / "legacy", tmp_path / "production"]
    for runtime, directory in zip(
        (legacy, production), directories, strict=True
    ):
        balances = runtime.export(directory)
        assert all(v["within_tolerance"] for v in balances.values())
    csvs = {p.name: p.read_bytes() for p in directories[0].glob("*.csv")}
    assert csvs
    assert csvs == {
        p.name: p.read_bytes() for p in directories[1].glob("*.csv")
    }


def test_base_publication_preserves_routing_suffix_and_capacity(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage

    runtime = build_simulation(
        *load_configuration(fixture_scenario(tmp_path, cold=True))
    )
    storage = runtime.storage
    offset = storage.channels.index("buffer_temperature_k")
    count = len(storage.channels)
    sentinel = np.arange(count - offset) + 12345.0
    storage.outputs[offset:count] = sentinel
    TwoCircuitStorage.update(storage, 0)
    assert len(storage.outputs) == count
    np.testing.assert_array_equal(storage.outputs[offset:count], sentinel)
    storage.update(0)
    assert len(storage.outputs) == count
    assert storage.outputs[offset] == storage.buffer_temperature
    runtime.run()
    final = storage.outputs.to_array()
    storage.reset()
    storage.update(0)
    assert len(storage.outputs) == count
    assert (
        storage.outputs[offset]
        == (runtime.scenario.initial_state["buffer"]["temperature_k"])
    )
    assert np.all(
        storage.outputs[offset + 1 : offset + 1 + len(storage.rate_names)] == 0
    )
    assert not np.array_equal(final, storage.outputs.to_array())
