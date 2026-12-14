"""Small reusable numerical studies on validated modular configurations.

No plant identities or calendar windows are assumed. Numerical references are
comparators, not physical truth. Missing data is reported rather than inferred.
"""

import hashlib
import json
import platform
from contextlib import suppress
from importlib.metadata import PackageNotFoundError, version
from statistics import median
from time import perf_counter

import numpy as np

from enersyslab.modular_runtime import build_modular


def override_settings(config, overrides):
    """Apply explicit tuple paths to a fresh document and revalidate it.

    Paths address existing dictionary keys or list indices. This deliberately
    cannot create an unknown setting, modify live state or bypass validation.
    """
    data = config.model_dump()
    for path, value in overrides.items():
        if not path:
            raise ValueError("An override needs a nonempty path")
        target = data
        for key in path[:-1]:
            target = target[key]
        key = path[-1]
        if isinstance(target, dict) and key not in target:
            raise KeyError(key)
        target[key] = value
    return type(config).model_validate(data)


def numeric_channels(value, prefix=""):
    """Flatten numeric SI channels with arbitrary identities."""
    if isinstance(value, dict):
        return {
            key: scalar
            for name, item in value.items()
            for key, scalar in numeric_channels(
                item, f"{prefix}.{name}" if prefix else str(name)
            ).items()
        }
    if isinstance(value, (list, tuple)):
        return {
            key: scalar
            for i, item in enumerate(value)
            for key, scalar in numeric_channels(item, f"{prefix}[{i}]").items()
        }
    if isinstance(value, (int, float, bool)) and np.isfinite(value):
        return {prefix: float(value)}
    return {}


def compare_channels(reference, candidate, *, relative_floor=1e-9):
    """Signed/absolute deviations; relative error is null at zero."""
    a, b = numeric_channels(reference), numeric_channels(candidate)
    return dict(
        channels={
            key: dict(
                difference=b[key] - a[key],
                absolute=abs(b[key] - a[key]),
                relative=(
                    (b[key] - a[key]) / abs(a[key])
                    if abs(a[key]) > relative_floor
                    else None
                ),
            )
            for key in sorted(a.keys() & b.keys())
        },
        missing_in_candidate=sorted(a.keys() - b.keys()),
        missing_in_reference=sorted(b.keys() - a.keys()),
    )


def compare_histories(reference, candidate, *, semantics=None):
    """Compare only matching accepted endpoints and equal interval lengths.

    Interval means cannot be interpolated as endpoint states. Changed grids
    are explicitly incomplete, for a later sampling-policy extension.
    """
    if semantics is not None:
        return compare_time_grids(reference, candidate, semantics)
    left = {r["time_s"]: r for r in reference}
    right = {r["time_s"]: r for r in candidate}
    times = sorted(left.keys() & right.keys())
    comparable = [t for t in times if left[t]["dt_s"] == right[t]["dt_s"]]
    maxima, missing = {}, set()
    for time in comparable:
        comparison = compare_channels(left[time], right[time])
        missing.update(comparison["missing_in_candidate"])
        missing.update(comparison["missing_in_reference"])
        for key, difference in comparison["channels"].items():
            maxima[key] = max(maxima.get(key, 0), difference["absolute"])
    return dict(
        max_absolute=maxima,
        comparable_intervals=len(comparable),
        reference_intervals=len(reference),
        candidate_intervals=len(candidate),
        complete=(len(comparable) == len(reference) == len(candidate)),
        missing_channels=sorted(missing),
        policy="Exact common endpoints, equal dt; no reconstruction",
    )


def result_parts(result):
    """Separate summaries from existing timestamped result channels."""
    if "intervals" in result:
        return {k: v for k, v in result.items() if k != "intervals"}, result[
            "intervals"
        ]
    if not isinstance(result.get("time_s"), list):
        return result, None
    times, steps = result["time_s"], result.get("dt_s")
    if steps is None or len(times) != len(steps):
        return result, None
    channels = {}

    def extract(document, prefix=""):
        clean = {}
        for key, value in document.items():
            name = f"{prefix}.{key}" if prefix else key
            if key in (
                "upper_temperature_k",
                "lower_temperature_k",
            ) and isinstance(value, list):
                if len(value) != len(times):
                    raise ValueError("Invalid timestamped result cardinality")
                channels[name] = value
            elif key in ("time_s", "dt_s") and isinstance(value, list):
                continue
            else:
                clean[key] = (
                    extract(value, name) if isinstance(value, dict) else value
                )
        return clean

    summary = extract(result)
    rows = [
        dict(time_s=t, dt_s=dt, **{k: v[i] for k, v in channels.items()})
        for i, (t, dt) in enumerate(zip(times, steps, strict=True))
    ]
    return summary, rows


def work_counters(runtime):
    """Expose available work; unavailable algorithms are explicitly null."""
    counts = {}
    for name, part in runtime.assemblies.items():
        block = getattr(part.view, "coordinator", None)
        if block is None:
            counts[name] = None
            continue
        external = getattr(block, "external", None)
        supervisor = getattr(
            getattr(block, "assembly", None), "supervisor", None
        )
        calls = getattr(block, "solver_calls", 0)
        counts[name] = dict(
            residual_evaluations_per_call=(
                block.evaluations / calls if calls else None
            ),
            failed_attempts=getattr(block, "failed_attempts", None),
            solver_calls=getattr(block, "solver_calls", None),
            convergence_checks=(
                block.iterations
                if getattr(block, "nonlinear_solver", None) == "production"
                else None
            ),
            hybr_function_evaluations=(
                block.iterations
                if getattr(block, "nonlinear_solver", None) == "hybr"
                else None
            ),
            newton_updates=(
                block.newton_updates
                if getattr(block, "nonlinear_solver", None) == "production"
                else None
            ),
            jacobian_evaluations=(
                block.jacobian_evaluations
                if getattr(block, "nonlinear_solver", None) == "production"
                else None
            ),
            residual_evaluations=getattr(block, "evaluations", None),
            internal_substeps=getattr(external, "internal_substeps", None),
            maximum_temperature_residual_k=getattr(
                block, "maximum_temperature_residual_k", None
            ),
            convergence_failures=getattr(block, "convergence_failures", None),
            active_set_retries=getattr(block, "active_set_retries", None),
            storage_copies=getattr(external, "copies", None),
            storage_advances=getattr(external, "advances", None),
            members=[
                dict(
                    model=type(member).__name__,
                    advances=getattr(member, "advances", None),
                    copies=getattr(member, "copies", None),
                    internal_substeps=getattr(
                        member, "internal_substeps", None
                    ),
                )
                for member in getattr(external, "members", ())
            ],
            routing_evaluations=getattr(
                getattr(block, "assembly", None), "routing_evaluations", None
            ),
            nested_solvers=dict(supervisor.work) if supervisor else None,
        )
    return counts


def routed_observations(part, result):
    """Available control and interface observations using layout-owned IDs."""
    rows = result.get("intervals")
    if rows is None or not hasattr(part.view.coordinator, "assembly"):
        return dict(available=False, reason="No routed interval channels")
    if rows and "routing_state" not in rows[0]:
        return dict(available=False, reason="No routed state channels")
    block = part.view.coordinator
    throughput = sum(
        abs(value)
        for key, value in result.get("energies_j", {}).items()
        if key.endswith(("_charge", "_discharge"))
    )
    transitions = {}
    previous = {
        f"boilers.{name}": part.view.config.scenario.initial_state[name].mode
        for name in block.assembly.layout.boilers
    }
    for row in rows:
        modes = {
            f"routing.{name}": mode
            for name, mode in row["routing_state"].items()
        } | {
            f"boilers.{name}": state["mode"]
            for name, state in row["boilers"].items()
        }
        for key, mode in modes.items():
            transitions[key] = transitions.get(key, 0) + (
                mode != previous.get(key, False)
            )
        previous = modes
    cap = block.assembly.controls.routing.maximum_temperature_k
    return dict(
        available=True,
        switching_counts=transitions,
        supply_below_setpoint_s=sum(
            row["dt_s"]
            for row in rows
            if row["network"]["mass_flow_kg_per_s"] > 0
            and row["network"]["supply_deficit_temperature_k"] > 1e-6
        ),
        maximum_supply_deficit_k=max(
            (row["network"]["supply_deficit_temperature_k"] for row in rows),
            default=0,
        ),
        storage_above_routing_cap_s={
            name: sum(
                row["dt_s"]
                for row in rows
                if max(row["storages"][name]["temperatures_k"]) > cap + 1e-6
            )
            for name in block.assembly.layout.stores
        },
        heat_throughput_j=throughput,
        interface_signed_fraction=(
            block.interface_signed_j / throughput if throughput else None
        ),
        interface_absolute_fraction=(
            sum(block.circuit_interface_absolute_j) / throughput
            if throughput
            else None
        ),
        interface_cumulative_absolute_j=sum(
            block.circuit_interface_absolute_j
        ),
        limit_scope="Configured storage routing cap only",
    )


def configuration_identity(config):
    """Hash the normalized configuration and each explicit prepared input."""
    document = config.model_dump(mode="json")
    serialized = json.dumps(document, sort_keys=True).encode()
    sources = {}
    for name, source in config.scenario.sources.items():
        sources[name] = {}
        for field in ("weather_csv", "solar_csv", "demand_csv"):
            path = getattr(source, field, None)
            if path:
                with open(path, "rb") as stream:
                    sources[name][field] = hashlib.file_digest(
                        stream, "sha256"
                    ).hexdigest()
    dependencies = {}
    for package in (
        "enersyslab",
        "numpy",
        "scipy",
        "pathsim",
        "pydantic",
        "thermal-energy-storage-1d",
    ):
        try:
            dependencies[package] = version(package)
        except PackageNotFoundError:
            dependencies[package] = None
    return dict(
        python=platform.python_version(),
        configuration_sha256=hashlib.sha256(serialized).hexdigest(),
        input_sha256=sources,
        duration_s=config.scenario.duration_s,
        source_offsets_s={
            n: s.time_offset_s for n, s in config.scenario.sources.items()
        },
        initialization="Scenario initial_state; fresh runtime each run",
        dependencies=dependencies,
    )


def event_inventory(simulation):
    """Count event objects and stored timestamps, including block events."""
    events = [*simulation.events]
    for block in simulation.blocks:
        events.extend(block.events)
    return dict(
        registered_objects=len(events),
        explicit_timestamps=sum(
            len(e.times_evt)
            if hasattr(e, "times_evt")
            else int(getattr(e, "t_end", None) == getattr(e, "t_start", -1))
            for e in events
        ),
    )


def history_digest(result):
    """Hash exact accepted histories, including times and energy integrals."""
    rows = {n: result_parts(a)[1] for n, a in result["assemblies"].items()}
    return hashlib.sha256(
        json.dumps(rows, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def run_comparison(
    config,
    candidates,
    *,
    repetitions=1,
    output=None,
    export_directory=None,
    export_reference_name="reference",
    warmup=True,
    generalized_histories=False,
    probe_duration_s=None,
):
    """Run a reference and named path overrides, serially, without profiling.

    Construction, input loading and optional per-repetition exports are outside
    simulation timing and have separate phase clocks. Total includes those
    phases and small work-counter collection costs, excluding comparison and
    report persistence. Warm one unmeasured reference to populate caches.
    Failures retain their message and work, never fabricated final results.
    Supported plant assemblies without interval rows explicitly report missing
    history. The caller supplies the scenario, window and candidate scope.
    A probe builds the full configured graph before shortening only execution;
    it retains future events and never mutates the caller's configuration.
    """
    if probe_duration_s is not None and not (
        0 < probe_duration_s <= config.scenario.duration_s
    ):
        raise ValueError(
            "Probe duration must fit within the constructed horizon"
        )
    if repetitions < 1:
        raise ValueError("repetitions must be positive")
    if "reference" in candidates:
        raise ValueError("reference is a reserved case name")
    variants = {"reference": config} | {
        name: override_settings(config, settings)
        for name, settings in candidates.items()
    }
    if warmup:
        warm = build_modular(config.model_copy(deep=True))
        if probe_duration_s is not None:
            warm.config.scenario.duration_s = probe_duration_s
        warm.simulation.capture_audits = False
        with suppress(ValueError):
            warm.run()
    runs, histories = {}, {}
    for name, variant in variants.items():
        timings, initialization, exports, totals = [], [], [], []
        repetition_diagnostics = []
        for _ in range(repetitions):
            total_start = perf_counter()
            runtime = build_modular(variant.model_copy(deep=True))
            inventory = event_inventory(runtime.simulation)
            if probe_duration_s is not None:
                runtime.config.scenario.duration_s = probe_duration_s
            runtime.simulation.capture_audits = False
            initialization.append(perf_counter() - total_start)
            start = perf_counter()
            try:
                result = runtime.run()
            except (ValueError, RuntimeError) as exc:
                runs[name] = dict(
                    identity=configuration_identity(variant),
                    passed=False,
                    checks={"runtime": False},
                    accepted_intervals=min(
                        (
                            len(getattr(p.view.coordinator, "rows", ()))
                            for p in runtime.assemblies.values()
                        ),
                        default=0,
                    ),
                    rejected_attempts=sum(
                        not attempt[0]
                        for attempt in runtime.simulation.attempts
                    ),
                    failure=str(exc),
                    numerical_settings=runtime.numerical_settings(),
                    work=work_counters(runtime),
                    time_to_failure_s=perf_counter() - start,
                )
                break
            timings.append(perf_counter() - start)
            repetition_diagnostics.append(
                dict(
                    passed=result["passed"],
                    history_sha256=history_digest(result),
                    events=inventory,
                    accepted_intervals=result["accepted_intervals"],
                    rejected_attempts=result["rejected_attempts"],
                    work=work_counters(runtime),
                )
            )
            export_start = perf_counter()
            if export_directory is not None:
                from enersyslab.modular_results import export_routed

                folder = export_directory / (
                    export_reference_name if name == "reference" else name
                )
                folder.mkdir(parents=True, exist_ok=True)
                export_routed(runtime, result, folder)
                (folder / "modular_configuration.json").write_text(
                    json.dumps(runtime.config.model_dump(), indent=2) + "\n"
                )
            exports.append(perf_counter() - export_start)
            totals.append(perf_counter() - total_start)
        else:
            parts = {
                n: result_parts(a) for n, a in result["assemblies"].items()
            }
            summary = {n: a[0] for n, a in parts.items()}
            histories[name] = {n: a[1] for n, a in parts.items()}
            if generalized_histories:
                for assembly, rows in histories[name].items():
                    block = runtime.assemblies[assembly].view.coordinator
                    if rows and hasattr(block, "initial_observations"):
                        from dataclasses import asdict

                        from enersyslab.pellet import BoilerState

                        states = variant.scenario.initial_state
                        initial = dict(
                            time_s=0,
                            dt_s=0,
                            storages={
                                owner: dict(
                                    observations=observations,
                                    temperatures_k=(
                                        states[owner].temperatures_k
                                        if hasattr(
                                            states[owner], "temperatures_k"
                                        )
                                        else [states[owner].temperature_k]
                                    ),
                                )
                                for owner, observations in (
                                    block.initial_observations.items()
                                )
                            },
                            boilers={
                                owner: asdict(
                                    BoilerState(**states[owner].model_dump())
                                )
                                for owner in block.assembly.layout.boilers
                            },
                        )
                        histories[name][assembly] = [initial, *rows]
            runs[name] = dict(
                identity=configuration_identity(variant),
                constructed_horizon_s=variant.scenario.duration_s,
                executed_duration_s=probe_duration_s
                or variant.scenario.duration_s,
                events=inventory,
                history_sha256=history_digest(result),
                passed=all(r["passed"] for r in repetition_diagnostics),
                repetition_diagnostics=repetition_diagnostics,
                checks={
                    n: {
                        key: bool(
                            abs(gate["residual_j"]) <= gate["tolerance_j"]
                        )
                        for key, gate in a.get("balances", {}).items()
                    }
                    for n, a in result["assemblies"].items()
                },
                median_initialization_s=median(initialization),
                median_export_s=median(exports),
                median_total_s=median(totals),
                initialization_s=initialization,
                export_s=exports,
                total_s=totals,
                simulation_s=timings,
                median_simulation_s=median(timings),
                numerical_settings=runtime.numerical_settings(),
                work=work_counters(runtime),
                assemblies=summary,
                observations={
                    n: routed_observations(runtime.assemblies[n], a)
                    for n, a in result["assemblies"].items()
                },
                accepted_intervals=result["accepted_intervals"],
                rejected_attempts=result["rejected_attempts"],
                native_loop_iterations=runtime.simulation.loop_iterations,
                actual_steps_s={
                    n: dict(
                        min=min(steps),
                        max=max(steps),
                        mean=float(np.mean(steps)),
                    )
                    for n, (_, rows) in parts.items()
                    if rows
                    and (steps := [r["dt_s"] for r in rows if r["dt_s"] > 0])
                },
            )
    differences = {}
    for name in candidates:
        if not runs["reference"]["passed"] or not runs[name]["passed"]:
            differences[name] = dict(comparable=False)
            continue
        differences[name] = dict(
            comparable=True,
            speedup=runs["reference"]["median_simulation_s"]
            / runs[name]["median_simulation_s"],
            observations=compare_channels(
                runs["reference"]["observations"], runs[name]["observations"]
            ),
            summary=compare_channels(
                runs["reference"]["assemblies"], runs[name]["assemblies"]
            ),
            histories={
                assembly: compare_histories(
                    histories["reference"][assembly],
                    rows,
                    semantics=(
                        history_semantics(
                            histories["reference"][assembly], rows
                        )
                        if generalized_histories
                        else None
                    ),
                )
                if rows is not None
                and histories["reference"].get(assembly) is not None
                else dict(complete=False, unavailable="No interval rows")
                for assembly, rows in histories[name].items()
            },
        )
    report = dict(
        identity=configuration_identity(config),
        timing_policy=(
            f"Serial unprofiled runs; warmup={warmup}; build, inputs "
            "and exports excluded; immutable process caches retained"
        ),
        runs=runs,
        differences=differences,
    )
    if output is not None:
        output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


def history_semantics(reference, candidate):
    """Classify published channels; unknown semantics stay explicit."""
    keys = set().union(*(numeric_channels(r) for r in reference + candidate))
    result = {}
    for key in keys - {"time_s", "dt_s"}:
        if "routing_state." in key:
            kind = "discrete"
        elif key.endswith(".mode"):
            kind = "discrete_endpoint"
        elif key.endswith("_energy_j") and (
            key.startswith("boilers.")
            or (
                ".observations." in key and not key.endswith("stored_energy_j")
            )
        ):
            kind = "cumulative"
        elif (
            ".observations." in key
            or "temperatures_k[" in key
            or key.endswith(("upper_temperature_k", "lower_temperature_k"))
        ):
            kind = "continuous"
        elif key.startswith(("network.", "routing.")) or "withdrawal" in key:
            kind = "interval_mean"
        else:
            kind = "unavailable"
        result[key] = kind
    return result


def compare_time_grids(reference, candidate, semantics):
    """Compare native endpoints and held intervals.

    Linear state interpolation is bounded by the common sampled time range.
    Interval means and discrete commands are held on (time-dt, time].
    Differences use exact overlaps.
    Cumulative channels use native final-minus-initial values only.
    """
    left = [(r["time_s"], r["dt_s"], numeric_channels(r)) for r in reference]
    right = [(r["time_s"], r["dt_s"], numeric_channels(r)) for r in candidate]
    for rows in (left, right):
        if any(b[0] <= a[0] for a, b in zip(rows, rows[1:], strict=False)):
            raise ValueError("History times must be strictly increasing")
        if any(dt < 0 for _, dt, _ in rows):
            raise ValueError("Negative history interval")
        if any(
            b[0] - b[1] < a[0] - 1e-9
            for a, b in zip(rows, rows[1:], strict=False)
        ):
            raise ValueError("Overlapping history intervals")
    channels, unavailable = {}, {}
    full_left, full_right = left, right
    for key, kind in sorted(semantics.items()):
        # Initial snapshots have no held interval observations.
        left = [r for r in full_left if r[1] > 0 or key in r[2]]
        right = [r for r in full_right if r[1] > 0 or key in r[2]]
        if not left or not right or any(key not in r[2] for r in left + right):
            unavailable[key] = "Missing native channel"
            continue
        at, bt = [r[0] for r in left], [r[0] for r in right]
        av, bv = [r[2][key] for r in left], [r[2][key] for r in right]
        if kind == "continuous":
            lo, hi = max(at[0], bt[0]), min(at[-1], bt[-1])
            grid = sorted(t for t in set(at + bt) if lo <= t <= hi)
            if not grid:
                unavailable[key] = "No common sampled time range"
                continue
            error = np.abs(np.interp(grid, bt, bv) - np.interp(grid, at, av))
            channels[key] = dict(
                max_absolute=float(max(error)),
                compared_range_s=[lo, hi],
                interpolated=at != bt,
            )
        elif kind in ("interval_mean", "discrete", "discrete_endpoint"):
            # Endpoint modes are held forward, never applied backwards.
            la, rb = left, right
            va, vb = av, bv
            if kind == "discrete_endpoint":
                la = [
                    (b[0], b[0] - a[0], a[2])
                    for a, b in zip(left, left[1:], strict=False)
                ]
                rb = [
                    (b[0], b[0] - a[0], a[2])
                    for a, b in zip(right, right[1:], strict=False)
                ]
                va, vb = av[:-1], bv[:-1]
            i = j = 0
            maximum = integral = duration = 0.0
            while i < len(la) and j < len(rb):
                ta, da, _ = la[i]
                tb, db, _ = rb[j]
                overlap = min(ta, tb) - max(ta - da, tb - db)
                if overlap > 0:
                    error = abs(va[i] - vb[j])
                    maximum = max(maximum, error)
                    integral += overlap * error
                    duration += overlap
                if ta <= tb:
                    i += 1
                if tb <= ta:
                    j += 1
            channels[key] = dict(
                max_absolute=maximum if duration else None,
                time_weighted_absolute=integral / duration
                if duration
                else None,
                compared_duration_s=duration,
            )
        elif kind == "cumulative":
            if at[0] != 0 or bt[0] != 0 or at[-1] != bt[-1]:
                unavailable[key] = (
                    "Native initial value or equal final time missing"
                )
            else:
                channels[key] = dict(
                    change_difference=(bv[-1] - bv[0]) - (av[-1] - av[0])
                )
        else:
            unavailable[key] = "No declared meaningful comparison semantics"
    return dict(
        channels=channels,
        unavailable=unavailable,
        complete=not unavailable,
        policy=(
            "Linear states on union in common range; exact held overlaps; "
            "native cumulative changes; no extrapolation. Interpolation "
            "cannot resolve hidden extrema or event times."
        ),
    )
