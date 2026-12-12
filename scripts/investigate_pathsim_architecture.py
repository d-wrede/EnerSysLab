"""Short serial C1 measurements; synthetic inputs and complete provenance."""

import argparse
import hashlib
import json
import platform
import runpy
import statistics
import subprocess
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pathsim
import thermal_energy_storage_model

from enersyslab.experiments.native_pathsim import run_dynamic

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    b = runpy.run_path(str(ROOT / "examples/pathsim_native/b_hydraulic.py"))
    c = runpy.run_path(str(ROOT / "examples/pathsim_native/c_external.py"))
    jobs = {
        "A_modular": lambda: run_dynamic(),
        "A_compact": lambda: run_dynamic(compact=True),
        "B_modular": lambda: b["run"](),
        "B_compact": lambda: b["run"](compact=True),
        "C_single": lambda: c["run"](),
        "C_iterative_same_grid": lambda: c["run"]("iterative"),
        "C_substeps": lambda: c["run"](
            "iterative", "explicit", 30, charge=40, discharge=5
        ),
        "C_substeps_half_dt": lambda: c["run"](
            "iterative", "explicit", 15, charge=40, discharge=5
        ),
        "C_implicit": lambda: c["run"]("iterative", "implicit", 30),
    }
    measurements = {}
    for name, job in jobs.items():
        results = [job() for _ in range(args.repeats)]
        measurements[name] = results[0]
        timings = [result["runtime_s"] for result in results]
        measurements[name]["runtime_repeats_s"] = timings
        measurements[name]["runtime_median_s"] = statistics.median(timings)
    files = [
        Path(__file__),
        ROOT / "uv.lock",
        ROOT / "pyproject.toml",
        ROOT / "tests/test_pathsim_architecture.py",
        ROOT / "src/enersyslab/adapters/tes_1d_coupled.py",
    ]
    for pattern in (
        "src/enersyslab/experiments/*.py",
        "examples/pathsim_native/*.py",
    ):
        files += sorted(ROOT.glob(pattern))
    files += [
        ROOT / f"src/enersyslab/{name}.py"
        for name in (
            "junctions",
            "junction_reference",
            "models",
            "controllers",
        )
    ]
    pathsim_root = Path(pathsim.__file__).parent
    tes_root = Path(thermal_energy_storage_model.__file__).parent
    comparisons = {
        "A_final_temperature_difference_k": abs(
            measurements["A_modular"]["temperatures_k"][-1]
            - measurements["A_compact"]["temperatures_k"][-1]
        ),
        "B_final_temperature_difference_k": abs(
            measurements["B_modular"]["temperatures_k"][-1]
            - measurements["B_compact"]["temperatures_k"][-1]
        ),
        "C_same_grid_max_layer_difference_k": float(
            np.max(
                np.abs(
                    np.array(measurements["C_single"]["final_layers_k"])
                    - measurements["C_iterative_same_grid"]["final_layers_k"]
                )
            )
        ),
        "C_substeps_half_dt_final_layer_difference_k": float(
            np.max(
                np.abs(
                    np.array(measurements["C_substeps"]["final_layers_k"])
                    - measurements["C_substeps_half_dt"]["final_layers_k"]
                )
            )
        ),
    }
    report = dict(
        source_revision=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        python=platform.python_version(),
        platform=platform.platform(),
        versions={
            name: version(name)
            for name in (
                "pathsim",
                "thermal-energy-storage-1d",
                "numpy",
                "scipy",
            )
        },
        source_sha256={str(p.relative_to(ROOT)): digest(p) for p in files},
        pathsim_sha256={
            str(p.relative_to(pathsim_root)): digest(p)
            for p in sorted(pathsim_root.rglob("*.py"))
        },
        tes_sha256={
            str(p.relative_to(tes_root)): digest(p)
            for p in sorted(tes_root.rglob("*.py"))
        },
        measurements=measurements,
        comparisons=comparisons,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Never overwrite previously archived evidence by accident.
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    for name, result in measurements.items():
        print(
            name,
            result["accepted_intervals"],
            f"{result['runtime_median_s']:.6f}s",
            f"balance={result['balance_residual_j']:.3g} J",
        )
    print(json.dumps(comparisons, indent=2))


if __name__ == "__main__":
    main()
