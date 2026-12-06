"""Compare fixed and sampled solar pumping with identical 1D plant/weather.

uv run --locked --extra tes-1d python scripts/compare_solar_pump.py
Use --duration-s 10800 for a smoke run; default is one full TRY year.
"""

import argparse
import contextlib
import csv
import json
from pathlib import Path

import yaml

from enersyslab.cli import main as simulate_cli
from enersyslab.config import Controls, load_configuration, read_yaml
from enersyslab.solar import sha256

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCENARIO = (
    ROOT
    / "projects/schloss_tempelhof/scenarios"
    / "try_stratified_solar_pump.yaml"
)


def compare(entry, output, duration, step):
    plant, scenario = load_configuration(entry)
    if not any(
        c.model == "stratified_water_1d" for c in plant.components.values()
    ):
        raise ValueError("Pump comparison requires stratified_water_1d")
    output.mkdir(parents=True, exist_ok=True)
    # Freeze the common physical installation before either run. Only pump
    # ownership changes; nominal flow, storage and weather stay equal.
    plant_path = output / "plant.yaml"
    plant_path.write_text(yaml.safe_dump(plant.model_dump(by_alias=True)))
    controls = Controls.model_validate(read_yaml(Path(scenario.controls)))
    if not any(
        c.model == "solar_pump_hysteresis"
        for c in controls.controllers.values()
    ):
        raise ValueError("Source controls must define solar_pump_hysteresis")
    runs = {}
    for mode in ("fixed", "controlled"):
        directory = output / mode
        directory.mkdir(parents=True, exist_ok=True)
        raw_controls = controls.model_dump()
        if mode == "fixed":
            raw_controls["controllers"] = {
                k: c
                for k, c in raw_controls["controllers"].items()
                if c["model"] != "solar_pump_hysteresis"
            }
        control_path = directory / "controls.yaml"
        control_path.write_text(yaml.safe_dump(raw_controls))
        raw = scenario.model_dump()
        raw.update(
            plant=str(plant_path),
            controls=str(control_path),
            duration_s=duration,
        )
        raw["solver"].update(initial_dt_s=step, max_dt_s=step)
        scenario_path = directory / "scenario.yaml"
        scenario_path.write_text(yaml.safe_dump(raw))
        print(
            f"Running {mode}: {duration:g} s, maximum step {step:g} s",
            flush=True,
        )
        with (
            (directory / "stdout.json").open("w") as stream,
            contextlib.redirect_stdout(stream),
        ):
            status = simulate_cli(
                ["simulate", str(scenario_path), "--output", str(directory)]
            )
        if status:
            raise RuntimeError(f"{mode} failed: see {directory}")
        balance = json.loads((directory / "energy_balance.json").read_text())[
            "ptes"
        ]
        with (directory / "ptes.csv").open() as stream:
            rows = csv.DictReader(stream)
            previous = next(rows)
            on_seconds = 0.0
            for row in rows:
                on_seconds += float(row["dt_s"]) * float(
                    previous["solar_pump_command"]
                )
                previous = row
        with (directory / "solar_pump_switches.csv").open() as stream:
            switches = list(csv.DictReader(stream))
        manifest = json.loads((directory / "manifest.json").read_text())
        runs[mode] = {
            "balance": balance,
            "pump_on_hours": on_seconds / 3600,
            "switch_count": len(switches),
            "solver_statistics": manifest["solver_statistics"],
        }
        print(
            f"Finished {mode}: {on_seconds / 3600:.2f} pump hours", flush=True
        )
    energies = (
        "solar_energy_j",
        "boiler_energy_j",
        "unmet_energy_j",
        "loss_energy_j",
    )
    report = {
        "duration_s": duration,
        "max_step_s": step,
        "plant_sha256": sha256(plant_path),
        "weather_sha256": sha256(scenario.weather.weather_csv),
        "solar_sha256": sha256(scenario.weather.solar_csv),
        "runs": runs,
        "controlled_minus_fixed_j": {
            k: runs["controlled"]["balance"][k] - runs["fixed"]["balance"][k]
            for k in energies
        },
    }
    (output / "comparison.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(f"Comparison written to {output / 'comparison.json'}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, default=DEFAULT_SCENARIO)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "results/solar-pump-annual"
    )
    parser.add_argument("--duration-s", type=float, default=31536000.0)
    parser.add_argument("--step-s", type=float, default=150.0)
    args = parser.parse_args()
    if args.duration_s <= 0 or args.step_s <= 0:
        parser.error("Duration and step must be positive")
    compare(
        args.scenario.resolve(),
        args.output.resolve(),
        args.duration_s,
        args.step_s,
    )
