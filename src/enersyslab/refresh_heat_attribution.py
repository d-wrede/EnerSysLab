"""Refresh source accounting in saved routed runs without simulation.

Usage: python -m enersyslab.refresh_heat_attribution RUN_DIRECTORY
"""

import argparse
import json
from pathlib import Path

import numpy as np

from enersyslab.heat_origin import ATTRIBUTION
from enersyslab.result_source import load_run
from enersyslab.results import write_result_json


def refresh(directory):
    """Update presentation JSON only; preserve native physical records."""
    directory = Path(directory)
    manifest, _, traces = load_run(directory)
    layouts = manifest.get("plant", {}).get("assemblies", {})
    for name, layout in layouts.items():
        if layout.get("buffer_charge_source") not in ("solar", "pellet"):
            continue
        trace = next(t for t in traces if t.name == layout["storage"])
        prefix = "" if len(layouts) == 1 else f"{name}_"
        path = directory / f"{prefix}routing_summary.json"
        totals = json.loads(path.read_text())
        for source in ("solar", "pellet"):
            key = f"{source}_network"
            totals.setdefault(f"pooled_{key}", totals.get(key))
            totals[key] = (
                float(trace.data[f"routing_{key}_energy_j"][-1]) / 3.6e9
            )
        totals.pop("unknown_network", None)
        totals.pop("non_boiler_network", None)
        totals["origin_accounting"] = ATTRIBUTION
        totals["solar_thermal_demand_coverage_percent"] = (
            100 * totals["solar_network"] / totals["demand"]
            if totals["demand"]
            else None
        )
        for role, key in (("storage", "ptes"), ("buffer", "buffer")):
            store = next(t for t in traces if t.name == layout[role])
            inventory = store.data["stored_energy_j"]
            totals[f"{key}_inventory_change"] = (
                float(inventory[-1] - inventory[0]) / 3.6e9
            )
        write_result_json(path, totals)
        path = directory / f"{prefix}calendar_energy_report.json"
        report = json.loads(path.read_text())
        for period in [report["annual"], *report["months"]]:
            for role, key in (("storage", "ptes"), ("buffer", "buffer")):
                store = next(t for t in traces if t.name == layout[role])
                inventory = np.interp(
                    [period["start_s"], period["end_s"]],
                    store.times,
                    store.data["stored_energy_j"],
                )
                period[f"{key}_inventory_change_mwh"] = (
                    float(inventory[1] - inventory[0]) / 3.6e9
                )
            for source in ("solar", "pellet"):
                channel = f"routing_{source}_network_energy_j"
                values = np.interp(
                    [period["start_s"], period["end_s"]],
                    trace.times,
                    trace.data[channel],
                )
                period[f"routing_{source}_network_mwh"] = (
                    float(values[1] - values[0]) / 3.6e9
                )
            period["solar_thermal_demand_coverage_percent"] = (
                100
                * period["routing_solar_network_mwh"]
                / period["demand_mwh"]
                if period["demand_mwh"]
                else None
            )
        report["source_attribution"] = ATTRIBUTION
        write_result_json(path, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    refresh(parser.parse_args().directory)
