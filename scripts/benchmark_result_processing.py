"""Measure one result consumer case in a fresh process; use disposable output.

Run cases serially under identical conditions. Integration timing includes
accepted recording. Preparation is run() minus native integration.
This does not isolate solver-only work.
An archived plot case never imports or constructs a physical runtime.
"""

import argparse
import hashlib
import json
import resource
from pathlib import Path
from time import perf_counter


def size(directory):
    return sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())


def measure(args):
    from enersyslab.plotting import plot_run

    if args.output.exists():
        raise ValueError("Benchmark requires a fresh output directory")
    initialization = perf_counter()
    runtime = None
    timings = dict(
        integration_recording_s=0.0, preparation_s=0.0, export_s=0.0
    )
    if args.archive is not None:
        timings["initialization_s"] = 0.0
        start = perf_counter()
        plot_run(
            args.archive,
            output=args.output,
            profile=args.plot_profile,
            components=args.component,
            groups=args.group,
        )
        timings["plot_s"] = perf_counter() - start
        result_bytes, plot_bytes = 0, size(args.output)
        details = dict(archive=str(args.archive))
    else:
        from enersyslab.modular_config import load_modular
        from enersyslab.modular_runtime import build_modular

        config = load_modular(args.scenario, duration_s=args.duration_s)
        if hasattr(config.scenario, "result_export"):
            from enersyslab.result_processing import PlotRequest, ResultExport

            config.scenario.result_export = ResultExport(
                profile=args.export_profile,
                components=args.component or [],
            )
            if args.plots:
                config.scenario.result_plots = PlotRequest(
                    profile=args.plot_profile
                )
        elif args.export_profile != "full":
            raise ValueError("Baseline supports full export only")
        runtime = build_modular(config)
        runtime.simulation.capture_audits = False
        timings["initialization_s"] = perf_counter() - initialization
        original = runtime.simulation.run

        def integrate(*a, **kw):
            start = perf_counter()
            result = original(*a, **kw)
            timings["integration_recording_s"] += perf_counter() - start
            return result

        runtime.simulation.run = integrate
        run = runtime.run

        def observed_run():
            start = perf_counter()
            result = run()
            timings["preparation_s"] += (
                perf_counter() - start - timings["integration_recording_s"]
            )
            return result

        runtime.run = observed_run
        # Time plots separately from the runtime export while retaining the
        # declared consumer demand before simulation construction.
        from unittest.mock import patch

        start = perf_counter()
        with (
            patch("enersyslab.result_processing.render_requested")
            if hasattr(config.scenario, "result_export")
            else _no_patch()
        ):
            result = runtime.export(args.output)
        timings["export_s"] = (
            perf_counter()
            - start
            - timings["integration_recording_s"]
            - timings["preparation_s"]
        )
        result_bytes = size(args.output)
        timings["plot_s"] = 0.0
        if args.plots:
            start = perf_counter()
            plot_run(
                None,
                source=runtime.result_bundle.source(),
                output=args.output / "plots",
                profile=args.plot_profile,
            )
            timings["plot_s"] = perf_counter() - start
        plot_bytes = size(args.output / "plots")
        digest = hashlib.sha256()
        for part in runtime.assemblies.values():
            for row in part.view.coordinator.rows:
                digest.update(json.dumps(row, sort_keys=True).encode())
        exported_points = json.loads(
            (args.output / "manifest.json").read_text()
        ).get("exported_data_points")
        if exported_points is None:
            exported_points = 0
            for path in args.output.glob("*.csv"):
                with path.open() as stream:
                    channels = len(next(stream).strip().split(",")) - 2
                    exported_points += channels * sum(1 for _ in stream)
        details = dict(
            duration_s=config.scenario.duration_s,
            max_dt_s=config.scenario.max_dt_s,
            export_profile=args.export_profile,
            accepted_intervals=result["accepted_intervals"],
            native_history_sha256=digest.hexdigest(),
            exported_data_points=exported_points,
            prepared_data_points=(
                sum(
                    len(t) * len(data)
                    for t, _, data, _ in runtime.result_bundle.traces.values()
                )
                if hasattr(runtime, "result_bundle")
                else exported_points
            ),
        )
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return dict(
        **details,
        **timings,
        peak_rss_mib=usage.ru_maxrss / 1024,
        swap_out_count=usage.ru_nswap,
        swap_mib=None,
        result_mib=result_bytes / 1024**2,
        plot_mib=plot_bytes / 1024**2,
    )


def _no_patch():
    from contextlib import nullcontext

    return nullcontext()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--scenario", type=Path)
    source.add_argument("--archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--duration-s", type=float, default=86400)
    parser.add_argument(
        "--export-profile",
        choices=("full", "selected", "summary"),
        default="full",
    )
    parser.add_argument("--component", action="append")
    parser.add_argument("--group", action="append")
    parser.add_argument("--plots", action="store_true")
    parser.add_argument(
        "--plot-profile",
        choices=("overview", "detailed", "debug"),
        default="overview",
    )
    print(json.dumps(measure(parser.parse_args()), indent=2))


if __name__ == "__main__":
    main()
