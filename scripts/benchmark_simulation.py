"""Repeat real YAML/CLI runs in fresh processes; no timing assertions.

Example: uv run --extra tes-1d --extra profiling python
scripts/benchmark_simulation.py SCENARIO --output /tmp/benchmark
"""

import argparse
import contextlib
import hashlib
import json
import statistics
import subprocess
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch


def worker(args):
    from enersyslab import cli
    from enersyslab.routing_simulation import RoutingRuntime
    from enersyslab.simulation import Runtime
    from enersyslab.try_simulation import TryRuntime

    phases = {}

    def measure(function, name):
        def wrapped(*a, **kw):
            start = perf_counter()
            try:
                return function(*a, **kw)
            finally:
                phases[name] = perf_counter() - start

        return wrapped

    command = [
        "simulate",
        str(args.scenario),
        "--duration",
        args.duration,
        "--output",
        str(args.output),
    ]
    if args.mode != "plain":
        command += ["--profile"]
    if args.mode == "pyinstrument":
        command += ["--profiler", "pyinstrument"]
    args.output.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        for cls in (Runtime, TryRuntime, RoutingRuntime):
            for name in ("run", "export"):
                stack.enter_context(
                    patch.object(cls, name, measure(getattr(cls, name), name))
                )
        with (args.output / "console.txt").open("w") as log:
            start = perf_counter()
            with (
                contextlib.redirect_stdout(log),
                contextlib.redirect_stderr(log),
            ):
                status = cli.main(command)
            elapsed = perf_counter() - start
    if status:
        raise RuntimeError(
            f"Simulation failed; see {args.output / 'console.txt'}"
        )
    hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(args.output.glob("*.csv"))
    }
    result = dict(
        mode=args.mode,
        duration=args.duration,
        wall_s=elapsed,
        simulation_s=phases["run"],
        export_s=phases["export"],
        fixed_and_other_s=elapsed - sum(phases.values()),
        trace_sha256=hashes,
    )
    (args.output / "benchmark.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument(
        "--worker", action="store_true", help=argparse.SUPPRESS
    )
    parser.add_argument(
        "--mode", choices=("plain", "lightweight", "pyinstrument")
    )
    parser.add_argument("--duration", default="1d")
    args = parser.parse_args()
    if args.worker:
        worker(args)
        return
    records = []
    for duration in ("1d", "7d"):
        # Alternate baseline and instrumented runs to limit order bias.
        modes = ["plain", "lightweight"] * args.repeats + ["pyinstrument"]
        for index, mode in enumerate(modes):
            output = args.output / f"{duration}-{index}-{mode}"
            subprocess.run(
                [
                    sys.executable,
                    __file__,
                    str(args.scenario),
                    "--worker",
                    "--output",
                    str(output),
                    "--mode",
                    mode,
                    "--duration",
                    duration,
                ],
                check=True,
            )
            record = json.loads((output / "benchmark.json").read_text())
            records.append(record)
            print(f"{duration} {mode}: {record['wall_s']:.3f}s", flush=True)
        hashes = [
            r["trace_sha256"] for r in records if r["duration"] == duration
        ]
        if any(h != hashes[0] for h in hashes):
            raise RuntimeError(
                "Native CSV traces differ across profiling modes"
            )
    summary = []
    for duration in ("1d", "7d"):
        for mode in ("plain", "lightweight", "pyinstrument"):
            group = [
                r
                for r in records
                if r["duration"] == duration and r["mode"] == mode
            ]
            summary.append(
                dict(
                    duration=duration,
                    mode=mode,
                    repeats=len(group),
                    **{
                        key: statistics.median(r[key] for r in group)
                        for key in (
                            "wall_s",
                            "simulation_s",
                            "export_s",
                            "fixed_and_other_s",
                        )
                    },
                )
            )
    (args.output / "comparison.json").write_text(
        json.dumps(
            dict(records=records, medians=summary, traces_identical=True),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
