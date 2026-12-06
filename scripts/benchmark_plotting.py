"""Measure saved-run loading, figure construction and PNG rendering separately.

Example: uv run --locked python scripts/benchmark_plotting.py results/my-run \
    --output /tmp/plot-benchmark
Use --plotting-source to compare an earlier plotting.py on the same saved run.
"""

import argparse
import importlib.util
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

    stats = {"load_s": 0, "build_s": 0, "save_s": 0}

    def measured(target, name, key):
        original = getattr(target, name)

        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            result = original(*args, **kwargs)
            stats[key] += time.perf_counter() - start
            return result

        setattr(target, name, wrapper)

    measured(module, "load_run", "load_s")
    measured(module, "build_figures", "build_s")
    measured(Figure, "savefig", "save_s")
    options = {"full_resolution": True} if args.full_resolution else {}
    start = time.perf_counter()
    paths = module.plot_run(args.run, output=args.output, **options)
    stats.update(total_s=time.perf_counter() - start, figures=len(paths))
    report = json.dumps(stats, indent=2) + "\n"
    (args.output / "benchmark.json").write_text(report)
    print(report, end="")


if __name__ == "__main__":
    main()
