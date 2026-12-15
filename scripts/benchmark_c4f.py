"""Bounded C4f integration windows using the existing seasonal selections.

Prepare --windows with benchmark_modular_seasons.py prepare. Each run is an
independent initial-value problem. No physical input is tuned.
"""

import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import yaml
from benchmark_modular_seasons import SEASONS, numerical_diagnostics

from enersyslab.modular_config import load_modular
from enersyslab.modular_runtime import build_modular
from enersyslab.numerical_comparison import work_counters
from enersyslab.solar import sha256

SELECTIONS = dict(SEASONS, december=334)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dt-s", type=float, choices=(75, 300), default=300)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument(
        "--seasons",
        nargs="+",
        choices=SELECTIONS,
        default=["winter", "spring", "summer"],
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    project = root / "projects/schloss_tempelhof"
    entry = (
        root
        / "tests/fixtures/tempelhof_legacy/scenarios"
        / "modular_solar_70_engineering.yaml"
        if args.baseline
        else project / "scenarios/solar_70_reference.yaml"
    )
    metadata = json.loads(args.windows.read_text())
    windows = metadata["windows"]
    records = {}
    for season in args.seasons:
        basis = windows.get(season, windows["winter"])
        if season == "december":
            basis = dict(basis, offset_s=SELECTIONS[season] * 86400)
        if basis["offset_s"] != SELECTIONS[season] * 86400:
            raise ValueError(
                "Season offset differs from established selection"
            )
        data = load_modular(entry).model_dump()
        scenario = data["scenario"]
        for field in ("weather_csv", "demand_csv"):
            if (
                sha256(scenario["sources"]["thermal"][field])
                not in metadata["hashes"].values()
            ):
                raise ValueError(f"Window forcing differs: {field}")
        scenario.update(duration_s=86400, max_dt_s=args.dt_s)
        scenario["sources"]["thermal"]["time_offset_s"] = basis["offset_s"]
        scenario["initial_state"]["ptes"] = basis["initial_state"]["ptes"]
        scenario["initial_state"]["buffer"] = dict(
            temperature_k=float(
                np.mean(basis["initial_state"]["buffer"]["temperatures_k"])
            )
        )
        scenario["initial_state"].update(basis["boilers"])
        folder = args.output / season
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("plant", "controls"):
            (folder / f"{name}.yaml").write_text(yaml.safe_dump(data[name]))
        (folder / "scenario.yaml").write_text(
            yaml.safe_dump(
                dict(
                    modular_version="plant-1",
                    plant="plant.yaml",
                    controls="controls.yaml",
                    scenario=scenario,
                )
            )
        )
        start = perf_counter()
        runtime = build_modular(load_modular(folder / "scenario.yaml"))
        built = perf_counter()
        result = runtime.run()
        finished = perf_counter()
        block = runtime.assemblies["thermal"].view.coordinator
        records[season] = dict(
            initialization=(
                "Legacy seasonal water/soil and boiler state; "
                "pooled initial origins unknown; fresh cascade memory."
            ),
            windows_sha256=sha256(args.windows),
            max_dt_s=args.dt_s,
            offset_s=basis["offset_s"],
            december_initialization="winter inventory; independent cold start"
            if season == "december"
            else None,
            assembly_s=built - start,
            integration_s=finished - built,
            work=work_counters(runtime),
            diagnostics=numerical_diagnostics(block),
            pump_limited_s=sum(
                row["dt_s"]
                for row in block.rows
                if row["routing"].get("network_pump_limited", 0)
            ),
            maximum_supply_deficit_k=max(
                row["network"]["supply_deficit_temperature_k"]
                for row in block.rows
            ),
            maximum_requested_network_flow_kg_per_s=max(
                row["routing"].get(
                    "network_requested_mass_flow_kg_per_s",
                    row["network"]["mass_flow_kg_per_s"],
                )
                for row in block.rows
            ),
            energies_mwh={k: v / 3.6e9 for k, v in block.energies.items()},
            boilers={
                n: vars(state)
                for n, state in zip(
                    block.assembly.layout.boilers, block.states, strict=True
                )
            },
            balances=result["assemblies"]["thermal"]["balances"],
        )
        runtime.export(folder / "results")
        print(
            f"{season}: {finished - built:.3f} s, "
            f"unmet {block.energies['unmet'] / 3.6e6:.3f} kWh",
            flush=True,
        )
    (args.output / "summary.json").write_text(
        json.dumps(records, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
