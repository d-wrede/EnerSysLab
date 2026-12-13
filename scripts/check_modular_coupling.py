"""Bounded C2d comparison using the existing YAML builder and C2c accounting.

Private weather inputs are reused verbatim; only declared numerical strategy,
external method and the explicitly requested seasonal geometry are varied.
"""

import argparse
import json
from pathlib import Path

import yaml
from compare_solar_tes import digest, measure

from enersyslab.modular_config import load_modular, read_yaml

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--mode", choices=("short", "week", "seasonal"), required=True
    )
    args = parser.parse_args()
    entry_path = args.inputs / "a_75.yaml"
    entry = read_yaml(entry_path)
    plant = read_yaml((entry_path.parent / entry["plant"]).resolve())
    work = args.output.parent / f"{args.mode}_inputs"
    work.mkdir(parents=True, exist_ok=True)
    duration = 604800 if args.mode == "week" else 86400
    if args.mode == "seasonal":
        parameters = plant["components"][plant["layout"]["storage"]][
            "parameters"
        ]
        parameters.update(volume_m3=10000, height_m=10)
    payload = {
        "mode": args.mode,
        "weather": json.loads(
            (args.inputs / "weather_provenance.json").read_text()
        ),
        "file_sha256": {
            str(p.relative_to(ROOT)): digest(p)
            for p in [
                ROOT / "uv.lock",
                Path(__file__).resolve(),
                ROOT / "scripts/compare_solar_tes.py",
                *sorted((ROOT / "src/enersyslab").glob("modular*.py")),
                ROOT / "src/enersyslab/experiments/execution_groups.py",
                ROOT / "src/enersyslab/experiments/interval_pathsim.py",
                ROOT / "src/enersyslab/experiments/external_interval.py",
            ]
        },
        "measurements": [],
    }
    methods = (
        ("explicit-single",)
        if args.mode == "week"
        else ("iterative", "explicit-single")
    )
    for method in methods:
        group = next(
            g for g in plant["execution_groups"] if g["kind"] == "interval"
        )
        group["strategy"] = method
        plant["components"][plant["layout"]["storage"]]["parameters"][
            "solver"
        ] = "explicit" if method == "explicit-single" else "implicit"
        plant_path = (work / f"{method}_plant.yaml").resolve()
        plant_path.write_text(yaml.safe_dump(plant, sort_keys=False))
        scenario = {
            **entry,
            "plant": str(plant_path),
            "controls": str((entry_path.parent / entry["controls"]).resolve()),
        }
        path = work / f"{method}.yaml"
        path.write_text(yaml.safe_dump(scenario, sort_keys=False))
        load_modular(path)
        row = measure(path, duration)
        row["coupling_strategy"] = method
        row["storage_volume_m3"] = plant["components"][
            plant["layout"]["storage"]
        ]["parameters"]["volume_m3"]
        row["metrics"]["load_unmet_kwh"] = (
            row["metrics"]["load_requested_kwh"]
            - row["metrics"]["load_delivered_kwh"]
        )
        if row["failure_context"] is not None:
            row["failure_context"].pop("forcing", None)
        payload["measurements"].append(row)
        args.output.write_text(json.dumps(payload, indent=2) + "\n")
        print(
            method,
            row["failure"],
            row["runtime_s"],
            row["metrics"],
            flush=True,
        )
        if row["failure"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
