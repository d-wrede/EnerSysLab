"""Hardware-free assessment checks and public CLI integration."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from enersyslab.cli import main
from enersyslab.performance_regression import assess_run, run_performance


def run(seconds=1):
    return dict(
        passed=True,
        effective_configuration={"input": "sha256:frozen"},
        assemblies={"unit": {"energies_j": {"heat": 100, "unmet": 0}}},
        work={"unit": {"evaluations": 100, "convergence_failures": 0}},
        accepted_intervals=10,
        rejected_attempts=0,
        simulation_s=[seconds] * 3,
        median_simulation_s=seconds,
    )


@pytest.mark.parametrize(
    ("seconds", "status"),
    [
        (1.05, "ok"),
        (1.10, "ok"),
        (1.15, "warning"),
        (1.20, "warning"),
        (1.25, "regression"),
    ],
)
def test_runtime_thresholds_require_repeated_comparable_measurements(
    seconds, status
):
    assert assess_run(run(), run(seconds), comparable=True)["status"] == status
    if status == "regression":
        assert (
            assess_run(run(), run(seconds), comparable=False)["status"]
            == "potential_regression"
        )
        noisy = run(seconds)
        noisy["simulation_s"] = [1, seconds, seconds]
        assert (
            assess_run(run(), noisy, comparable=True)["status"]
            == "potential_regression"
        )


@pytest.mark.parametrize(
    "mutation",
    [
        "work",
        "failure",
        "missing",
        "result",
        "zero",
        "input",
        "reject",
        "balance",
    ],
)
def test_physics_work_and_identity_are_independent_of_hardware(mutation):
    candidate = run()
    if mutation == "work":
        candidate["work"]["unit"]["evaluations"] = 120
    elif mutation == "failure":
        candidate["work"]["unit"]["convergence_failures"] = 1
    elif mutation == "missing":
        del candidate["work"]["unit"]["evaluations"]
    elif mutation == "result":
        candidate["assemblies"]["unit"]["energies_j"]["heat"] += 1
    elif mutation == "zero":
        candidate["assemblies"]["unit"]["energies_j"]["unmet"] = 1
    elif mutation == "input":
        candidate["effective_configuration"] = {}
    elif mutation == "reject":
        candidate["rejected_attempts"] = 1
    else:
        candidate["passed"] = False
    assert assess_run(run(), candidate, comparable=False)["status"] == "failed"


def test_work_bounds_allow_small_changes_and_configuration_is_immutable():
    reference, candidate = run(), run()
    saved = deepcopy(reference)
    candidate["work"]["unit"]["evaluations"] = 105
    assessment = assess_run(reference, candidate, comparable=True)
    assert assessment["status"] == "ok"
    assert assessment["work_changes"]["unit.evaluations"]["difference"] == 5
    assert reference == saved
    with pytest.raises(ValueError):
        assess_run(reference, candidate, comparable=True, warning=0.3)


def specification(tmp_path):
    root = Path(__file__).parents[1]
    benchmark = tmp_path / "benchmark.yaml"
    benchmark.write_text(
        yaml.safe_dump(
            dict(
                benchmark_version="1",
                scenario=str(root / "examples/modular_routing/scenario.yaml"),
                windows={"short": {"duration_s": 75}},
                reference={"max_dt_s": 75},
                candidates={"same": {}},
            )
        )
    )
    entry = tmp_path / "performance.yaml"
    entry.write_text(
        yaml.safe_dump(
            dict(
                performance_version="1",
                benchmark="benchmark.yaml",
                cases={"public": {"window": "short", "duration_s": 75}},
            )
        )
    )
    return entry


def test_cli_records_once_compares_and_reports_confirmed_regression(
    tmp_path, capsys
):
    entry = specification(tmp_path)
    reference, output = tmp_path / "ref.json", tmp_path / "out.json"
    args = ["compare-numerics", str(entry), "--output", str(output)]
    assert main(args + ["--record-performance-reference", str(reference)]) == 0
    frozen = reference.read_bytes()
    saved = json.loads(frozen)
    run_record = saved["cases"]["public"]["run"]
    assert len(run_record["repetition_diagnostics"]) == 3
    for phase in ("initialization_s", "simulation_s", "export_s", "total_s"):
        assert len(run_record[phase]) == 3
        assert all(t > 0 for t in run_record[phase])
    assert (
        run_record["effective_configuration"]["scenario"]["duration_s"] == 75
    )
    assert main(args + ["--record-performance-reference", str(reference)]) == 1
    assert reference.read_bytes() == frozen
    # Controlled timing exercises CLI status without machine limits.
    run_record["median_simulation_s"] = 1e-12
    reference.write_text(json.dumps(saved))
    assert main(args + ["--performance-reference", str(reference)]) == 1
    report = json.loads(output.read_text())
    assert report["cases"]["public"]["status"] == "regression"
    assert "results=True" in capsys.readouterr().out
    with pytest.raises(ValueError, match="Output must differ"):
        run_performance(entry, reference, reference)


def test_missing_local_inputs_are_explicit_and_never_recorded(
    tmp_path, monkeypatch
):
    import enersyslab.performance_regression as performance

    def missing(*args):
        raise FileNotFoundError("local prepared weather.csv absent")

    monkeypatch.setattr(performance, "window_configuration", missing)
    reference = tmp_path / "ref.json"
    report = run_performance(
        specification(tmp_path), tmp_path / "out.json", reference, record=True
    )
    assert report["exit_status"] == 2
    assert report["cases"]["public"]["status"] == "unavailable"
    assert not reference.exists()


@pytest.mark.parametrize("rejected", [False, True])
def test_earlier_repetition_work_cannot_be_hidden_by_last_run(rejected):
    candidate = run()
    costly = run()
    if rejected:
        costly["rejected_attempts"] = 1
    else:
        costly["work"]["unit"]["evaluations"] *= 2
    candidate["repetition_diagnostics"] = [costly, run(), run()]
    assert assess_run(run(), candidate, comparable=True)["status"] == "failed"


def test_horizon_assessment_requires_structure_and_exact_prefix():
    from enersyslab.performance_regression import assess_horizon

    baseline = run()
    baseline.update(
        effective_configuration={"scenario": {"duration_s": 86400}},
        history_sha256="exact-accepted-history",
        events={"registered_objects": 1},
    )
    baseline["repetition_diagnostics"] = [deepcopy(baseline)] * 3
    current = deepcopy(baseline)
    current["effective_configuration"]["scenario"]["duration_s"] *= 365
    assert assess_horizon(baseline, current)["status"] == "ok"
    frozen = deepcopy(baseline)
    for key, value in (
        ("history_sha256", "changed"),
        ("events", {"registered_objects": 8759}),
        ("work", {"unit": {"evaluations": 101}}),
    ):
        changed = deepcopy(current)
        changed[key] = value
        if key != "events":
            changed["repetition_diagnostics"][0][key] = value
        assert assess_horizon(baseline, changed)["status"] == "failed"
    assert baseline == frozen


@pytest.mark.parametrize("mutation", ["short", "unknown", "self", "prefix"])
def test_invalid_horizon_specifications_fail_before_execution(mutation):
    from enersyslab.performance_regression import Performance

    data = dict(
        benchmark="unused.yaml",
        cases={
            "day": {"window": "winter"},
            "year": {
                "window": "winter",
                "graph_duration_s": 31536000,
                "horizon_reference": "day",
            },
        },
    )
    case = data["cases"]["year"]
    if mutation == "short":
        case["graph_duration_s"] = 1
    elif mutation == "unknown":
        case["horizon_reference"] = "absent"
    elif mutation == "self":
        case["horizon_reference"] = "year"
    else:
        case["duration_s"] = 3600
    with pytest.raises(ValueError):
        Performance.model_validate(data)


def test_horizon_runtime_failure_retains_failed_assessment():
    from enersyslab.performance_regression import assess_horizon

    assert assess_horizon({"passed": False}, run())["status"] == "failed"
