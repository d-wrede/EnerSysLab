"""Measure imported TES-1D physics and adapter costs for the Solar70 buffer.

Example: uv run --locked python scripts/benchmark_buffer_costs.py --output
/tmp/buffer-costs.json. Held boundaries exclude solar/network routing.
The warmed native step includes copying water state, but no model clone. Each
adapter residual includes a private model clone. The converged adapter timing
includes buffer/step/revert, retaining the same committed initial state.
"""

import argparse
import copy
import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

import numpy as np

from enersyslab.config import Plant, read_yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PLANT = (
    ROOT / "tests/fixtures/tempelhof_legacy/plant_tempelhof_solar_70.yaml"
)


def measure(operation, iterations):
    """Warm caches, then measure one batch."""
    operation()
    start = perf_counter()
    for _ in range(iterations):
        operation()
    return (perf_counter() - start) / iterations * 1e6


def benchmark(plant_path, iterations, repeats, dt):
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage

    plant = Plant.model_validate(read_yaml(plant_path))
    component = plant.components["buffer"]
    if component.model != "stratified_water_1d":
        raise ValueError("Benchmark requires a stratified buffer")
    p = component.parameters
    water = plant.media[component.medium]
    cp = water.specific_heat_j_per_kg_k
    report = dict(
        python=platform.python_version(),
        platform=platform.platform(),
        versions={
            n: version(n)
            for n in ("thermal-energy-storage-1d", "pathsim", "numpy")
        },
        source_sha256={
            str(path.relative_to(ROOT)): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in (
                Path(__file__),
                ROOT / "src/enersyslab/adapters/tes_1d_coupled.py",
                plant_path,
            )
        },
        parameters=p,
        ambient_temperature_k=293.15,
        initial_temperatures_k=[353.15, 343.15, 333.15, 323.15, 313.15],
        dt_s=dt,
        iterations=iterations,
        repeats=repeats,
        timing="Unprofiled median microseconds per operation; alternating "
        "categories, warmed caches, same initial water state. Model.step "
        "includes external solver bookkeeping and loss calculation, not "
        "just the five-cell arithmetic. Synthetic held boundaries exclude "
        "network/solar routing, PTES and full PathSim graph scheduling.",
        cases={},
    )
    if p["layers"] != 5:
        raise ValueError("Benchmark initial profile requires five layers")
    for name, charge, discharge in (
        ("idle", 0.0, 0.0),
        ("charge", 1.0, 0.0),
        ("discharge", 0.0, 1.0),
        ("simultaneous", 1.0, 1.0),
    ):
        streams = ((charge, 363.15), (discharge, 308.15))

        def boundary(
            time,
            top,
            outlets,
            streams=streams,
            charge=charge,
            discharge=discharge,
        ):
            charging = charge * cp * (streams[0][1] - outlets[0])
            extracted = discharge * cp * (outlets[1] - streams[1][1])
            return ((charging, 0.0, extracted, extracted, 0.0), streams, 0.0)

        storage = TwoCircuitStorage(
            p, water, report["initial_temperatures_k"], 293.15, boundary
        )
        outlets = np.array(storage.interval_outlets())
        _, trial = storage.evaluate_interval(outlets, dt)
        _, reference, inputs, *_ = trial
        # Native model belongs only to this benchmark; production keeps clones.
        native_model = copy.deepcopy(storage.model)

        def native_step(
            native_model=native_model, storage=storage, inputs=inputs
        ):
            return native_model.step(storage.committed.copy(), dt, inputs)

        def solve(storage=storage):
            storage.buffer(dt)
            storage.step(0.0, dt)
            storage.revert()

        native = native_step()
        np.testing.assert_array_equal(
            native.state.temperatures, reference.state.temperatures
        )
        operations = dict(
            native_step=native_step,
            model_clone=storage.copy_trial_model,
            adapter_residual=lambda storage=storage, outlets=outlets: (
                storage.evaluate_interval(outlets, dt)
            ),
            converged_adapter=solve,
        )
        samples = {key: [] for key in operations}
        for _ in range(repeats):
            for key, operation in operations.items():
                samples[key].append(measure(operation, iterations))
        # Count separately so call instrumentation does not bias the timings.
        with patch.object(
            storage, "evaluate_interval", wraps=storage.evaluate_interval
        ) as residual:
            solve()
            evaluations = residual.call_count
        medians = {key: median(values) for key, values in samples.items()}
        report["cases"][name] = dict(
            median_us=medians,
            samples_us=samples,
            residual_evaluations_per_solve=evaluations,
            residual_to_native_ratio=(
                medians["adapter_residual"] / medians["native_step"]
            ),
            converged_to_native_ratio=(
                medians["converged_adapter"] / medians["native_step"]
            ),
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plant", type=Path, default=DEFAULT_PLANT)
    parser.add_argument("--iterations", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--dt-s", type=float, default=75.0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.iterations < 1 or args.repeats < 1 or not 0 < args.dt_s < np.inf:
        parser.error("Require positive iterations, repeats and finite dt")
    report = benchmark(
        args.plant.resolve(), args.iterations, args.repeats, args.dt_s
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for name, case in report["cases"].items():
        print(
            name,
            json.dumps(case["median_us"]),
            f"residuals={case['residual_evaluations_per_solve']}",
        )


if __name__ == "__main__":
    main()
