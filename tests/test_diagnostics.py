"""Deterministic accounting and numerical invariance of diagnostics."""

import csv
import json
import sys
from contextlib import ExitStack
from pathlib import Path

import numpy as np
import pytest

from enersyslab.cli import main
from enersyslab.config import load_configuration
from enersyslab.diagnostics.duration import override_duration, parse_duration
from enersyslab.diagnostics.instrumentation import (
    Timings,
    instrument_runtime,
    optional_profiler,
)
from enersyslab.simulation import build_simulation
from tests.test_simulation import write_case

EXAMPLE = (
    Path(__file__).parents[1]
    / "examples/thermal_loop/scenarios/synthetic.yaml"
)


@pytest.mark.parametrize(
    "value,expected",
    [("12h", 43200), ("7d", 604800), ("30d", 2592000), (".5m", 30), ("1", 1)],
)
def test_duration(value, expected):
    assert parse_duration(value) == expected


@pytest.mark.parametrize("value", ["0", "-1h", "nan", "inf", "1y", "1d junk"])
def test_bad_duration(value):
    with pytest.raises(ValueError):
        parse_duration(value)


def test_nested_scopes_and_exception_accounting():
    ticks = iter([0, 10, 30, 60, 70, 90])
    timings = Timings(clock=lambda: next(ticks))
    with timings.scope("outer"), timings.scope("inner", "tank", "mixed"):
        pass
    with pytest.raises(RuntimeError), timings.scope("failure"):
        raise RuntimeError
    rows = {r["operation"]: r for r in timings.rows(100)}
    assert rows["outer"]["inclusive_s"] == 60e-9
    assert rows["outer"]["exclusive_s"] == 40e-9
    assert rows["inner"]["exclusive_s"] == 20e-9
    assert rows["inner"]["instance_id"] == "tank"
    assert rows["failure"]["count"] == 1
    assert sum(r["exclusive_percent"] for r in rows.values()) == 80
    assert not timings.stack


def test_optional_dependency_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyinstrument", None)
    assert optional_profiler(None) is None
    with pytest.raises(ValueError, match="extra profiling"):
        optional_profiler("pyinstrument")


def test_duration_does_not_mutate_configuration():
    _, scenario = load_configuration(EXAMPLE)
    original = scenario.model_dump()
    effective = override_duration(scenario, 60)
    assert effective.duration_s == 60
    assert scenario.model_dump() == original
    assert effective._source_files == scenario._source_files
    for bad in (0, -1, float("nan"), float("inf"), scenario.duration_s + 1):
        with pytest.raises(ValueError):
            override_duration(scenario, bad)


def test_rejections_and_exact_numerical_equivalence(tmp_path):
    path = write_case(tmp_path / "case", ua=2000)
    plant, scenario = load_configuration(path)
    plain = build_simulation(plant, scenario).run()
    measured = build_simulation(plant, scenario)
    original = measured.simulation._timestep
    timings = Timings()
    with ExitStack() as patches:
        solver = instrument_runtime(measured, plant, timings, patches)
        measured.run()
    assert measured.simulation._timestep == original
    for a, b in zip(
        plain.scopes["tank"].read(),
        measured.scopes["tank"].read(),
        strict=True,
    ):
        np.testing.assert_array_equal(a, b)
    stats = solver.as_dict()
    assert stats["rejected_steps"] > 0
    assert stats["rejected_attempt_wall_s"] > 0
    assert (
        stats["accepted_steps"] == len(measured.scopes["tank"].step_sizes) - 1
    )
    assert stats["accepted_dt_min_s"] > 0
    assert stats["accepted_dt_mean_s"] == pytest.approx(
        scenario.duration_s / stats["accepted_steps"]
    )
    assert any(r["instance_id"] == "tank" for r in timings.rows(1e9))


def test_cli_serialization_and_effective_duration(tmp_path):
    output = tmp_path / "profile"
    assert (
        main(
            [
                "simulate",
                str(EXAMPLE),
                "--duration",
                "1m",
                "--profile",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    diagnostics = output / "diagnostics"
    summary = json.loads(
        (diagnostics / "performance_summary.json").read_text()
    )
    stats = json.loads((diagnostics / "solver_statistics.json").read_text())
    manifest = json.loads((output / "manifest.json").read_text())
    assert summary["actually_simulated_duration_s"] == 60
    assert summary["estimated_target_wall_s"] >= summary["total_wall_s"]
    assert summary["effective_configuration"]["scenario"]["duration_s"] == 60
    assert manifest["performance_run"]["overrides"] == {"duration_s": 60}
    assert stats["accepted_steps"] > 0
    with (diagnostics / "component_timings.csv").open() as stream:
        assert list(csv.DictReader(stream))
    assert not (diagnostics / "profile.html").exists()
    assert main(["simulate", str(EXAMPLE), "--profiler", "pyinstrument"]) == 1
    assert main(["simulate", str(EXAMPLE), "--duration", "0d"]) == 1


def test_pyinstrument_outputs(tmp_path):
    pytest.importorskip("pyinstrument")
    assert (
        main(
            [
                "simulate",
                str(EXAMPLE),
                "--duration",
                "1m",
                "--profile",
                "--profiler",
                "pyinstrument",
                "--output",
                str(tmp_path),
            ]
        )
        == 0
    )
    for name in ("profile.html", "profile.txt", "profile.json"):
        assert (tmp_path / "diagnostics" / name).stat().st_size > 0
    json.loads((tmp_path / "diagnostics/profile.json").read_text())


def test_transactional_adapter_with_real_rejection():
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.tes_1d import run_probe
    from enersyslab.diagnostics.instrumentation import SolverStatistics

    simulation, storage, scope = run_probe()
    reference = scope.read()
    timings = Timings()
    with ExitStack() as patches:
        stats = SolverStatistics()
        stats.attach(simulation, timings, patches)
        simulation.run(2, reset=True)
    assert stats.rejected > 0
    for a, b in zip(reference, scope.read(), strict=True):
        np.testing.assert_array_equal(a, b)
    for attempt in simulation.attempts:
        if not attempt["accepted"]:
            before, after = attempt["before"], attempt["after"]
            assert before["model_sha256"] == after["model_sha256"]
            assert before["temperatures_k"] == after["temperatures_k"]


def test_recursive_aggregation():
    ticks = iter([0, 10, 30, 60])
    timings = Timings(clock=lambda: next(ticks))
    with timings.scope("recursive"), timings.scope("recursive"):
        pass
    (row,) = timings.rows(100)
    assert row["count"] == 2
    assert row["inclusive_s"] == 80e-9
    assert row["exclusive_s"] == 60e-9
    assert row["mean_s"] == 40e-9
    assert row["maximum_s"] == 60e-9


@pytest.mark.parametrize("routing", [False, True, "stratified_buffer"])
def test_weather_and_routing_profile_equivalence(tmp_path, routing):
    if routing == "stratified_buffer":
        pytest.importorskip("thermal_energy_storage_model")
        from tests.test_pellet_cascade import write_case

        path = write_case(tmp_path)
    elif routing:
        pytest.importorskip("thermal_energy_storage_model")
        from tests.test_solar_routing import fixture_scenario

        path = fixture_scenario(tmp_path, cold=True)
    else:
        from tests.test_thermal_system import synthetic_case

        path = synthetic_case(tmp_path, house=True)
    plain = tmp_path / "plain"
    profiled = tmp_path / "measured"
    before = path.read_bytes()
    command = ["simulate", str(path), "--duration", "3h", "--output"]
    assert main([*command, str(plain)]) == 0
    assert main([*command, str(profiled), "--profile"]) == 0
    assert path.read_bytes() == before
    for csv_path in plain.glob("*.csv"):
        assert csv_path.read_bytes() == (profiled / csv_path.name).read_bytes()
    summary = json.loads(
        (profiled / "diagnostics" / "performance_summary.json").read_text()
    )
    if not routing:
        ids = {
            row["instance_id"]
            for row in summary["timings"]
            if row["operation"].startswith("controller.")
        }
        assert {"solar", "biomass", "house"} <= ids
    elif routing == "stratified_buffer":
        assert any(
            row["instance_id"] == "shared"
            and row["model_type"] == "RoutedStorage"
            for row in summary["timings"]
        )
    else:
        assert any(row["instance_id"] == "ptes" for row in summary["timings"])
