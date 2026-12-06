"""Portable result metadata; independent of models and simulation engines."""

import csv
import json
from pathlib import Path

import yaml

RESULT_VERSION = "1.0"


def channel_metadata(name):
    """SI suffix conventions also support legacy, unversioned CSV files."""
    units = (
        ("_running_time_s", "s", "cumulative"),
        ("mass_flow_command", "kg/s", "discrete"),
        ("heat_power_command", "W", "discrete"),
        ("_energy_j_per_m2", "J/m²", "cumulative"),
        ("_energy_j", "J", "cumulative"),
        ("_temperature_k", "K", "continuous"),
        ("temperature_k", "K", "continuous"),
        ("_power_w", "W", "continuous"),
        ("_kg_per_s", "kg/s", "continuous"),
        ("_command", "1", "discrete"),
    )
    for suffix, unit, kind in units:
        if name.endswith(suffix):
            return {"unit": unit, "kind": kind}
    return {"unit": "1", "kind": "continuous"}


def result_metadata(components, channels, *, weather=False):
    return {
        "result_version": RESULT_VERSION,
        "time_reference": {
            "unit": "s",
            "origin": (
                "January 1 00:00 MEZ of an abstract 365-day year"
                if weather
                else "scenario start"
            ),
            "utc_offset": "+01:00" if weather else None,
            "daylight_saving": False,
            "sampling": "native accepted steps; initial time_s=dt_s=0",
            "dt_s": "accepted interval ending at time_s",
            "energy_differences": "mean power over (previous time_s, time_s]",
        },
        "results": {
            name: {
                "file": f"{name}.csv",
                "model": components[name].model,
                "channels": {c: channel_metadata(c) for c in names},
            }
            for name, names in channels.items()
        },
    }


def write_trace(path, times, steps, channels, data):
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["time_s", "dt_s", *channels])
        writer.writerows(zip(times, steps, *data, strict=True))


def write_manifest(directory, manifest):
    (Path(directory) / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


def ground_energy_balance(values):
    """Signed water-to-soil heat = soil inventory increase + far-field loss."""
    if "ground_stored_energy_j" not in values:
        return None
    stored, transfer, far = (
        values[name]
        for name in (
            "ground_stored_energy_j",
            "ground_transfer_energy_j",
            "ground_far_energy_j",
        )
    )
    residual = float(stored - transfer + far)
    tolerance = 1e-3 + 1e-8 * max(abs(stored), abs(transfer), abs(far))
    return dict(
        residual_j=residual,
        tolerance_j=float(tolerance),
        within_tolerance=bool(abs(residual) <= tolerance),
    )


def write_restart_state(directory, states):
    """Reuse physical state while restarting clocks, forcing and counters."""
    (Path(directory) / "restart_state.yaml").write_text(
        yaml.safe_dump(
            {"schema_version": "0.2", "initial_state": states},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
