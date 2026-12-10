"""Serial quick-win/tolerance study against an unchanged source snapshot.

Use --baseline-source /path/to/snapshot/src (copy src before editing).
Prepared windows come from benchmark_routing_costs.py. Each worker uses a
fresh process; plain timings and cProfile counts are recorded separately.
No prepared/private inputs or native traces belong in the repository.
"""

import argparse
import cProfile
import hashlib
import importlib.util
import json
import os
import pstats
import subprocess
import sys
from pathlib import Path
from time import perf_counter
from types import MethodType

import numpy as np

VARIANTS = (
    "baseline",
    "cache",
    "bulk",
    "reuse",
    "solar",
    "combined",
    "tol-1e-10",
    "tol-1e-6",
    "tol-1e-4",
    "tol-1e-3",
    "tol-1e-2",
    "enthalpy-1e-5",
    "brent",
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reference_module(source, relative, name):
    spec = importlib.util.spec_from_file_location(name, source / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def configure_variant(runtime, args):
    """Disable independent changes only inside benchmark worker processes."""
    from benchmark_transfers import scalar_update

    from enersyslab.adapters import solar_routing as adapter
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage
    from enersyslab.substation import AggregateSubstation

    variant = args.variant
    if variant == "baseline":
        return
    if variant not in ("cache", "combined", "brent") and not (
        variant.startswith(("tol-", "enthalpy-"))
    ):
        AggregateSubstation.operating_flow = (
            AggregateSubstation.operating_flow.__wrapped__
        )
    if variant in ("cache", "bulk", "solar"):
        reference = reference_module(
            args.baseline_source,
            "enersyslab/adapters/tes_1d_coupled.py",
            "reference_coupling",
        )
        TwoCircuitStorage.step = reference.TwoCircuitStorage.step
    if variant in ("cache", "bulk", "reuse"):
        reference = reference_module(
            args.baseline_source,
            "enersyslab/solar_routing.py",
            "reference_solar",
        )
        adapter.route_heat = reference.route_heat
        adapter.route_substation_network = reference.route_substation_network
    if variant in ("cache", "reuse", "solar"):
        update = scalar_update(
            adapter.RoutedStorage,
            [
                ("super().update(t)", "_base(self, t)"),
                (
                    "        self.outputs[start : start + "
                    "len(self.buffer_channels)] = (\n"
                    "            self.buffer_storage.outputs.to_array()\n"
                    "        )",
                    "        for i in range(len(self.buffer_channels)):\n"
                    "            self.outputs[start + i] = "
                    "self.buffer_storage.outputs[i]",
                ),
            ],
            _base=TwoCircuitStorage.update,
        )
        runtime.storage.update = MethodType(update, runtime.storage)
    if variant.startswith("tol-"):
        runtime.storage.coupling_temperature_tolerance_k = float(variant[4:])
        runtime.scenario.solver.coupling_temperature_tolerance_k = float(
            variant[4:]
        )
    if variant.startswith("enthalpy-"):
        runtime.storage.coupling_temperature_tolerance_k = 1e-2
        runtime.storage.coupling_enthalpy_tolerance_w = float(variant[9:])
        runtime.scenario.solver.coupling_temperature_tolerance_k = 1e-2
        runtime.scenario.solver.coupling_enthalpy_tolerance_w = float(
            variant[9:]
        )
    if variant == "brent":
        install_brent()


def install_brent():
    """Experimental continuous temperature solve; never root-find admission.

    This is deliberately kept out of production until seasonal branch and
    trajectory comparisons establish that the alternative is appropriate.
    """
    from scipy.optimize import brentq

    from enersyslab import solar_routing as routing
    from enersyslab.models import collector_outlet
    from enersyslab.pipes import thermal_pipe

    def point(
        plant,
        control,
        poa,
        ambient,
        returned,
        required,
        cp,
        flow,
        limits,
        forced_flow=None,
    ):
        supply, back = (
            thermal_pipe(**plant.components[n].parameters)
            for n in routing.PIPE_NAMES
        )
        name = (
            "collectors"
            if "collectors" in plant.components
            else ("new_collectors")
        )

        def evaluate(mass):
            inlet, back_loss = back.evaluate(returned, mass, cp)
            outlet, _ = collector_outlet(
                plant.components[name].parameters,
                poa,
                inlet,
                ambient,
                mass,
                cp,
            )
            outlet = min(control.maximum_temperature_k, outlet)
            delivered, loss = supply.evaluate(outlet, mass, cp)
            return (
                mass,
                delivered,
                mass * cp * (delivered - returned),
                (outlet, delivered, returned, inlet, loss, back_loss),
            )

        upper = forced_flow or (
            limits.maximum_mass_flow_kg_per_s if limits else flow
        )
        lower = (
            upper
            if forced_flow or not limits
            else (limits.minimum_mass_flow_kg_per_s)
        )
        result = evaluate(upper)
        if result[1] < required and lower < upper:
            feasible = evaluate(lower)
            if feasible[1] >= required:
                # Shift the target by 1e-10 K to retain feasible-side rounding.
                target = required + 1e-10
                if feasible[1] <= target:
                    result = feasible
                else:
                    mass = brentq(
                        lambda m: evaluate(m)[1] - target,
                        lower,
                        upper,
                        xtol=1e-13,
                    )
                    result = evaluate(mass)
        if result[1] < required or result[2] <= 0:
            return 0.0, returned, 0.0, (returned,) * 4 + (0.0, 0.0)
        return result

    routing.piped_operating_point = point


def worker(args):
    from enersyslab.config import load_configuration
    from enersyslab.diagnostics.instrumentation import reproducibility
    from enersyslab.simulation import build_simulation

    plant, scenario = load_configuration(args.scenario)
    runtime = build_simulation(plant, scenario)
    configure_variant(runtime, args)
    solver_statistics = {}
    original_run = runtime.simulation.run

    def run(*a, **kw):
        statistics = original_run(*a, **kw)
        solver_statistics.update(statistics)
        return statistics

    runtime.simulation.run = run
    profiler = cProfile.Profile() if args.profile else None
    if profiler:
        profiler.enable()
    started = perf_counter()
    failure = None
    try:
        runtime.run()
    except (ValueError, RuntimeError) as error:
        failure = f"{type(error).__name__}: {error}"
    simulation_s = perf_counter() - started
    if profiler:
        profiler.disable()
    args.output.mkdir(parents=True, exist_ok=False)
    result = dict(
        variant=args.variant,
        profiled=args.profile,
        simulation_s=simulation_s,
        failure=failure,
        simulated_until_s=runtime.simulation.time,
        solver_statistics=solver_statistics,
        provenance=reproducibility(
            args.scenario,
            plant,
            scenario,
            "cprofile-simulation-only" if profiler else "plain",
            None,
        ),
        benchmark_sha256=digest(Path(__file__)),
        baseline_source_sha256={
            str(p.relative_to(args.baseline_source)): digest(p)
            for p in sorted(args.baseline_source.rglob("*.py"))
        },
    )
    if not failure:
        started = perf_counter()
        balances = runtime.export(args.output)
        result["export_s"] = perf_counter() - started
        result["balances"] = balances
        result["passed"] = all(
            check["within_tolerance"] for check in balances.values()
        )
        result["trace_sha256"] = {
            p.name: digest(p) for p in sorted(args.output.glob("*.csv"))
        }
        times, data = runtime.scope.read()
        result["accepted_steps"] = len(times) - 1
        channels = runtime.storage.channels
        result["totals_si"] = {
            name: float(data[i, -1])
            for i, name in enumerate(channels)
            if "energy_j" in name
            or name.endswith(("starts", "running_time_s"))
        }
        result["switches"] = {
            name: int(
                np.count_nonzero(
                    np.diff(np.diff(data[i]) / np.diff(times) > 1e-5)
                )
            )
            for i, name in enumerate(channels)
            if name.startswith("routing_") and name.endswith("energy_j")
        }
        # Dense native arrays avoid reparsing wide CSVs for trajectory checks.
        temperatures = [
            i
            for i, n in enumerate(channels)
            if "layer_" in n and "ground" not in n
        ]
        np.savez_compressed(
            args.output / "trajectory.npz",
            time_s=times,
            temperatures_k=data[temperatures],
            channels=np.array([channels[i] for i in temperatures]),
        )
    else:
        result["passed"] = False
    storage = runtime.storage
    from enersyslab.substation import AggregateSubstation

    cached = AggregateSubstation.operating_flow
    if hasattr(cached, "cache_info"):
        result["flow_cache"] = cached.cache_info()._asdict()
    result["coupling"] = getattr(storage, "coupling_statistics", None)
    result["buffer_work"] = getattr(
        getattr(storage, "buffer_storage", None), "coupling_statistics", None
    )
    if profiler:
        stats = pstats.Stats(profiler)
        result["profile_counts"] = {
            f"{filename}:{line}:{name}": counts[1]
            for (filename, line, name), counts in stats.stats.items()
            if name
            in (
                "evaluate_interval",
                "copy_trial_model",
                "advance_trial_model",
                "step",
                "solve",
                "piped_operating_point",
                "evaluate",
                "collector_outlet",
                "operating_flow",
                "route_heat",
                "route_substation_network",
                "brentq",
            )
        }
        profiler.dump_stats(str(args.output / "simulation.pstats"))
    (args.output / "measurement.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(
        f"{args.variant}: sim={simulation_s:.3f}s "
        f"passed={result['passed']} failure={failure}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--baseline-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--variants", choices=VARIANTS, nargs="+", default=list(VARIANTS)
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--variant", choices=VARIANTS)
    parser.add_argument("--profile", action="store_true")
    args = parser.parse_args()
    args.baseline_source = args.baseline_source.resolve()
    if args.worker:
        worker(args)
        return
    if args.repeats < 3:
        parser.error("Short comparisons require at least three repetitions")
    args.output.mkdir(parents=True, exist_ok=False)
    records = []
    for repetition in range(args.repeats + 1):
        for variant in args.variants:
            output = args.output / variant / str(repetition)
            command = [
                sys.executable,
                __file__,
                str(args.scenario.resolve()),
                "--baseline-source",
                str(args.baseline_source),
                "--output",
                str(output),
                "--worker",
                "--variant",
                variant,
            ]
            if repetition == args.repeats:
                command.append("--profile")
            env = dict(os.environ)
            if variant == "baseline":
                env["PYTHONPATH"] = str(args.baseline_source)
            subprocess.run(command, env=env, check=True)
            record = json.loads((output / "measurement.json").read_text())
            record["repeat"] = repetition
            previous = next(
                (r for r in records if r["variant"] == variant), None
            )
            if previous and previous.get("trace_sha256") != record.get(
                "trace_sha256"
            ):
                raise RuntimeError("Repetition/profiling changed native CSVs")
            reference = next(
                (r for r in records if r["variant"] == "baseline"), None
            )
            if reference and "trace_sha256" in record:
                record["byte_identical_to_baseline"] = (
                    record["trace_sha256"] == reference["trace_sha256"]
                )
                if (
                    variant in ("cache", "bulk")
                    and not record["byte_identical_to_baseline"]
                ):
                    raise RuntimeError(f"{variant} changed native CSV output")
                reference_path = args.output / "baseline/0/trajectory.npz"
                with (
                    np.load(reference_path) as a,
                    np.load(output / "trajectory.npz") as b,
                ):
                    if not np.array_equal(a["time_s"], b["time_s"]):
                        raise RuntimeError("Native accepted grids differ")
                    deviation = np.max(
                        np.abs(a["temperatures_k"] - b["temperatures_k"]),
                        axis=1,
                    )
                    record["trajectory_max_deviation_k"] = dict(
                        zip(
                            a["channels"].tolist(),
                            deviation.tolist(),
                            strict=True,
                        )
                    )
            records.append(record)
            (args.output / "measurements.json").write_text(
                json.dumps(records, indent=2) + "\n"
            )


if __name__ == "__main__":
    main()
