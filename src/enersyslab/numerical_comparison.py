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


def compare_histories(reference, candidate):
    """Compare only matching accepted endpoints and equal interval lengths.

    Interval means cannot be interpolated as endpoint states. Changed grids
    are explicitly incomplete, for a later sampling-policy extension.
    """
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
            convergence_failures=getattr(block, "convergence_failures", None),
            active_set_retries=getattr(block, "active_set_retries", None),
            storage_copies=getattr(external, "copies", None),
            storage_advances=getattr(external, "advances", None),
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


def run_comparison(
    config,
    candidates,
    *,
    repetitions=1,
    output=None,
    export_directory=None,
    export_reference_name="reference",
):
    """Run a reference and named path overrides, serially, without profiling.

    Construction, input loading and optional exports are outside simulation
    timing. Warm one unmeasured reference first to populate immutable caches.
    Failures retain their message and work, never fabricated final results.
    Supported plant assemblies without interval rows explicitly report missing
    history. The caller supplies the scenario, window and candidate scope.
    """
    if repetitions < 1:
        raise ValueError("repetitions must be positive")
    if "reference" in candidates:
        raise ValueError("reference is a reserved case name")
    variants = {"reference": config} | {
        name: override_settings(config, settings)
        for name, settings in candidates.items()
    }
    warm = build_modular(config)
    warm.simulation.capture_audits = False
    # The measured reference below records any failure explicitly.
    with suppress(ValueError):
        warm.run()
    runs, histories = {}, {}
    for name, variant in variants.items():
        timings = []
        for _ in range(repetitions):
            runtime = build_modular(variant)
            runtime.simulation.capture_audits = False
            start = perf_counter()
            try:
                result = runtime.run()
            except ValueError as exc:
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
        else:
            if export_directory is not None:
                from enersyslab.modular_results import export_routed

                folder = export_directory / (
                    export_reference_name if name == "reference" else name
                )
                folder.mkdir(parents=True, exist_ok=True)
                export_routed(runtime, result, folder)
                (folder / "modular_configuration.json").write_text(
                    json.dumps(variant.model_dump(), indent=2) + "\n"
                )
            parts = {
                n: result_parts(a) for n, a in result["assemblies"].items()
            }
            summary = {n: a[0] for n, a in parts.items()}
            histories[name] = {n: a[1] for n, a in parts.items()}
            runs[name] = dict(
                identity=configuration_identity(variant),
                passed=result["passed"],
                checks={
                    n: {
                        key: bool(
                            abs(gate["residual_j"]) <= gate["tolerance_j"]
                        )
                        for key, gate in a.get("balances", {}).items()
                    }
                    for n, a in result["assemblies"].items()
                },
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
                    histories["reference"][assembly], rows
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
            "Serial unprofiled runs; warm reference excluded; build, inputs "
            "and exports excluded; immutable process caches retained"
        ),
        runs=runs,
        differences=differences,
    )
    if output is not None:
        output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report
