"""Compact benchmark evidence; keep traces and prepared inputs local.

Example: uv run --locked python scripts/summarize_quickwins.py
results/quickwins-summer/measurements.json --output results/summer-summary.json
Annual worker measurements can be supplied together as individual JSON files.
"""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

import numpy as np


def work_counts(profile):
    """Use function call counts, never profiled seconds as execution time."""
    result = {}
    for key, count in profile.get("profile_counts", {}).items():
        filename, line, name = key.rsplit(":", 2)
        operation = None
        if filename.endswith("adapters/solar_routing.py") and (
            name == "evaluate_interval"
        ):
            operation = "joint_residual_evaluations"
        elif filename.endswith("adapters/tes_1d_coupled.py") and name in (
            "copy_trial_model",
            "advance_trial_model",
        ):
            operation = (
                "storage_copies"
                if name == "copy_trial_model"
                else "storage_advances"
            )
        elif name == "solve" and "numpy/linalg/" in filename:
            operation = "numpy_linear_solves"
        elif name == "collector_outlet":
            operation = "collector_solves"
        elif filename.endswith("solar_routing.py") and name == "evaluate":
            # Both source versions define the piped flow evaluator here.
            if int(line) < 190:
                operation = "solar_flow_evaluations"
        elif filename.endswith("benchmark_quickwins.py") and (
            name == "evaluate"
        ):
            operation = "solar_flow_evaluations"
        elif name in ("piped_operating_point", "route_heat", "brentq"):
            operation = name
        if operation:
            result[operation] = result.get(operation, 0) + count
    return result


def summarize(records):
    reference = next((r for r in records if r["variant"] == "baseline"), None)
    rows = {}
    for variant in dict.fromkeys(r["variant"] for r in records):
        group = [r for r in records if r["variant"] == variant]
        plain = [r for r in group if not r["profiled"]]
        profiles = [r for r in group if r["profiled"]]
        first = group[0]
        row = dict(
            unprofiled_repetitions=len(plain),
            all_passed=all(r["passed"] for r in group),
            failures=[r["failure"] for r in group if r["failure"]],
            failed_gates={
                k: v
                for k, v in first.get("balances", {}).items()
                if not v["within_tolerance"]
            },
            accepted_steps=first.get("accepted_steps"),
            balances_si=first.get("balances"),
            coupling=first.get("coupling"),
            buffer_work=first.get("buffer_work"),
            flow_cache=first.get("flow_cache"),
            solver_statistics=first.get("solver_statistics"),
            totals_si=first.get("totals_si"),
            switches=first.get("switches"),
            trajectory_max_deviation_k=first.get("trajectory_max_deviation_k"),
            source_sha256=first["provenance"]["source_sha256"],
            dependencies=first["provenance"]["dependencies"],
            benchmark_sha256=first["benchmark_sha256"],
            effective_solver=first["provenance"]["effective_configuration"][
                "scenario"
            ]["solver"],
        )
        if variant.startswith("tol-"):
            row["effective_solver"]["coupling_temperature_tolerance_k"] = (
                float(variant[4:])
            )
        if variant.startswith("enthalpy-"):
            row["effective_solver"].update(
                coupling_temperature_tolerance_k=1e-2,
                coupling_enthalpy_tolerance_w=float(variant[9:]),
            )
        for name in ("simulation_s", "export_s"):
            values = [r[name] for r in plain if name in r]
            if values:
                row[name] = dict(
                    median=median(values),
                    minimum=min(values),
                    maximum=max(values),
                )
        if profiles:
            row["profile_counts"] = work_counts(profiles[0])
            row["profile_solver_evaluations"] = profiles[0].get(
                "profile_solver_evaluations"
            )
        if reference and "trace_sha256" in first:
            row["byte_identical_to_baseline"] = first[
                "trace_sha256"
            ] == reference.get("trace_sha256")
            row["totals_deviation_si"] = {
                k: v - reference["totals_si"][k]
                for k, v in first["totals_si"].items()
                if k in reference.get("totals_si", {})
            }
        rows[variant] = row
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--annual-trajectories",
        nargs=2,
        type=Path,
        metavar=("BASELINE", "OPTIMIZED"),
    )
    args = parser.parse_args()
    records = []
    for path in args.measurements:
        data = json.loads(path.read_text())
        records.extend(data if isinstance(data, list) else [data])
    result = dict(
        input_measurements_sha256={
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in args.measurements
        },
        variants=summarize(records),
    )
    if args.annual_trajectories:
        with (
            np.load(args.annual_trajectories[0]) as a,
            np.load(args.annual_trajectories[1]) as b,
        ):
            if not np.array_equal(a["time_s"], b["time_s"]):
                raise ValueError("Annual native grids differ")
            difference = np.max(
                np.abs(a["temperatures_k"] - b["temperatures_k"]), axis=1
            )
            result["annual_trajectory_max_deviation_k"] = dict(
                zip(a["channels"].tolist(), difference.tolist(), strict=True)
            )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
