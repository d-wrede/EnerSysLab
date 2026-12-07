"""Reproducible YAML/CLI PTES refinement and mixed-baseline comparison.

uv run --locked --extra tes-1d python scripts/compare_ptes.py
Use --duration-s 31536000 --steps 75 --output results/ptes-annual for a year.
All original native traces remain in their run directories.
"""

import argparse
import contextlib
import csv
import json
from pathlib import Path

import numpy as np
import yaml

from enersyslab.cli import main as simulate_cli
from enersyslab.config import load_configuration

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "projects/schloss_tempelhof"
ENERGIES = [
    "solar_energy_j",
    "boiler_energy_j",
    "unmet_energy_j",
    "delivered_energy_j",
    "loss_energy_j",
    "stored_energy_change_j",
]


def trace(path):
    with path.open() as stream:
        fields = next(csv.reader(stream))
    canonical = [
        "mean_temperature_k"
        if n == "temperature_k"
        else n.replace("_port_temperature_k", "_outlet_temperature_k")
        for n in fields
    ]
    names = ["time_s", "mean_temperature_k"]
    names += [
        n
        for n in (
            "charge_outlet_temperature_k",
            "discharge_outlet_temperature_k",
        )
        if n in canonical
    ]
    data = np.loadtxt(
        path,
        delimiter=",",
        skiprows=1,
        usecols=[canonical.index(n) for n in names],
    )
    return {name: data[:, i] for i, name in enumerate(names)}


def compare(output, duration, steps):
    output.mkdir(parents=True, exist_ok=True)
    results = {}
    for model, scenario_name in (
        ("mixed", "try_mixed_comparison"),
        ("stratified", "try_stratified"),
    ):
        _, scenario = load_configuration(
            PROJECT / f"scenarios/{scenario_name}.yaml"
        )
        for step in steps:
            name = f"{model}-{step:g}s"
            directory = output / name
            directory.mkdir(parents=True, exist_ok=True)
            raw = scenario.model_dump()
            raw["plant"] = str(scenario._source_files[1])
            # This historical storage-model comparison keeps fixed pumping
            # for both models, independently of the operational scenario.
            raw["controls"] = str(PROJECT / "controls_ptes_comparison.yaml")
            raw["duration_s"] = duration
            raw["solver"].update(initial_dt_s=step, max_dt_s=step)
            entry = directory / "scenario.yaml"
            entry.write_text(yaml.safe_dump(raw, sort_keys=False))
            print(f"Running {name}: {duration:g} s", flush=True)
            with (
                (directory / "stdout.json").open("w") as stream,
                contextlib.redirect_stdout(stream),
            ):
                status = simulate_cli(
                    ["simulate", str(entry), "--output", str(directory)]
                )
            if status:
                raise RuntimeError(f"{name} failed: see {directory}")
            balance = json.loads(
                (directory / "energy_balance.json").read_text()
            )["ptes"]
            manifest = json.loads((directory / "manifest.json").read_text())
            results[name] = {
                "balance": balance,
                "solver_statistics": manifest["solver_statistics"],
            }
    # Explicit engineering thresholds, distinct from PathSim LTE and the
    # numerical conservation tolerance. Interpolate only for this comparison.
    tolerances = {
        "port_temperature_k": 0.25,
        "energy_absolute_j": 0.01 * 3.6e9,
        "energy_relative": 0.005,
        "interface_absolute_j": 3.6e6,
        "interface_relative_throughput": 0.005,
    }
    reference_step = min(steps)
    grid = np.append(np.arange(0, duration, reference_step), duration)
    comparisons = {}
    for model in ("mixed", "stratified"):
        reference_name = f"{model}-{reference_step:g}s"
        reference = results[reference_name]["balance"]
        fine = trace(output / reference_name / "ptes.csv")
        for step in steps:
            name = f"{model}-{step:g}s"
            result = results[name]["balance"]
            coarse = trace(output / name / "ptes.csv")
            errors = {
                key: abs(result[key] - reference[key]) for key in ENERGIES
            }
            temperature_errors = {
                key: float(
                    np.max(
                        np.abs(
                            np.interp(grid, coarse["time_s"], coarse[key])
                            - np.interp(grid, fine["time_s"], fine[key])
                        )
                    )
                )
                for key in fine
                if key != "time_s"
            }
            comparisons[name] = {
                "reference": reference_name,
                "energy_absolute_differences_j": errors,
                "maximum_temperature_differences_k": temperature_errors,
                "within_refinement_tolerance": bool(
                    all(
                        errors[k]
                        <= tolerances["energy_absolute_j"]
                        + tolerances["energy_relative"] * abs(reference[k])
                        for k in ENERGIES
                    )
                    and max(temperature_errors.values()) <= 0.25
                ),
            }
    mixed = results[f"mixed-{reference_step:g}s"]["balance"]
    stratified = results[f"stratified-{reference_step:g}s"]["balance"]
    report = {
        "duration_s": duration,
        "steps_s": steps,
        "comparison_grid_s": reference_step,
        "tolerances": tolerances,
        "runs": results,
        "refinement": comparisons,
        "stratified_minus_mixed_j": {
            k: stratified[k] - mixed[k] for k in ENERGIES
        },
    }
    (output / "comparison.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(f"Comparison written to {output / 'comparison.json'}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration-s", type=float, default=259200.0)
    parser.add_argument(
        "--steps", type=float, nargs="+", default=[300, 150, 75]
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "results/ptes-3day"
    )
    args = parser.parse_args()
    if args.duration_s <= 0 or any(s <= 0 for s in args.steps):
        parser.error("Duration and steps must be positive")
    compare(args.output.resolve(), args.duration_s, args.steps)
