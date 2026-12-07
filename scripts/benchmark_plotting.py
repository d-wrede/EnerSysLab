"""Measure saved-run loading, preparation, rendering and output sizes.

Example: uv run --locked python scripts/benchmark_plotting.py results/my-run \
    --output /tmp/plot-benchmark
Use --plotting-source to compare an earlier plotting.py on the same saved run.
"""

import argparse
import importlib.util
import inspect
import json
import sys
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib.figure import Figure  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plotting-source", type=Path)
    parser.add_argument("--full-resolution", action="store_true")
    parser.add_argument("--format", choices=("html", "png"), default="html")
    args = parser.parse_args()
    if args.plotting_source:
        spec = importlib.util.spec_from_file_location(
            "plot_benchmark", args.plotting_source
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    else:
        import enersyslab.plotting as module

    stats = {"load_s": 0, "prepare_s": 0, "build_s": 0, "save_s": 0}

    def measured(target, name, key):
        original = getattr(target, name)

        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            result = original(*args, **kwargs)
            stats[key] += time.perf_counter() - start
            return result

        setattr(target, name, wrapper)

    measured(module, "load_run", "load_s")
    if hasattr(module, "prepare_curves"):
        measured(module, "prepare_curves", "prepare_s")
        measured(module, "_matplotlib_figures", "build_s")
        measured(module, "build_html_figure", "build_s")
    else:
        measured(module, "build_figures", "build_s")
    measured(Figure, "savefig", "save_s")
    if args.format == "html":
        from plotly.graph_objects import Figure as PlotlyFigure

        measured(PlotlyFigure, "write_html", "save_s")
    options = {"full_resolution": True} if args.full_resolution else {}
    if "format" in inspect.signature(module.plot_run).parameters:
        options["format"] = args.format
    elif args.format != "png":
        parser.error("The earlier plotting module supports only --format png")
    start = time.perf_counter()
    paths = module.plot_run(args.run, output=args.output, **options)
    stats.update(
        total_s=time.perf_counter() - start,
        format=args.format,
        figures=len(paths),
        output_bytes=sum(p.stat().st_size for p in paths),
        file_bytes={p.name: p.stat().st_size for p in paths},
        asset_bytes=(args.output / "plotly.min.js").stat().st_size
        if args.format == "html"
        else 0,
    )
    report = json.dumps(stats, indent=2) + "\n"
    (args.output / "benchmark.json").write_text(report)
    print(report, end="")


if __name__ == "__main__":
    main()
