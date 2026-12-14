"""Bounded YAML entry point for independent numerical comparison windows."""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from enersyslab.config import Contract, Positive, read_yaml
from enersyslab.modular_config import ModularConfiguration, load_modular
from enersyslab.numerical_comparison import (
    numeric_channels,
    override_settings,
    run_comparison,
)


class Override(Contract):
    path: list[str | int]
    value: float | str


class Settings(Contract):
    profile: Literal["detailed", "engineering", "screening"] | None = None
    max_dt_s: Positive | None = None
    overrides: list[Override] = Field(default_factory=list)

    def paths(self, config):
        """Permit numerical changes only."""
        result = {}
        if self.profile is not None:
            maxima = dict(detailed=75, engineering=300, screening=900)
            result[("scenario", "numerical_profile")] = self.profile
            result[("scenario", "max_dt_s")] = maxima[self.profile]
        if self.max_dt_s is not None:
            result[("scenario", "max_dt_s")] = self.max_dt_s
        for item in self.overrides:
            path = tuple(item.path)
            allowed = (
                len(path) == 3
                and path[:2] == ("scenario", "routed_numerics")
                and path[2]
                in type(config.scenario.routed_numerics).model_fields
            ) or (
                len(path) == 4
                and path[:2] == ("plant", "execution_groups")
                and isinstance(path[2], int)
                and path[3] in ("temperature_tolerance_k", "nonlinear_solver")
            )
            if not allowed:
                raise ValueError(f"Not a numerical override: {path}")
            if path in result:
                raise ValueError(f"Duplicate numerical override: {path}")
            result[path] = item.value
        return result


class Window(Contract):
    start_s: float = Field(default=0, ge=0, allow_inf_nan=False)
    duration_s: Positive
    initial_state: dict = Field(default_factory=dict)
    initial_state_from: str | None = None
    initialization_note: str = (
        "Scenario state; controller hysteresis starts fresh"
    )


class Criterion(Contract):
    # Path into differences: e.g. summary.channels.thermal.energies_j.unmet
    section: str = "summary"
    channel: str
    absolute: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    relative: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Benchmark(Contract):
    benchmark_version: str = "1"
    scenario: str
    windows: dict[str, Window] = Field(min_length=1)
    reference: Settings
    candidates: dict[str, Settings] = Field(min_length=1)
    criteria: list[Criterion] = Field(default_factory=list)
    repetitions: int = Field(default=1, ge=1)


def assess(difference, criteria):
    """All configured bounds must pass; unavailable values cannot pass."""
    if not difference.get("comparable"):
        return dict(status="failed", criteria=[])
    checks = []
    for rule in criteria:
        if rule.section.startswith("history:"):
            assembly = rule.section.removeprefix("history:")
            value = (
                difference.get("histories", {})
                .get(assembly, {})
                .get("channels", {})
                .get(rule.channel, {})
            )
            absolute, relative = value.get("max_absolute"), None
        else:
            value = (
                difference.get(rule.section, {})
                .get("channels", {})
                .get(rule.channel, {})
            )
            absolute, relative = value.get("absolute"), value.get("relative")
        # Zero against zero meets every nonnegative relative error bound.
        # A nonzero difference against zero remains unavailable and fails.
        if (
            not rule.section.startswith("history:")
            and relative is None
            and absolute == 0
        ):
            relative = 0.0
        bounds = [(rule.absolute, absolute), (rule.relative, relative)]
        configured = [(limit, v) for limit, v in bounds if limit is not None]
        passed = bool(configured) and all(
            v is not None and abs(v) <= limit for limit, v in configured
        )
        checks.append(
            dict(
                rule=rule.model_dump(),
                passed=passed,
                absolute=absolute,
                relative=relative,
            )
        )
    return dict(
        status=(
            "not_assessed"
            if not criteria
            else "accepted"
            if all(c["passed"] for c in checks)
            else "rejected"
        ),
        criteria=checks,
    )


def window_configuration(scenario_path, window, restart_root):
    """Resolve an existing independent window without changing its physics."""
    config = load_modular(
        scenario_path,
        initial_state_from=(
            restart_root / window.initial_state_from
            if window.initial_state_from
            else None
        ),
    )
    data = config.model_dump()
    scenario = data["scenario"]
    scenario["duration_s"] = window.duration_s
    for source in scenario["sources"].values():
        source["time_offset_s"] += window.start_s
    # Synthetic schedules use the same local calendar shift as source data.
    for schedule in scenario["inputs"].values():
        prior = [r for r in schedule if r["time_s"] <= window.start_s]
        later = [
            dict(r, time_s=r["time_s"] - window.start_s)
            for r in schedule
            if window.start_s
            < r["time_s"]
            < window.start_s + window.duration_s
        ]
        schedule[:] = ([dict(prior[-1], time_s=0)] if prior else []) + later
    for owner, state in window.initial_state.items():
        if owner not in scenario["initial_state"]:
            raise ValueError(f"Unknown initial state owner: {owner}")
        scenario["initial_state"][owner] = state
    config = type(config).model_validate(data)
    return config


def run_benchmark(path, output):
    """Run independent initial problems with one reference per repetition."""
    path, output = Path(path).resolve(), Path(output)
    spec = Benchmark.model_validate(read_yaml(path))
    if spec.benchmark_version != "1" or "reference" in spec.candidates:
        raise ValueError(
            "Unsupported benchmark version or reserved candidate name"
        )
    base = load_modular(path.parent / spec.scenario)
    if not isinstance(base, ModularConfiguration):
        raise ValueError("Benchmark requires a plant-1 modular scenario")
    from enersyslab.diagnostics.instrumentation import reproducibility

    provenance = reproducibility(
        path.parent / spec.scenario,
        base.plant,
        base.scenario,
        "unprofiled",
        None,
        configuration=base,
    )
    provenance.update(
        benchmark_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        implementation_sha256={
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in Path(__file__).parent.glob("numerical_*.py")
        },
    )
    # Validate every numerical case before any expensive execution.
    ref = override_settings(base, spec.reference.paths(base))
    candidates = {
        n: settings.paths(ref) for n, settings in spec.candidates.items()
    }
    for settings in candidates.values():
        override_settings(ref, settings)
    reports = {}
    print(
        "window       case                       seconds speedup "
        "accepted rejected assessment",
        flush=True,
    )
    for name, window in spec.windows.items():
        config = window_configuration(
            path.parent / spec.scenario, window, path.parent
        )
        config = override_settings(config, spec.reference.paths(config))
        report = run_comparison(
            config,
            candidates,
            repetitions=spec.repetitions,
            warmup=False,
            generalized_histories=True,
        )
        reference = report["runs"]["reference"]
        print(
            f"{name:12} {'reference':24} "
            f"{reference.get('median_simulation_s', float('nan')):9.3f}s "
            f"{1.0:6.2f}x {reference['accepted_intervals']:8} "
            f"{reference['rejected_attempts']:8} "
            f"{'passed' if reference['passed'] else 'failed'}",
            flush=True,
        )
        for candidate, difference in report["differences"].items():
            difference["assessment"] = assess(difference, spec.criteria)
            run = report["runs"][candidate]
            print(
                f"{name:12} {candidate:24} "
                f"{run.get('median_simulation_s', float('nan')):9.3f}s "
                f"{difference.get('speedup', float('nan')):6.2f}x "
                f"{run['accepted_intervals']:8} "
                f"{run['rejected_attempts']:8} "
                f"{difference['assessment']['status']}",
                flush=True,
            )
        report["initialization"] = dict(
            note=window.initialization_note,
            state=config.scenario.model_dump(mode="json")["initial_state"],
            limitations=(
                "Fresh controllers and energy books; restart temperatures "
                "are not a full runtime checkpoint"
            ),
        )
        reports[name] = report
        # Checkpoint completed windows.
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(dict(windows=reports), indent=2, allow_nan=False) + "\n"
        )
    totals = {}
    for candidate in ["reference", *spec.candidates]:
        runs = [r["runs"][candidate] for r in reports.values()]
        totals[candidate] = dict(
            complete=all(r["passed"] for r in runs),
            simulation_s=sum(r.get("median_simulation_s", 0) for r in runs),
            # Sum native extensive totals only.
            energy_sums_j={
                key: sum(numeric_channels(r["assemblies"])[key] for r in runs)
                for key in (
                    numeric_channels(runs[0]["assemblies"])
                    if all(r["passed"] for r in runs)
                    else {}
                )
                if ".energies_j." in key or key.endswith("fuel_energy_j")
            },
        )
    aggregate_differences = {}
    from enersyslab.numerical_comparison import compare_channels

    for candidate in spec.candidates:
        a, b = totals["reference"], totals[candidate]
        aggregate_differences[candidate] = dict(
            complete=a["complete"] and b["complete"],
            speedup=a["simulation_s"] / b["simulation_s"]
            if a["complete"] and b["complete"]
            else None,
            energies=compare_channels(a["energy_sums_j"], b["energy_sums_j"]),
            window_assessments={
                n: r["differences"][candidate]["assessment"]["status"]
                for n, r in reports.items()
            },
        )
    result = dict(
        benchmark=spec.model_dump(mode="json"),
        windows=reports,
        totals=totals,
        aggregate_differences=aggregate_differences,
        provenance=provenance,
        limitations=[
            "Reference is a numerical comparator, not physical truth",
            "Independent sums: no seasonal trajectory or annual prediction",
            "No ranking; missing work unavailable; mandatory runtime gates",
            "Unprofiled repetitions as configured; process caches retained",
        ],
    )
    output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result
