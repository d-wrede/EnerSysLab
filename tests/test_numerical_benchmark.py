"""Independent windows, numerical-only changes and unequal-grid semantics."""

import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from enersyslab.numerical_benchmark import (
    Benchmark,
    Criterion,
    Settings,
    assess,
    run_benchmark,
)
from enersyslab.numerical_comparison import compare_time_grids
from tests.test_modular_performance import configuration


def test_unequal_grids_respect_state_command_and_interval_semantics():
    a = [
        dict(time_s=0, dt_s=0, state=0, command=0, mean=0, energy=0),
        dict(time_s=1, dt_s=1, state=1, command=0, mean=2, energy=2),
        dict(time_s=2, dt_s=1, state=2, command=1, mean=4, energy=6),
    ]
    b = [
        dict(time_s=0, dt_s=0, state=0, command=0, mean=0, energy=0),
        dict(time_s=2, dt_s=2, state=2, command=0, mean=3, energy=6),
    ]
    report = compare_time_grids(
        a,
        b,
        dict(
            state="continuous",
            command="discrete",
            mean="interval_mean",
            energy="cumulative",
            missing="continuous",
        ),
    )
    assert report["channels"]["state"]["max_absolute"] == 0
    assert report["channels"]["command"]["time_weighted_absolute"] == 0.5
    assert report["channels"]["mean"]["time_weighted_absolute"] == 1
    assert report["channels"]["mean"]["compared_duration_s"] == 2
    assert report["channels"]["energy"]["change_difference"] == 0
    assert "missing" in report["unavailable"]
    # Endpoint boiler modes are held forwards; no backwards assignment.
    endpoint = compare_time_grids(a, b, {"command": "discrete_endpoint"})
    assert endpoint["channels"]["command"]["max_absolute"] == 0


def test_interpolation_is_bounded_and_invalid_time_order_rejected():
    a = [dict(time_s=1, dt_s=1, state=1), dict(time_s=2, dt_s=1, state=2)]
    b = [dict(time_s=2, dt_s=2, state=2), dict(time_s=3, dt_s=1, state=3)]
    report = compare_time_grids(a, b, {"state": "continuous"})
    assert report["channels"]["state"]["compared_range_s"] == [2, 2]
    with pytest.raises(ValueError, match="increasing"):
        compare_time_grids(a[::-1], b, {"state": "continuous"})


def test_physical_and_strategy_overrides_rejected():
    for path in (
        ["plant", "components", "ptes", "parameters"],
        ["plant", "execution_groups", -1, "strategy"],
        ["controls", "thermal"],
        ["scenario", "duration_s"],
    ):
        with pytest.raises(ValueError, match="Not a numerical"):
            Settings(overrides=[dict(path=path, value=1)]).paths(
                configuration("explicit")
            )


def test_assessment_requires_evidence_and_all_configured_bounds():
    assert assess({"comparable": True}, [])["status"] == "not_assessed"
    rule = Criterion(channel="zero", absolute=2, relative=0.1)
    delta = dict(
        comparable=True,
        summary=dict(channels=dict(zero=dict(absolute=1, relative=None))),
    )
    assert assess(delta, [rule])["status"] == "rejected"
    assert (
        assess(delta, [Criterion(channel="zero", absolute=2)])["status"]
        == "accepted"
    )
    assert assess({"comparable": False}, [rule])["status"] == "failed"


def test_two_windows_are_fresh_and_persist_resolved_settings(tmp_path):
    root = Path(__file__).parents[1]
    document = dict(
        benchmark_version="1",
        scenario=str(root / "examples/modular_plant/scenario.yaml"),
        windows=dict(first=dict(duration_s=10), second=dict(duration_s=10)),
        reference=dict(max_dt_s=5),
        candidates=dict(short=dict(max_dt_s=2.5)),
    )
    entry, output = tmp_path / "study.yaml", tmp_path / "result.json"
    entry.write_text(yaml.safe_dump(document))
    report = run_benchmark(entry, output)
    a, b = [r["runs"]["reference"] for r in report["windows"].values()]
    assert a["assemblies"] == b["assemblies"]
    assert (
        a["identity"]["configuration_sha256"]
        == b["identity"]["configuration_sha256"]
    )
    assert report["totals"]["short"]["complete"]
    assert json.loads(output.read_text()) == report
    assert report["provenance"]["implementation_sha256"]
    assert (
        report["windows"]["first"]["differences"]["short"]["assessment"][
            "status"
        ]
        == "not_assessed"
    )


def test_invalid_window_and_unknown_fields_rejected():
    with pytest.raises(ValidationError):
        Benchmark(scenario="x", windows={}, reference={}, candidates={})
    with pytest.raises(ValidationError):
        Settings(physical_parameter=1)


def test_routed_initial_states_and_native_energy_are_included():
    from enersyslab.numerical_comparison import run_comparison

    report = run_comparison(
        configuration("explicit"),
        {"same": {}},
        warmup=False,
        generalized_histories=True,
    )
    history = report["differences"]["same"]["histories"]["thermal"]
    assert history["channels"]["storages.ptes.temperatures_k[0]"][
        "compared_range_s"
    ] == [0, 150]
    assert (
        history["channels"]["boilers.boiler.fuel_energy_j"][
            "change_difference"
        ]
        == 0
    )
    assert (
        history["channels"]["network.delivered_power_w"]["compared_duration_s"]
        == 150
    )


def test_failed_candidate_does_not_stop_later_cases(monkeypatch):
    from enersyslab import numerical_comparison as comparison

    build = comparison.build_modular

    def failing(config):
        runtime = build(config)
        if config.scenario.max_dt_s == 50:

            def fail():
                raise RuntimeError("Injected candidate failure")

            runtime.run = fail
        return runtime

    monkeypatch.setattr(comparison, "build_modular", failing)
    report = comparison.run_comparison(
        configuration("explicit"),
        {"failed": {("scenario", "max_dt_s"): 50}, "later": {}},
        generalized_histories=True,
        warmup=False,
    )
    assert not report["runs"]["failed"]["passed"]
    assert "Injected candidate failure" in report["runs"]["failed"]["failure"]
    assert report["runs"]["later"]["passed"]


def test_relative_criterion_accepts_equal_zero_channels():
    delta = dict(
        comparable=True,
        summary=dict(channels=dict(zero=dict(absolute=0, relative=None))),
    )
    rule = Criterion(channel="zero", relative=0.02)
    assert assess(delta, [rule])["status"] == "accepted"
    delta["summary"]["channels"]["zero"]["absolute"] = 1
    assert assess(delta, [rule])["status"] == "rejected"
