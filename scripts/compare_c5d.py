"""Repeat the C5 TRY year with physical restarts, at most five times.

Uses the existing C4g runner, native exports and C4f reference mapping. No
controller checkpoint or automatic adjustment of physical parameters is made.
"""

import argparse
import gc
import json
import platform
import subprocess
from importlib.metadata import version
from pathlib import Path

from accept_c4g import ROOT, run, write_json

from enersyslab.modular_config import ModularConfiguration, load_modular
from enersyslab.reference_comparison import compare_reference
from enersyslab.results import iter_trace
from enersyslab.solar import sha256

ENTRY = ROOT / "projects/schloss_tempelhof/scenarios/solar_70_c5.yaml"


def inventory(folder):
    """Read native endpoint changes including every soil cell."""
    columns = [
        "stored_energy_j",
        "ground_stored_energy_j",
        "loss_energy_j",
        *[f"layer_{i}_temperature_k" for i in range(10)],
        *[
            f"ground_layer_{i}_cell_{j}_temperature_k"
            for i in range(10)
            for j in range(10)
        ],
    ]
    rows = iter_trace(folder / "ptes.csv", channels=columns)
    first = next(rows)
    last = first
    for row in rows:
        last = row
    buffer_rows = iter_trace(
        folder / "buffer.csv", channels=["stored_energy_j"]
    )
    buffer_first = next(buffer_rows)["stored_energy_j"]
    buffer_last = buffer_first
    for row in buffer_rows:
        buffer_last = row["stored_energy_j"]
    return dict(
        buffer_change_mwh=(buffer_last - buffer_first) / 3.6e9,
        water_change_mwh=(last[columns[0]] - first[columns[0]]) / 3.6e9,
        ground_change_mwh=(last[columns[1]] - first[columns[1]]) / 3.6e9,
        loss_mwh=last[columns[2]] / 3.6e9,
        water_max_change_k=max(abs(last[k] - first[k]) for k in columns[3:13]),
        ground_max_change_k=max(abs(last[k] - first[k]) for k in columns[13:]),
    )


def provenance(restart):
    """Record input, code and dependency identity."""
    config = load_modular(ENTRY, initial_state_from=restart)
    project = ROOT / "projects/schloss_tempelhof"
    source = config.scenario.sources["thermal"]
    paths = [
        ENTRY,
        restart,
        ROOT / "uv.lock",
        Path(__file__).resolve(),
        ROOT / "scripts/analyze_c5d.py",
        ROOT / "scripts/accept_c4g.py",
        project / "plants/solar_70_c5c.yaml",
        project / "controls/solar_70_c5c.yaml",
        project / "reference_data/solites_solar_70.yaml",
        project / "reference_data/solites_solar_70_c4f_mapping.yaml",
        *map(Path, (source.weather_csv, source.solar_csv, source.demand_csv)),
        Path(source.solar_csv).with_suffix(".metadata.json"),
    ]
    return dict(
        revision=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        branch=subprocess.check_output(
            ["git", "branch", "--show-current"], cwd=ROOT, text=True
        ).strip(),
        dirty_status=subprocess.check_output(
            ["git", "status", "--short"], cwd=ROOT, text=True
        ),
        python=platform.python_version(),
        dependencies={
            name: version(name)
            for name in (
                "enersyslab",
                "numpy",
                "scipy",
                "pathsim",
                "pydantic",
                "PyYAML",
                "thermal-energy-storage-1d",
                "plotly",
            )
        },
        sha256={str(path): sha256(path) for path in paths},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--initial-state-from", type=Path, required=True)
    parser.add_argument("--years", type=int, choices=range(1, 6), default=5)
    parser.add_argument(
        "--resume",
        action="store_true",
        help=("Reuse complete years after resolved-configuration checks"),
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=args.resume)
    (args.output / ".keep").touch()
    restart = args.initial_state_from
    if not (args.output / "provenance.json").exists():
        write_json(args.output / "provenance.json", provenance(restart))
    history = []
    for year in range(1, args.years + 1):
        config = load_modular(ENTRY, initial_state_from=restart)
        folder = args.output / f"year-{year}"
        if folder.exists():
            if not args.resume:
                raise FileExistsError(folder)
            saved = json.loads((folder / "configuration.json").read_text())
            if ModularConfiguration.model_validate(saved) != config:
                raise ValueError(f"Resolved configuration differs: {folder}")
            measurement = json.loads((folder / "measurement.json").read_text())
            if (
                "export_s" not in measurement
                or not (folder / "restart_state.yaml").is_file()
            ):
                raise ValueError(f"Incomplete archive: {folder}")
        else:
            measurement = run(config, folder)
        energies = measurement["summary"]["energies_j"]
        item = inventory(folder)
        item.update(
            year=year,
            initial_restart=str(restart),
            initial_restart_sha256=sha256(restart),
            coverage_percent=100
            * (energies["direct"] + energies["ptes_discharge"])
            / energies["demand"],
            collector_mwh=energies["collector"] / 3.6e9,
            pellet_mwh=energies["pellet"] / 3.6e9,
            integration_s=measurement["integration_s"],
            export_s=measurement["export_s"],
            bytes=sum(
                p.stat().st_size for p in folder.rglob("*") if p.is_file()
            ),
        )
        if history:
            for key in (
                "coverage_percent",
                "loss_mwh",
                "collector_mwh",
                "pellet_mwh",
            ):
                item[f"previous_year_change_{key}"] = (
                    item[key] - history[-1][key]
                )
        item["converged"] = bool(
            abs(item["water_change_mwh"]) < 1
            and abs(item["ground_change_mwh"]) < 1
            and item["water_max_change_k"] < 0.1
            and history
            and abs(item["previous_year_change_coverage_percent"]) < 0.1
        )
        history.append(item)
        write_json(args.output / "spinup.json", history)
        print(json.dumps(item), flush=True)
        restart = folder / "restart_state.yaml"
        del measurement, config
        gc.collect()
        if item["converged"]:
            break
    project = ROOT / "projects/schloss_tempelhof/reference_data"
    compare_reference(
        folder,
        project / "solites_solar_70.yaml",
        mapping=project / "solites_solar_70_c4f_mapping.yaml",
    )


if __name__ == "__main__":
    main()
