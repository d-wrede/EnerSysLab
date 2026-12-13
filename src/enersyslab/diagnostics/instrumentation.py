"""Opt-in, aggregate-only wall-clock diagnostics at integration boundaries."""

import csv
import hashlib
import importlib.metadata
import json
import math
import platform
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch


@dataclass
class Timing:
    count: int = 0
    inclusive_ns: int = 0
    exclusive_ns: int = 0
    maximum_ns: int = 0


class Timings:
    """Nested timing scopes for a single-threaded simulation."""

    def __init__(self, clock=perf_counter_ns):
        self.clock = clock
        self.operations = {}
        self.stack = []

    def start(self, key):
        self.stack.append([key, self.clock(), 0])

    def stop(self):
        key, start, children = self.stack.pop()
        elapsed = self.clock() - start
        item = self.operations.setdefault(key, Timing())
        item.count += 1
        item.inclusive_ns += elapsed
        item.exclusive_ns += elapsed - children
        item.maximum_ns = max(item.maximum_ns, elapsed)
        if self.stack:
            self.stack[-1][2] += elapsed
        return elapsed

    @contextmanager
    def scope(self, operation, instance="", model=""):
        self.start((operation, instance, model))
        try:
            yield
        finally:
            self.stop()

    def wrap(self, function, operation, instance="", model=""):
        key = (operation, instance, model)

        @wraps(function)
        def measured(*args, **kwargs):
            self.start(key)
            try:
                return function(*args, **kwargs)
            finally:
                self.stop()

        return measured

    def rows(self, total_ns):
        rows = []
        for (operation, instance, model), item in self.operations.items():
            rows.append(
                dict(
                    operation=operation,
                    instance_id=instance,
                    model_type=model,
                    count=item.count,
                    inclusive_s=item.inclusive_ns / 1e9,
                    exclusive_s=item.exclusive_ns / 1e9,
                    mean_s=item.inclusive_ns / item.count / 1e9,
                    maximum_s=item.maximum_ns / 1e9,
                    inclusive_percent=100 * item.inclusive_ns / total_ns,
                    exclusive_percent=100 * item.exclusive_ns / total_ns,
                )
            )
        return sorted(rows, key=lambda row: row["exclusive_s"], reverse=True)


class SolverStatistics:
    """Observe pinned PathSim _timestep return values without altering them."""

    def __init__(self):
        self.accepted = self.rejected = self.evaluations = self.iterations = 0
        self.minimum = math.inf
        self.maximum = self.total_dt = 0.0
        self.rejected_ns = 0

    def attach(self, simulation, timings, patches):
        original = simulation._timestep

        def attempt(*args, **kwargs):
            before = simulation.time
            start = perf_counter_ns()
            outcome = original(*args, **kwargs)
            elapsed = perf_counter_ns() - start
            success, _, _, evaluations, iterations = outcome
            self.evaluations += evaluations
            self.iterations += iterations
            if success:
                dt = simulation.time - before
                self.accepted += 1
                self.total_dt += dt
                self.minimum = min(self.minimum, dt)
                self.maximum = max(self.maximum, dt)
            else:
                self.rejected += 1
                self.rejected_ns += elapsed
            return outcome

        patches.enter_context(patch.object(simulation, "_timestep", attempt))
        for name in (
            "_buffer",
            "_revert",
            "_update",
            "_solve",
            "_step",
            "_sample",
            "reset",
        ):
            patches.enter_context(
                patch.object(
                    simulation,
                    name,
                    timings.wrap(getattr(simulation, name), "solver." + name),
                )
            )

    def as_dict(self):
        attempts = self.accepted + self.rejected
        return dict(
            accepted_steps=self.accepted,
            rejected_steps=self.rejected,
            rejection_ratio=self.rejected / attempts if attempts else None,
            accepted_dt_min_s=self.minimum if self.accepted else None,
            accepted_dt_mean_s=(
                self.total_dt / self.accepted if self.accepted else None
            ),
            accepted_dt_max_s=self.maximum if self.accepted else None,
            pathsim_evaluations=self.evaluations,
            pathsim_implicit_solver_iterations=self.iterations,
            rejected_attempt_wall_s=self.rejected_ns / 1e9,
            unsupported=[
                "rejection reason (LTE versus event localization)",
                "TES internal substep and Newton iteration counts",
                "rejected-attempt exclusive time (reported time is inclusive)",
            ],
        )


def optional_profiler(selection):
    if selection is None:
        return None
    try:
        from pyinstrument import Profiler
    except ImportError as exc:
        raise ValueError(
            "Pyinstrument requires uv sync --extra profiling "
            "(or uv run --extra profiling enersyslab ...)"
        ) from exc
    return Profiler()


def reproducibility(
    scenario_path, plant, scenario, mode, initial_state, *, configuration=None
):
    effective = dict(
        plant=plant.model_dump(by_alias=True), scenario=scenario.model_dump()
    )
    if getattr(scenario, "controls", None):
        from enersyslab.config import Controls, read_yaml

        effective["controls"] = Controls.model_validate(
            read_yaml(Path(scenario.controls))
        ).model_dump()
    if configuration is not None:
        effective = configuration.model_dump()
    canonical = json.dumps(effective, sort_keys=True, separators=(",", ":"))
    root = Path(__file__).resolve().parents[3]

    def git(*args):
        try:
            result = subprocess.run(
                ["git", *args],
                cwd=root,
                text=True,
                capture_output=True,
                check=True,
            )
            return result.stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    versions = {}
    for name in (
        "enersyslab",
        "pathsim",
        "numpy",
        "pydantic",
        "thermal-energy-storage-1d",
        "pyinstrument",
    ):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    status = git("status", "--porcelain", "--untracked-files=normal")
    source_paths = [*getattr(scenario, "_source_files", []), root / "uv.lock"]
    if configuration is not None:
        from enersyslab.modular_config import read_yaml

        raw = read_yaml(scenario_path)
        source_paths += [scenario_path.resolve()]
        source_paths += [
            (scenario_path.parent / raw[field]).resolve()
            for field in ("plant", "controls")
        ]
        if initial_state:
            restart = Path(initial_state)
            if restart.is_dir():
                restart /= "restart_state.yaml"
            source_paths.append(restart.resolve())
    source_paths += sorted((root / "src/enersyslab").rglob("*.py"))
    source_hashes = {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in source_paths
        if p.is_file()
    }
    return dict(
        source_sha256=source_hashes,
        scenario_identifier=str(scenario_path.resolve()),
        effective_configuration=effective,
        effective_configuration_sha256=hashlib.sha256(
            canonical.encode()
        ).hexdigest(),
        initial_state_reference=str(initial_state) if initial_state else None,
        git_revision=git("rev-parse", "HEAD"),
        git_dirty=bool(status) if status is not None else None,
        python=platform.python_version(),
        dependencies=versions,
        platform=platform.platform(),
        processor=platform.processor(),
        profiling_mode=mode,
        output_recording="native accepted steps, all channels",
    )


def instrument_runtime(runtime, plant, timings, patches):
    """Wrap only this graph's blocks, never third-party source or classes."""
    solver = SolverStatistics()
    solver.attach(runtime.simulation, timings, patches)
    storage = getattr(runtime, "storage", None)
    for index, block in enumerate(runtime.simulation.blocks):
        identity = getattr(block, "diagnostic_identity", None)
        if identity:
            instance, model = identity
        elif block is storage:
            instance = getattr(runtime, "tank_id", None)
            if instance is None:
                candidates = [
                    n
                    for n, c in plant.components.items()
                    if c.model == "stratified_water_1d"
                ]
                instance = candidates[0] if len(candidates) == 1 else "shared"
            model = (
                plant.components[instance].model
                if instance in plant.components
                else type(block).__name__
            )
        else:
            instance, model = f"block:{index}", type(block).__name__
        recording = hasattr(block, "step_sizes")
        methods = (
            ("sample",)
            if recording
            else (
                "update",
                "step",
                "buffer",
                "revert",
                "sample",
                "snapshot",
                "evaluate_interval",
                "copy_trial_model",
                "advance_trial_model",
                "boundary",
                "trial_values",
            )
        )
        for method in methods:
            if hasattr(block, method):
                category = "recording" if recording else "component"
                patches.enter_context(
                    patch.object(
                        block,
                        method,
                        timings.wrap(
                            getattr(block, method),
                            f"{category}.{method}",
                            instance,
                            model,
                        ),
                    )
                )
    return solver


def instrument_functions(timings, patches):
    """Central provider/reduction boundaries and unique weather-role owners.

    Reduced circuits do not expose separate blocks for every component.
    Shared functions are never assigned to an arbitrary repeated role.
    """
    import enersyslab.demand as demand
    import enersyslab.results as results
    import enersyslab.routing_simulation as routing
    import enersyslab.solar as solar
    import enersyslab.try_simulation as weather_runtime
    from enersyslab.weather import WeatherProvider

    patches.enter_context(
        patch.object(
            WeatherProvider,
            "from_csv",
            timings.wrap(WeatherProvider.from_csv, "preparation.weather"),
        )
    )
    for module, name, operation in (
        (solar, "load_solar", "preparation.solar"),
        (demand, "load_demand", "preparation.demand"),
        (weather_runtime, "load_solar", "preparation.solar"),
        (weather_runtime, "load_demand", "preparation.demand"),
        (routing, "load_solar", "preparation.solar"),
        (routing, "load_demand", "preparation.demand"),
        (results, "write_trace", "export.trace"),
        (weather_runtime, "write_trace", "export.trace"),
        (routing, "write_trace", "export.trace"),
        (weather_runtime, "physical_checks", "postprocessing.validation"),
        (weather_runtime, "calendar_report", "postprocessing.calendar"),
    ):
        patches.enter_context(
            patch.object(
                module,
                name,
                timings.wrap(getattr(module, name), operation),
            )
        )


def instrument_roles(timings, patches, plant, controls):
    import enersyslab.thermal as thermal
    import enersyslab.try_simulation as weather_runtime

    for name, model in (
        ("collector_outlet", "simple_collector"),
        ("boiler_heat_power", "biomass_boiler_simple"),
        ("heating_demand", "synthetic_heating_demand"),
        ("delivered_heat", "synthetic_heating_demand"),
    ):
        ids = [
            n
            for n, c in plant.components.items()
            if c.model == model
            or (
                model == "simple_collector"
                and c.model == "quadratic_collector"
            )
        ]
        if len(ids) == 1:
            model = plant.components[ids[0]].model
        identity = ids[0] if len(ids) == 1 else "shared:" + ",".join(ids)
        patches.enter_context(
            patch.object(
                thermal,
                name,
                timings.wrap(
                    getattr(thermal, name), "physical." + name, identity, model
                ),
            )
        )
    if controls:
        for model, names in {
            "solar_proportional": ("solar_command",),
            "boiler_supply": ("boiler_command",),
            "house_supply": ("house_supply_command",),
        }.items():
            identities = [
                n for n, c in controls.controllers.items() if c.model == model
            ]
            if not identities:
                continue
            identity = (
                identities[0]
                if len(identities) == 1
                else "shared:" + ",".join(identities)
            )
            for name in names:
                patches.enter_context(
                    patch.object(
                        thermal,
                        name,
                        timings.wrap(
                            getattr(thermal, name),
                            "controller." + name,
                            identity,
                            model,
                        ),
                    )
                )
        pump_ids = [
            n
            for n, c in controls.controllers.items()
            if c.model == "solar_pump_hysteresis"
        ]
        if pump_ids:
            for name in ("solar_pump_command", "solar_temperature_command"):
                patches.enter_context(
                    patch.object(
                        weather_runtime,
                        name,
                        timings.wrap(
                            getattr(weather_runtime, name),
                            "controller." + name,
                            pump_ids[0],
                            "solar_pump_hysteresis",
                        ),
                    )
                )


def write_diagnostics(directory, timings, solver, summary, profiler):
    directory = Path(directory) / "diagnostics"
    directory.mkdir(parents=True, exist_ok=True)
    rows = timings.rows(summary["total_wall_s"] * 1e9)
    summary["timings"] = rows
    # Phase exclusive time includes loops, imports and wrapper overhead
    # that cannot be attributed to a finer instrumented operation.
    summary["unattributed_within_phases_s"] = sum(
        r["exclusive_s"] for r in rows if r["operation"].startswith("phase.")
    )
    summary["unattributed_outside_phases_s"] = max(
        0, summary["total_wall_s"] - sum(row["exclusive_s"] for row in rows)
    )
    statistics = solver.as_dict()
    statistics["lifecycle_call_counts"] = {
        operation: sum(
            row["count"] for row in rows if row["operation"] == operation
        )
        for operation in (
            "component.buffer",
            "component.revert",
            "component.snapshot",
            "component.sample",
            "solver._revert",
        )
    }
    statistics["lifecycle_count_note"] = (
        "Call counts: sample includes initial no-op sampling; "
        "snapshot is an optional inspection hook, not a required solver copy."
    )
    statistics["component_evaluation_counts"] = [
        {
            key: row[key]
            for key in ("operation", "instance_id", "model_type", "count")
        }
        for row in rows
        if row["operation"].startswith(("component.", "physical."))
    ]
    for filename, value in (
        ("performance_summary.json", summary),
        ("solver_statistics.json", statistics),
    ):
        (directory / filename).write_text(json.dumps(value, indent=2) + "\n")
    with (directory / "component_timings.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    if profiler is not None:
        from pyinstrument.renderers import JSONRenderer

        (directory / "profile.html").write_text(profiler.output_html())
        (directory / "profile.json").write_text(
            profiler.output(JSONRenderer())
        )
        (directory / "profile.txt").write_text(
            profiler.output_text(unicode=True, color=False, show_all=True)
        )
    print(
        f"Performance: {summary['total_wall_s']:.3f}s wall, "
        f"{summary['simulation_wall_s']:.3f}s simulation; "
        f"estimated target {summary['estimated_target_wall_s']:.1f}s"
    )
    for row in [r for r in rows if r["instance_id"]][:5]:
        print(
            f"  {row['instance_id']} / {row['operation']}: "
            f"{row['exclusive_s']:.3f}s exclusive, {row['count']} calls"
        )
