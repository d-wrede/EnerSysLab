"""Reproducible synthetic microbenchmark; production functions stay unchanged.

Historical production is read from git (091cb97), Task 1 and current production
are the same checked-in function. Timing is uninstrumented; separate single
calls record work. No private inputs, annual runs or TES advances are used.
"""

import argparse
import ast
import hashlib
import inspect
import json
import platform
import statistics
import subprocess
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import scipy
from scipy.optimize import brentq

from enersyslab import solar_operating_point as reusable
from enersyslab import solar_routing as production
from enersyslab.models import collector_outlet
from enersyslab.pipes import ThermalPipe, thermal_pipe

PARAMETERS = {
    "reference_area_m2": 100,
    "reference_area_basis": "aperture",
    "eta_0": 0.8,
    "a1_w_per_m2_k": 3,
    "a2_w_per_m2_k2": 0.01,
}


def historical_source():
    return subprocess.check_output(
        [
            "git",
            "show",
            "091cb97:src/enersyslab/solar_routing.py",
        ],
        text=True,
    )


def load_function(source, namespace, name="piped_operating_point"):
    node = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == name
    )
    exec(
        compile(
            ast.Module(body=[node], type_ignores=[]),
            "<reference-solar>",
            "exec",
        ),
        namespace,
    )
    return namespace[name]


def boundary(circuit, i):
    plant = SimpleNamespace(
        components={
            "collectors": SimpleNamespace(
                parameters=circuit.collector.parameters
            ),
            **{
                name: SimpleNamespace(
                    parameters=vars(pipe or ThermalPipe(0, 0, 293))
                )
                for name, pipe in zip(
                    production.PIPE_NAMES,
                    (circuit.supply_pipe, circuit.return_pipe),
                    strict=True,
                )
            },
        }
    )
    return (
        plant,
        SimpleNamespace(maximum_temperature_k=i.maximum_temperature_k),
        i.irradiance_w_per_m2,
        i.ambient_temperature_k,
        i.return_temperature_k,
        i.required_temperature_k,
        i.specific_heat_j_per_kg_k,
        i.maximum_mass_flow_kg_per_s,
        i,
    )


def measure_work(call, is_reusable):
    counters = {
        "collector_evaluations": 0,
        "pipe_evaluations": 0,
        "root_iterations": 0,
        "fallbacks": 0,
    }
    original_pipe = ThermalPipe.evaluate
    loops = 0

    def collector(*args, **kwargs):
        counters["collector_evaluations"] += 1
        return collector_outlet(*args, **kwargs)

    def pipe(*args, **kwargs):
        counters["pipe_evaluations"] += 1
        return original_pipe(*args, **kwargs)

    def root(*args, **kwargs):
        x, info = brentq(*args, **{**kwargs, "full_output": True})
        counters["root_iterations"] += max(0, info.iterations)
        return x

    # Count Python bisection loop entries separately from Brent iterations.
    # The reference code is loaded into a private globals dictionary.
    def tracer(frame, event, arg):
        nonlocal loops
        if (
            event == "line"
            and frame.f_code.co_name
            in ("piped_operating_point", "field_operating_point")
            and "middle" in frame.f_locals
        ):
            # Exact loop count is obtained from the final `_` loop index below.
            loops = max(loops, frame.f_locals.get("_", -1) + 1)
        return tracer

    import sys

    namespace = call.__dict__.get("reference_globals")
    if namespace is not None:
        namespace.update(collector_outlet=collector, brentq=root)
    with (
        patch.object(ThermalPipe, "evaluate", pipe),
        patch.object(reusable, "collector_outlet", collector),
    ):
        if not is_reusable:
            sys.settrace(tracer)
        try:
            point = call()
        finally:
            sys.settrace(None)
    if namespace is not None:
        namespace.update(collector_outlet=collector_outlet, brentq=brentq)
    if is_reusable:
        assert counters["collector_evaluations"] == (
            point.diagnostics.collector_evaluations
        )
        assert (
            counters["pipe_evaluations"] == point.diagnostics.pipe_evaluations
        )
        counters["root_iterations"] = point.diagnostics.root_iterations
        counters["fallbacks"] = point.diagnostics.fallbacks
        counters["diagnostics"] = asdict(point.diagnostics)
    else:
        counters["root_iterations"] += loops
        counters["fallbacks"] = int(
            loops > 0 and counters["root_iterations"] > loops
        )
    return point, counters


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--calls", type=int, default=200)
    args = parser.parse_args()
    if args.repeats < 2 or args.calls < 1:
        parser.error("Require at least two repeats and one call")
    old_source = historical_source()
    current_source = inspect.getsource(production.piped_operating_point)
    sources = {
        "historical_production": old_source,
        "task1_current_production": current_source,
    }
    unpiped_source = inspect.getsource(production.field_operating_point)
    rows = []
    for case, params, length, required, irradiance in [
        ("piped_root", PARAMETERS, 20, 343, 800),
        ("interior_region", PARAMETERS, 200, 333, 800),
        ("dark", PARAMETERS, 20, 343, 0),
        ("upper_bound", PARAMETERS, 20, 314, 800),
        ("unpiped_quadratic", PARAMETERS, 0, 343, 800),
        (
            "unpiped_linear",
            {
                "aperture_area_m2": 100,
                "optical_efficiency": 0.8,
                "loss_w_per_m2_k": 3,
            },
            0,
            343,
            800,
        ),
    ]:
        circuit = reusable.SolarCircuit(
            reusable.NativeCollector(params),
            ThermalPipe(length, 2 if length == 200 else 0.3, 293)
            if length
            else None,
            ThermalPipe(length, 2 if length == 200 else 0.3, 293)
            if length
            else None,
        )
        i = reusable.OperatingInputs(
            irradiance, 293, 313, required, 0.01, 2, 373
        )
        calls = {"reusable": lambda circuit=circuit, i=i: circuit.solve(i)}
        for name, source in sources.items():
            namespace = {
                **vars(production),
                "ThermalPipe": ThermalPipe,
                "thermal_pipe": thermal_pipe,
            }
            function = load_function(source, namespace)

            arguments = boundary(circuit, i)

            def call(function=function, arguments=arguments):
                return function(*arguments)

            call.reference_globals = namespace
            calls[name] = call
        if length == 0:
            namespace = {**vars(production)}
            function = load_function(
                unpiped_source, namespace, "field_operating_point"
            )
            arguments = (params, irradiance, 293, 313, required, 373, 4180, i)

            def call(function=function, arguments=arguments):
                return function(*arguments)

            call.reference_globals = namespace
            calls["task1_native_unpiped"] = call
        reference_results = {}
        for name, call in calls.items():
            call()  # Warm immutable caches and interpreter specialization.
            timings = []
            for _ in range(args.repeats):
                start = perf_counter()
                for _ in range(args.calls):
                    call()
                timings.append((perf_counter() - start) / args.calls)
            point, work = measure_work(call, name == "reusable")
            if name == "reusable":
                mass, delivered, power = (
                    point.mass_flow_kg_per_s,
                    point.delivered_temperature_k,
                    point.delivered_power_w,
                )
            else:
                mass, delivered, power = point[:3]
            reference_results[name] = (mass, delivered, power)
            violations = int(
                bool(mass)
                and (
                    not i.minimum_mass_flow_kg_per_s
                    <= mass
                    <= i.maximum_mass_flow_kg_per_s
                    or delivered < required
                    or power <= 0
                )
            )
            rows.append(
                {
                    "case": case,
                    "variant": name,
                    "seconds_per_call": timings,
                    "median_seconds": statistics.median(timings),
                    "mass_flow_kg_per_s": mass,
                    "delivered_temperature_k": delivered,
                    "delivered_power_w": power,
                    "temperature_residual_k": delivered - required
                    if mass
                    else None,
                    "feasibility_violations": violations,
                    **work,
                }
            )
        for row in rows[-len(calls) :]:
            row["flow_difference_from_task1_kg_per_s"] = (
                row["mass_flow_kg_per_s"]
                - reference_results["task1_current_production"][0]
            )
    # Also close a single interval using each numerical path, with identical
    # physical boundaries and explicit interval-mean return semantics.
    import importlib.util

    path = Path("examples/solar_controller/coupled_interval.py")
    spec = importlib.util.spec_from_file_location("coupled_example", path)
    coupled = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(coupled)
    circuit = reusable.SolarCircuit(
        reusable.NativeCollector(PARAMETERS),
        ThermalPipe(20, 0.3, 293.15),
        ThermalPipe(20, 0.3, 293.15),
    )
    coupling = {}
    for name in ("reusable", *sources):
        if name == "reusable":

            def solve(i):
                p = circuit.solve(i)
                return (
                    p.mass_flow_kg_per_s,
                    p.delivered_temperature_k,
                    p.delivered_power_w,
                )
        else:
            function = load_function(
                sources[name],
                {
                    **vars(production),
                    "ThermalPipe": ThermalPipe,
                },
            )

            def solve(i, function=function):
                return function(*boundary(circuit, i))[:3]

        coupling[name] = coupled.close_interval(solve)
    payload = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "scipy": scipy.__version__,
        "repeats": args.repeats,
        "calls_per_repeat": args.calls,
        "task1_is_current_production": True,
        "cases_use_same_parameters_for_all_variants": True,
        "source_sha256": {
            name: hashlib.sha256(source.encode()).hexdigest()
            for name, source in {
                **sources,
                "task1_native_unpiped": unpiped_source,
            }.items()
        },
        "file_sha256": {
            str(p.resolve().relative_to(Path.cwd())): hashlib.sha256(
                p.read_bytes()
            ).hexdigest()
            for p in (
                Path(reusable.__file__),
                Path(production.__file__),
                Path(__file__),
                Path("uv.lock"),
            )
        },
        "measurements": rows,
        "coupled_interval": coupling,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"Wrote {len(rows)} measurements to {args.output}")


if __name__ == "__main__":
    main()
