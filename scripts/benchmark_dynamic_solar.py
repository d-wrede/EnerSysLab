"""Reproducible bounded D2 matrix; no annual run or production mutation."""

import argparse
import hashlib
import json
import platform
import time
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path
from statistics import median
from unittest.mock import patch

from enersyslab import solar_routing
from enersyslab.experiments.solar_comparison import (
    build_comparison,
    summarize,
    synthetic_provider,
)
from enersyslab.experiments.solar_reference import load_reference
from enersyslab.pipes import ThermalPipe
from enersyslab.solar import load_solar
from enersyslab.weather import WeatherProvider

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(variant, reference, provider, duration, dt, repeats):
    circuit, dynamic = reference.models()
    run = build_comparison(
        variant,
        circuit,
        dynamic,
        provider,
        period_s=75,
        max_dt_s=dt,
        controller=reference.controller,
    )
    collector, pipe, brent = (
        solar_routing.collector_outlet,
        ThermalPipe.evaluate,
        solar_routing.brentq,
    )

    def counted_collector(*args, **kwargs):
        run.counters["collector"] += 1
        return collector(*args, **kwargs)

    def counted_pipe(*args, **kwargs):
        run.counters["pipe"] += 1
        return pipe(*args, **kwargs)

    def counted_brent(function, *args, **kwargs):
        def counted(x):
            run.counters["scalar_residual_evaluations"] += 1
            return function(x)

        # Ask SciPy for the actual iterations without altering its tolerances.
        root, info = brent(counted, *args, **kwargs, full_output=True)
        run.counters["inner_root_iterations"] += info.iterations
        return root

    results = []
    for _ in range(repeats):
        start = time.perf_counter()
        if variant == "A":
            with (
                patch.object(
                    solar_routing, "collector_outlet", counted_collector
                ),
                patch.object(ThermalPipe, "evaluate", counted_pipe),
                patch.object(solar_routing, "brentq", counted_brent),
            ):
                run.simulation.run(duration, reset=True)
        else:
            run.simulation.run(duration, reset=True)
        elapsed = time.perf_counter() - start
        result = summarize(run)
        if results and result != results[0]["metrics"]:
            raise ValueError("Nondeterministic fresh replay")
        results.append(dict(runtime_s=elapsed, metrics=result))
    return dict(
        variant=variant,
        maximum_dt_s=dt,
        sample_period_s=75 if variant in "CD" else None,
        runtime_median_s=median(r["runtime_s"] for r in results),
        repetitions=results,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--weather", type=Path)
    parser.add_argument("--solar", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1 or bool(args.weather) != bool(args.solar):
        parser.error("Require repeats >= 1 and both weather and solar paths")
    reference_path = ROOT / "examples/dynamic_solar/reference.yaml"
    reference = load_reference(reference_path)
    cases = [("synthetic_6h", synthetic_provider, 21600)]
    inputs = {}
    if args.weather:
        weather = WeatherProvider.from_csv(args.weather)
        solar = load_solar(args.solar, weather, args.weather)
        start = 181 * 86400  # July 1, fixed MEZ, abstract non-leap TRY year.

        def summer(t):
            moment = start + t
            w = weather.at(moment)
            return replace(
                synthetic_provider(t),
                irradiance_w_per_m2=solar[int(moment // 3600)],
                ambient_temperature_k=w.temperature_k,
            )

        cases.append(("try_july_01_07", summer, 7 * 86400))
        inputs = {
            "weather_sha256": digest(args.weather),
            "solar_sha256": digest(args.solar),
            "solar_metadata_sha256": digest(
                args.solar.with_suffix(".metadata.json")
            ),
            "weather_metadata_sha256": digest(
                args.weather.parent / "metadata.json"
            ),
        }
    files = [
        *sorted((ROOT / "src/enersyslab").glob("*solar*.py")),
        ROOT / "src/enersyslab/solar_control.py",
        ROOT / "src/enersyslab/experiments/solar_comparison.py",
        ROOT / "src/enersyslab/experiments/solar_reference.py",
        ROOT / "scripts/benchmark_dynamic_solar.py",
        reference_path,
        ROOT / "uv.lock",
    ]
    output = dict(
        python=platform.python_version(),
        platform=platform.platform(),
        versions={
            name: version(name) for name in ("pathsim", "scipy", "numpy")
        },
        source_sha256={str(p.relative_to(ROOT)): digest(p) for p in files},
        inputs=inputs,
        reference=reference.model_dump(),
        timing_policy="same warmed process; setup/export excluded; A counts "
        "via temporary wrappers; all counters include rejected work",
        cases=[],
    )
    for name, provider, duration in cases:
        for dt in (30, 75):
            for variant in "ABCD":
                result = measure(
                    variant, reference, provider, duration, dt, args.repeats
                )
                result.update(case=name, duration_s=duration)
                output["cases"].append(result)
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(output, indent=2) + "\n")
                m = result["repetitions"][0]["metrics"]
                print(
                    f"{name} {variant} dt={dt}: "
                    f"{result['runtime_median_s']:.3f}s "
                    f"{m['delivered_j'] / 3.6e6:.3f}kWh",
                    flush=True,
                )


if __name__ == "__main__":
    main()
