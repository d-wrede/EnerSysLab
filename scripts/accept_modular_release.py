"""Bounded, serial release worker for an existing modular scenario YAML.

POSIX worker: use an outer process-group timeout as well as phase alarms.
JSONL observations are flushed during all phases, including stalled work.
No partial archive is declared complete; progress is observational only.
"""

import argparse
import json
import signal
import threading
from pathlib import Path
from time import perf_counter

from enersyslab.modular_config import load_modular
from enersyslab.modular_results import export_routed
from enersyslab.modular_runtime import build_modular
from enersyslab.numerical_comparison import (
    configuration_identity,
    event_inventory,
    result_parts,
    routed_observations,
    work_counters,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--integration-limit-s", type=float, required=True)
    parser.add_argument("--progress-period-s", type=float, default=5)
    parser.add_argument("--export-limit-s", type=float, default=90)
    parser.add_argument(
        "--probe-duration-s",
        type=float,
        help="Integrate a short prefix of the unchanged full-horizon graph",
    )
    args = parser.parse_args()
    if (
        min(
            args.integration_limit_s,
            args.export_limit_s,
            args.progress_period_s,
        )
        <= 0
    ):
        parser.error("Budgets and progress period must be positive")
    args.output.mkdir(parents=True, exist_ok=True)
    if any(args.output.iterdir()):
        parser.error("Use an empty output directory to avoid stale results")
    start = perf_counter()
    phase = "initialization"
    phase_start = start
    runtime = None
    timings = {}
    stop = threading.Event()
    lock = threading.Lock()

    def emit():
        with lock:
            record = dict(
                phase=phase,
                complete=phase == "complete",
                elapsed_s=perf_counter() - start,
                phase_elapsed_s=perf_counter() - phase_start,
            )
            if runtime is not None:
                simulation = runtime.simulation
                record.update(
                    simulation_time_s=float(simulation.time),
                    attempted_intervals=len(simulation.attempts),
                    rejected_intervals=sum(
                        not a[0] for a in simulation.attempts
                    ),
                    work=work_counters(runtime),
                    assemblies={},
                )
                for name, part in runtime.assemblies.items():
                    rows = part.view.coordinator.rows
                    last = rows[-1] if rows else None
                    record["assemblies"][name] = dict(
                        accepted_intervals=len(rows),
                        last_accepted_time_s=last["time_s"] if last else 0,
                        last_dt_s=last["dt_s"] if last else None,
                        actual_minimum_dt_s=min(
                            (r["dt_s"] for r in rows), default=None
                        ),
                        actual_maximum_dt_s=max(
                            (r["dt_s"] for r in rows), default=None
                        ),
                        # Last committed state includes temperatures,
                        # modes, circuit exchanges and endpoint observations.
                        last_committed_interval=last,
                    )
            with (args.output / "progress.jsonl").open("a") as stream:
                stream.write(json.dumps(record) + "\n")
                stream.flush()

    def observe():
        while not stop.wait(args.progress_period_s):
            emit()

    def enter(next_phase):
        nonlocal phase, phase_start
        now = perf_counter()
        timings[phase + "_s"] = now - phase_start
        phase, phase_start = next_phase, now
        limits = dict(
            initialization=30,
            integration=args.integration_limit_s,
            assessment=30,
            export=args.export_limit_s,
            finalization=30,
        )
        signal.setitimer(signal.ITIMER_REAL, limits.get(phase, 0))
        emit()

    def interrupt(signum, frame):
        raise TimeoutError(f"Interrupted by signal {signum} in {phase}")

    signal.signal(signal.SIGALRM, interrupt)
    signal.signal(signal.SIGTERM, interrupt)
    emit()
    thread = threading.Thread(target=observe, daemon=True)
    thread.start()
    try:
        signal.setitimer(signal.ITIMER_REAL, 30)
        config = load_modular(args.scenario)
        if args.probe_duration_s is not None and not (
            0 < args.probe_duration_s <= config.scenario.duration_s
        ):
            raise ValueError("Probe duration must fit within the scenario")
        identity = configuration_identity(config)
        runtime = build_modular(config)
        runtime.simulation.capture_audits = False
        identity["events"] = event_inventory(runtime.simulation)
        identity["constructed_horizon_s"] = config.scenario.duration_s
        if args.probe_duration_s is not None:
            runtime.config.scenario.duration_s = args.probe_duration_s
            identity["duration_s"] = args.probe_duration_s
        identity["block_event_count"] = sum(
            len(block.events) for block in runtime.simulation.blocks
        )
        enter("integration")
        try:
            result = runtime.run()
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        enter("assessment")
        summaries = {
            name: result_parts(value)[0]
            for name, value in result["assemblies"].items()
        }
        observations = {
            name: routed_observations(runtime.assemblies[name], value)
            for name, value in result["assemblies"].items()
        }
        steps = {
            name: dict(
                minimum_s=min(r["dt_s"] for r in part.view.coordinator.rows),
                maximum_s=max(r["dt_s"] for r in part.view.coordinator.rows),
            )
            for name, part in runtime.assemblies.items()
        }
        if not result["passed"] or any(
            obs["interface_absolute_fraction"] >= 0.005
            for obs in observations.values()
            if obs.get("interface_absolute_fraction") is not None
        ):
            raise ValueError("Runtime or application interface gate failed")
        enter("export")
        (args.output / "modular_configuration.json").write_text(
            json.dumps(config.model_dump(), indent=2) + "\n"
        )
        export_routed(runtime, result, args.output)
        enter("finalization")
        summary = dict(
            complete=True,
            identity=identity,
            numerical_settings=runtime.numerical_settings(),
            timings=timings | dict(total_s=perf_counter() - start),
            accepted_intervals=result["accepted_intervals"],
            rejected_attempts=result["rejected_attempts"],
            actual_steps=steps,
            work=work_counters(runtime),
            assemblies=summaries,
            observations=observations,
        )
        (args.output / "acceptance.json").write_text(
            json.dumps(summary, indent=2) + "\n"
        )
        enter("complete")
    except BaseException as exc:
        signal.setitimer(signal.ITIMER_REAL, 0)
        failure = dict(
            complete=False,
            phase=phase,
            failure=f"{type(exc).__name__}: {exc}",
            timings=timings | dict(total_s=perf_counter() - start),
        )
        (args.output / "incomplete.json").write_text(
            json.dumps(failure, indent=2) + "\n"
        )
        phase = "failed"
        emit()
        raise
    finally:
        stop.set()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
