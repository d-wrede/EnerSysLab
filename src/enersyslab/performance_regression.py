"""Stored-reference assessment over the existing numerical benchmark runner."""

import hashlib
import json
import platform
import socket
import subprocess
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from pydantic import Field, model_validator

from enersyslab.config import Contract, read_yaml
from enersyslab.numerical_benchmark import (
    Benchmark,
    Settings,
    window_configuration,
)
from enersyslab.numerical_comparison import (
    compare_channels,
    numeric_channels,
    override_settings,
    run_comparison,
)


class Case(Contract):
    window: str
    duration_s: float = Field(default=86400, gt=0, allow_inf_nan=False)
    graph_duration_s: float | None = Field(
        default=None, gt=0, allow_inf_nan=False
    )
    horizon_reference: str | None = None
    settings: Settings = Field(default_factory=Settings)


class Performance(Contract):
    performance_version: str = "1"
    benchmark: str
    cases: dict[str, Case] = Field(min_length=1)

    @model_validator(mode="after")
    def horizon_pairs(self):
        for name, case in self.cases.items():
            if (
                case.graph_duration_s is not None
                and case.graph_duration_s < case.duration_s
            ):
                raise ValueError(
                    "Graph horizon must cover the executed prefix"
                )
            if case.horizon_reference is None:
                continue
            other = self.cases.get(case.horizon_reference)
            if other is None or case.horizon_reference == name:
                raise ValueError("Horizon reference must name another case")
            if other.duration_s != case.duration_s:
                raise ValueError("Horizon pairs must execute equal prefixes")
        return self


def environment():
    """Conservative same-host comparison, including CPU identity."""
    cpu = Path("/proc/cpuinfo")
    model = (
        next(
            (
                s
                for s in cpu.read_text().splitlines()
                if s.startswith("model name")
            ),
            platform.processor(),
        )
        if cpu.exists()
        else platform.processor()
    )
    return dict(
        platform=platform.platform(),
        machine=platform.machine(),
        cpu=model,
        host_sha256=hashlib.sha256(socket.gethostname().encode()).hexdigest(),
    )


def portable_configuration(config, identity):
    """Content identity independent of checkout and prepared-file location."""
    data = config.model_dump(mode="json")
    for name, hashes in identity["input_sha256"].items():
        for field, checksum in hashes.items():
            data["scenario"]["sources"][name][field] = f"sha256:{checksum}"
    return data


def physical_metrics(run):
    """Native physical summaries; work diagnostics are assessed separately."""
    return dict(
        assemblies={
            name: {
                k: v
                for k, v in summary.items()
                if k in ("energies_j", "storages", "boilers")
            }
            for name, summary in run["assemblies"].items()
        },
        observations=run.get("observations", {}),
    )


def assess_run(reference, current, *, comparable, warning=0.1, limit=0.2):
    """Repeated slowdowns confirm timing only in a comparable environment."""
    if not 0 <= warning < limit:
        raise ValueError("Require 0 <= warning < regression limit")
    if not reference.get("passed") or not current.get("passed"):
        return dict(status="failed", reason="Runtime or balance failure")
    same = (
        reference["effective_configuration"]
        == current["effective_configuration"]
    )
    difference = compare_channels(
        physical_metrics(reference), physical_metrics(current)
    )
    result_changes = {
        k: v
        for k, v in difference["channels"].items()
        if v["absolute"] > 1e-3
        and (v["relative"] is None or abs(v["relative"]) > 1e-8)
    }
    results_ok = (
        same
        and not result_changes
        and not (
            difference["missing_in_candidate"]
            or difference["missing_in_reference"]
        )
    )
    old = numeric_channels(reference["work"])
    repetitions = current.get("repetition_diagnostics", [current])
    work_samples = [numeric_channels(r["work"]) for r in repetitions]
    new = {
        k: max(sample[k] for sample in work_samples if k in sample)
        for k in set().union(*(sample.keys() for sample in work_samples))
    }
    work_difference = compare_channels(old, new)
    # Residual magnitudes are accuracy diagnostics rather than work counts.
    work_changes = {
        k: v
        for k, v in work_difference["channels"].items()
        if v["difference"] != 0
    }
    work_regressions = [
        k
        for k in old.keys() & new.keys()
        if not any(s in k for s in ("residual_k", "residual_w", "per_call"))
        and new[k]
        > (
            old[k]
            if any(s in k for s in ("fail", "retr", "fallback"))
            else max(old[k] * 1.1, old[k] + 2)
        )
    ]
    work_ok = (
        not work_regressions
        and not (
            work_difference["missing_in_candidate"]
            or work_difference["missing_in_reference"]
        )
        and all(old.keys() <= sample.keys() for sample in work_samples)
        and all(
            r["accepted_intervals"] == reference["accepted_intervals"]
            and r["rejected_attempts"] <= reference["rejected_attempts"]
            for r in repetitions
        )
    )
    change = (
        current["median_simulation_s"] / reference["median_simulation_s"] - 1
    )
    repeated = len(current["simulation_s"]) >= 3 and all(
        t > reference["median_simulation_s"] * (1 + limit)
        for t in current["simulation_s"]
    )
    above_limit = current["median_simulation_s"] > reference[
        "median_simulation_s"
    ] * (1 + limit)
    above_warning = current["median_simulation_s"] > reference[
        "median_simulation_s"
    ] * (1 + warning)
    confirmed = comparable and same and above_limit and repeated
    status = (
        "failed"
        if not results_ok or not work_ok
        else "regression"
        if confirmed
        else "potential_regression"
        if above_limit
        else "warning"
        if above_warning
        else "ok"
    )
    return dict(
        status=status,
        integration_change=change,
        timing_comparable=comparable and same,
        repeated_slowdown=repeated,
        results_ok=results_ok,
        work_ok=work_ok,
        result_changes=result_changes,
        work_changes=work_changes,
        work_regressions=work_regressions,
        missing_work=work_difference["missing_in_candidate"],
        added_work=work_difference["missing_in_reference"],
        configuration_match=same,
    )


def assess_horizon(baseline, current, *, warning=0.1, limit=0.2):
    """Compare equal prefixes of full graphs measured on the same host."""
    from copy import deepcopy

    if not baseline.get("passed") or not current.get("passed"):
        return dict(status="failed", reason="Runtime or balance failure")
    aligned = deepcopy(baseline)
    old_config = aligned["effective_configuration"]
    old_config["scenario"]["duration_s"] = current["effective_configuration"][
        "scenario"
    ]["duration_s"]
    assessment = assess_run(
        aligned, current, comparable=True, warning=warning, limit=limit
    )
    exact = all(
        r["history_sha256"] == baseline["history_sha256"]
        and r["work"] == baseline["work"]
        for r in current["repetition_diagnostics"]
    ) and all(
        r["history_sha256"] == baseline["history_sha256"]
        and r["work"] == baseline["work"]
        for r in baseline["repetition_diagnostics"]
    )
    bounded = (
        current["events"]["registered_objects"]
        <= baseline["events"]["registered_objects"]
    )
    assessment.update(
        exact_history_and_work=exact, bounded_event_objects=bounded
    )
    if not exact or not bounded:
        assessment["status"] = "failed"
    return assessment


def run_performance(
    path, output, reference_path, *, record=False, warning=0.1, limit=0.2
):
    """Three serial unprofiled runs per case; never replace a reference."""
    path, output, reference_path = map(Path, (path, output, reference_path))
    if not 0 <= warning < limit:
        raise ValueError("Require 0 <= warning < regression limit")
    if record and reference_path.exists():
        raise ValueError(
            "Reference exists; explicitly choose a new versioned file"
        )
    if output.resolve() == reference_path.resolve():
        raise ValueError("Output must differ from the stored reference")
    spec = Performance.model_validate(read_yaml(path))
    if spec.performance_version != "1":
        raise ValueError("Unsupported performance version")
    benchmark_path = path.parent / spec.benchmark
    benchmark = Benchmark.model_validate(read_yaml(benchmark_path))
    if benchmark.benchmark_version != "1":
        raise ValueError("Unsupported numerical benchmark version")
    unknown = {
        c.window for c in spec.cases.values()
    } - benchmark.windows.keys()
    if unknown:
        raise ValueError(f"Unknown performance windows: {sorted(unknown)}")
    reference = None if record else json.loads(reference_path.read_text())
    if reference is not None and set(reference["cases"]) != set(spec.cases):
        raise ValueError("Performance case set differs from stored reference")
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).parents[2], text=True
    ).strip()
    report = dict(
        reference_commit=revision,
        assessment_thresholds=dict(
            warning_fraction=warning,
            regression_fraction=limit,
            work_increase_fraction=0.1,
            work_increase_floor=2,
            result_absolute_si=1e-3,
            result_relative=1e-8,
        ),
        environment=environment(),
        cases={},
        source_sha256={
            str(p.relative_to(Path(__file__).parent)): hashlib.sha256(
                p.read_bytes()
            ).hexdigest()
            for p in sorted(Path(__file__).parent.rglob("*.py"))
        },
        git_dirty=bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"],
                cwd=Path(__file__).parents[2],
                text=True,
            ).strip()
        ),
        measurement=(
            "Three serial unprofiled fresh runtimes; "
            "no warmup; caches retained"
        ),
        timing_scope=(
            "Initialization: build/load; integration: run and gates; "
            "export: native archive; total: all three phases"
        ),
    )
    print(
        "case                 integration    change  status / results / work",
        flush=True,
    )
    for name, case in spec.cases.items():
        window = benchmark.windows[case.window].model_copy(
            update=dict(duration_s=case.graph_duration_s or case.duration_s)
        )
        try:
            config = window_configuration(
                benchmark_path.parent / benchmark.scenario,
                window,
                benchmark_path.parent,
            )
            config = override_settings(
                config, benchmark.reference.paths(config)
            )
            config = override_settings(config, case.settings.paths(config))
            with TemporaryDirectory(prefix="enersyslab-performance-") as temp:
                run = run_comparison(
                    config,
                    {},
                    repetitions=3,
                    warmup=False,
                    probe_duration_s=case.duration_s
                    if case.graph_duration_s
                    else None,
                    export_directory=Path(temp),
                )["runs"]["reference"]
        except (ValueError, RuntimeError) as exc:
            report["cases"][name] = dict(status="failed", reason=str(exc))
            print(f"{name:20} failed: {exc}", flush=True)
            continue
        except FileNotFoundError as exc:
            report["cases"][name] = dict(status="unavailable", reason=str(exc))
            print(f"{name:20} unavailable: {exc}", flush=True)
            continue
        run["effective_configuration"] = portable_configuration(
            config, run["identity"]
        )
        run["initialization_note"] = window.initialization_note
        if record:
            assessment = dict(status="recorded" if run["passed"] else "failed")
        elif name not in reference["cases"]:
            assessment = dict(status="failed", reason="Missing reference case")
        else:
            old = reference["cases"][name]["run"]
            comparable = (
                report["environment"] == reference["environment"]
                and old["identity"]["python"] == run["identity"]["python"]
                and old["identity"]["dependencies"]
                == run["identity"]["dependencies"]
            )
            assessment = assess_run(
                old, run, comparable=comparable, warning=warning, limit=limit
            )
        report["cases"][name] = dict(run=run, **assessment)
        change = assessment.get("integration_change", 0)
        print(
            f"{name:20} {run.get('median_simulation_s', 0):8.3f}s "
            f"{change:+7.1%}  {assessment['status']} / "
            f"results={assessment.get('results_ok', run['passed'])} / "
            f"work={assessment.get('work_ok', 'recorded')}",
            flush=True,
        )
        if not record:
            comparability = (
                "same environment"
                if assessment.get("timing_comparable")
                else "LIMITED"
            )
            print(
                f"  timing comparability: {comparability}",
                flush=True,
            )
            if assessment.get("reason") or run.get("failure"):
                print(
                    f"  {assessment.get('reason', run.get('failure'))}",
                    flush=True,
                )
            for key in assessment.get("result_changes", {}):
                print(f"  changed result: {key}", flush=True)
            for key in assessment.get("missing_work", []):
                print(f"  unavailable work: {key}", flush=True)
            for key in assessment.get("added_work", []):
                print(f"  new work channel: {key}", flush=True)
            if assessment.get("configuration_match") is False:
                print("  configuration/input identity differs", flush=True)
            for key, value in assessment.get("work_changes", {}).items():
                print(f"  work {key}: {value['difference']:+g}", flush=True)
        if run["passed"]:
            print(
                "  phases median s: "
                + ", ".join(
                    f"{k}={median(run[k]):.3f}"
                    for k in (
                        "initialization_s",
                        "simulation_s",
                        "export_s",
                        "total_s",
                    )
                ),
                flush=True,
            )
    report["horizon_comparisons"] = {}
    for name, case in spec.cases.items():
        if case.horizon_reference is None:
            continue
        baseline = report["cases"].get(case.horizon_reference, {}).get("run")
        current = report["cases"][name].get("run")
        if baseline is None or current is None:
            assessment = dict(
                status="unavailable", reason="Missing horizon pair"
            )
        else:
            assessment = assess_horizon(
                baseline, current, warning=warning, limit=limit
            )
        report["horizon_comparisons"][name] = assessment
        print(f"  horizon {name}: {assessment['status']}", flush=True)
    statuses = [c["status"] for c in report["horizon_comparisons"].values()]
    statuses += [c["status"] for c in report["cases"].values()]
    report["exit_status"] = (
        1
        if any(s in ("failed", "regression") for s in statuses)
        else 2
        if "unavailable" in statuses
        else 0
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    if record and report["exit_status"] == 0:
        with reference_path.open("x") as stream:
            stream.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report
