"""Serial C2a benchmarks with conservation and source provenance."""

import argparse
import hashlib
import json
import platform
import runpy
import statistics
import subprocess
import time
from importlib.metadata import version
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def repeated(function, repeats):
    results = [function() for _ in range(repeats)]
    first = results[0]
    first["runtime_samples_s"] = [r["runtime_s"] for r in results]
    first["runtime_s"] = statistics.median(first["runtime_samples_s"])
    for result in results[1:]:
        if "final_layers_k" in first:
            np.testing.assert_array_equal(
                first["final_layers_k"], result["final_layers_k"]
            )
    return first


def run(repeats):
    lab = runpy.run_path(str(ROOT / "examples/execution_groups/reference.py"))
    c1 = runpy.run_path(str(ROOT / "examples/pathsim_native/c_external.py"))
    production = runpy.run_path(
        str(ROOT / "examples/execution_groups/production_reference.py")
    )["ProductionJointReference"]
    hydraulics = {
        s: repeated(lambda s=s: lab["run_hydraulic"](s), repeats)
        for s in ("native", "direct", "root")
    }
    compact_reference = repeated(
        lambda: lab["run_hydraulic"]("compact"), repeats
    )
    single = {
        s: repeated(lambda s=s: c1["run"](s), repeats)
        for s in ("explicit-single", "iterative")
    }
    coupled = {
        f"{solver}-{dt}": repeated(
            lambda solver=solver, dt=dt: lab["run_coupled"](dt, solver),
            repeats,
        )
        for solver in ("explicit", "implicit")
        for dt in (10, 5, 2.5, 1.25)
    }
    production_checks = []
    for solver in ("explicit", "implicit"):
        for transfer in (0, 1, 4, 40):
            reference = production(transfer, solver)
            start = time.perf_counter()
            expected = reference.trial_layers(30)
            elapsed = time.perf_counter() - start
            sim, block, _, assembly = lab["build_coupled"](30, solver)
            sim.reset()
            assembly.transfer = transfer
            block.buffer(30)
            start = time.perf_counter()
            block.step(0, 30)
            joint_elapsed = time.perf_counter() - start
            actual = np.array(
                [
                    c.result.state.temperatures + 273.15
                    for c in block.pending[0].members
                ]
            )
            production_checks.append(
                dict(
                    solver=solver,
                    transfer_kg_per_s=transfer,
                    max_layer_difference_k=float(
                        np.max(abs(actual - expected))
                    ),
                    production_runtime_s=elapsed,
                    joint_runtime_s=joint_elapsed,
                    production_copies=[
                        reference.coupling_statistics["storage_copies"],
                        reference.other.coupling_statistics["storage_copies"],
                    ],
                    joint_copies=[m.copies for m in block.external.members],
                )
            )
            block.revert()
    temporal = {}
    for solver in ("explicit", "implicit"):
        fine = coupled[f"{solver}-1.25"]
        temporal[solver] = {
            str(dt): float(
                np.max(
                    abs(
                        np.array(coupled[f"{solver}-{dt}"]["final_layers_k"])
                        - fine["final_layers_k"]
                    )
                )
            )
            for dt in (10, 5, 2.5)
        }
    rejection = {}
    from pathsim.solvers import ESDIRK32, RKBS32

    for Solver in (RKBS32, ESDIRK32):
        sim, block, scope, _ = lab["build_coupled"](
            2, reject=True, Solver=Solver
        )
        sim.run(2, reset=True)
        rejected = [a for a in sim.attempts if not a[0]]
        if not rejected or not all(
            before == after for _, before, after in rejected
        ):
            raise ValueError("Joint rejection regression")
        rejection[Solver.__name__] = dict(
            rejected_attempts=len(rejected),
            accepted_intervals=len(block.accepted),
            advances=[m.advances for m in block.external.members],
            rollback_unchanged=True,
        )
    paths = sorted(
        list((ROOT / "src/enersyslab/experiments").glob("*.py"))
        + list((ROOT / "examples/execution_groups").glob("*.py"))
        + [Path(__file__).resolve(), ROOT / "uv.lock"]
    )
    return dict(
        baseline="62a6e3e",
        revision=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        python=platform.python_version(),
        repeats=repeats,
        versions={
            name: version(name)
            for name in (
                "pathsim",
                "thermal-energy-storage-1d",
                "numpy",
                "scipy",
            )
        },
        source_sha256={
            str(p.relative_to(ROOT)): hashlib.sha256(
                p.read_bytes()
            ).hexdigest()
            for p in paths
        },
        hydraulics=hydraulics,
        compact_reference=compact_reference,
        single_external=single,
        coupled=coupled,
        production_checks=production_checks,
        temporal_errors_k=temporal,
        real_rejections=rejection,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    if args.output.exists():
        parser.error("output must be new")
    args.output.write_text(json.dumps(run(args.repeats), indent=2) + "\n")
