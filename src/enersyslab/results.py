"""Portable result metadata; independent of models and simulation engines."""

import csv
import json
from pathlib import Path

import numpy as np
import yaml

from enersyslab.units import convert_document, convert_values, quantity

RESULT_VERSION = "2.0"


def channel_metadata(name):
    """SI suffix conventions also support legacy, unversioned CSV files."""
    if name.endswith("_w_per_m2"):
        return {"unit": "W/m²", "kind": "continuous"}
    if name == "temperature_inversions":
        return {"unit": "1", "kind": "discrete"}
    if name == "solar_operating_state":
        return {"unit": "1", "kind": "discrete", "timing": "interval_end"}
    if name.endswith("_active") and name.startswith(
        (
            "stagnation_",
            "temperature_unreachable_",
            "no_heat_sink_",
            "storage_temperature_",
            "plant_limit_",
            "heat_sink_curtailment_",
            "flow_limit_",
        )
    ):
        return {"unit": "1", "kind": "discrete", "timing": "interval_end"}
    units = (
        ("_volume_m3", "m³", "continuous"),
        ("_fraction", "1", "continuous"),
        ("_deviation_k", "K", "continuous"),
        ("_spread_k", "K", "continuous"),
        ("mode", "1", "discrete"),
        ("starts", "1", "cumulative"),
        ("start_remaining_s", "s", "discrete"),
        ("running_time_s", "s", "cumulative"),
        ("_running_time_s", "s", "cumulative"),
        ("mass_flow_command", "kg/s", "discrete"),
        ("heat_power_command", "W", "discrete"),
        ("_energy_j_per_m2", "J/m²", "cumulative"),
        ("_energy_j", "J", "cumulative"),
        ("_difference_k", "K", "continuous"),
        ("_active", "1", "discrete"),
        ("_limited", "1", "discrete"),
        ("no_heat_sink", "1", "discrete"),
        ("temperature_unreachable", "1", "discrete"),
        ("_temperature_k", "K", "continuous"),
        ("temperature_k", "K", "continuous"),
        ("_power_w", "W", "continuous"),
        ("_kg_per_s", "kg/s", "continuous"),
        ("_command", "1", "discrete"),
    )
    if name.startswith(
        (
            "diagnostic_",
            "direct_",
            "exergy_",
            "stratification_",
            "remaining_",
            "threshold_",
        )
    ) and name.endswith("_energy_j"):
        return {"unit": "J", "kind": "continuous"}
    for suffix, unit, kind in units:
        if name.endswith(suffix):
            return {"unit": unit, "kind": kind}
    return {"unit": "1", "kind": "continuous"}


def signal_metadata(name, declared=None):
    """Normalize legacy declarations without changing result archives."""
    spec = {**channel_metadata(name), **(declared or {})}
    if name.endswith("_w_per_m2") and spec["unit"] == "1":
        spec["unit"] = "W/m²"
    return spec


def ground_metadata(parameters, channels):
    """Describe independent soil chains; legacy traces may lack deep cells."""
    if parameters.get("loss_model") != "transient_ground":
        return None
    n = parameters["layers"]
    cells = parameters["ground"]["layers"]
    thickness = parameters["ground"]["thickness_m"]
    matrix = []
    for i in range(n):
        row = []
        for j in range(cells):
            channel = f"ground_layer_{i}_cell_{j}_temperature_k"
            if channel not in channels:
                channel = (
                    f"ground_near_wall_{i}_temperature_k" if j == 0 else None
                )
            row.append(channel if channel in channels else None)
        matrix.append(row)
    return dict(
        channels=matrix,
        distances_m=[(j + 0.5) * thickness / cells for j in range(cells)],
        heights_m=[
            (n - i - 0.5) * parameters["height_m"] / n for i in range(n)
        ],
        active_chains=[
            not (i == 0 and parameters.get("upper_side_boundary") == "air")
            for i in range(n)
        ],
        bottom_chain=n - 1,
        bottom_chain_role="combined lowest side strip and floor",
        order="top to bottom; cells from water to far field",
    )


def result_metadata(components, channels, *, weather=False):
    metadata = {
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
    for name, result in metadata["results"].items():
        ground = ground_metadata(components[name].parameters, channels[name])
        if ground is not None:
            result["ground"] = ground
    return metadata


def write_trace(path, times, steps, channels, data):
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        fields = [quantity(c) for c in channels]
        writer.writerow(["time_s", "dt_s", *[name for name, _ in fields]])
        values = [
            convert_values(column, unit)
            for column, (_, unit) in zip(data, fields, strict=True)
        ]
        writer.writerows(zip(times, steps, *values, strict=True))


def write_result_json(path, content):
    """Write portable quantities, leaving the in-memory SI document intact."""
    Path(path).write_text(
        json.dumps(convert_document(content), indent=2) + "\n",
        encoding="utf-8",
    )


def write_manifest(directory, manifest):
    """Serialize normalized configuration back to schema 0.2 input units."""
    manifest = convert_document(manifest)
    for section in ("plant", "controls", "scenario"):
        if section in manifest:
            manifest[section]["schema_version"] = "0.2"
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


def read_trace(path):
    """Read legacy SI or display-unit CSV columns into the SI result API."""
    with Path(path).open(newline="", encoding="utf-8") as stream:
        fields = next(csv.reader(stream))
        data = np.loadtxt(stream, delimiter=",", ndmin=2)
    return convert_document(dict(zip(fields, data.T, strict=True)), to_si=True)


def read_result_json(path):
    """Read result JSON into SI; preserve legacy version 1.0 documents."""
    path = Path(path)
    content = json.loads(path.read_text(encoding="utf-8"))
    manifest_path = path.parent / "manifest.json"
    manifest = (
        content
        if path.name == "manifest.json"
        else json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {}
    )
    canonical_modular = content.get("units") == "SI" or (
        path.name == "modular_configuration.json"
        and content.get("scenario", {}).get("schema_version") == "0.1"
    )
    if manifest.get("result_version") == "2.0" and not canonical_modular:
        content = convert_document(content, to_si=True)
        if path.name == "manifest.json":
            for section in ("plant", "controls", "scenario"):
                if section in content:
                    content[section]["schema_version"] = "0.1"
    return content


def iter_trace(path, *, channels=None):
    """Stream selected portable or legacy columns into SI with bounded memory.

    ``channels`` uses SI names. Missing optional columns remain absent; callers
    decide whether they are required. Unit conversion shares the result API.
    """
    with Path(path).open(newline="", encoding="utf-8") as stream:
        reader = csv.reader(stream)
        fields = next(reader, [])
        converted = [quantity(name, display=True) for name in fields]
        names = [name for name, _ in converted]
        if len(set(names)) != len(names):
            raise ValueError(f"Duplicate result columns in {Path(path).name}")
        if not {"time_s", "dt_s"} <= set(names):
            raise ValueError(f"Missing time_s/dt_s in {Path(path).name}")
        selected = [
            (i, name, unit)
            for i, (name, unit) in enumerate(converted)
            if channels is None or name in channels
        ]
        for row in reader:
            if len(row) != len(fields):
                raise ValueError(f"Invalid columns in {Path(path).name}")
            yield {
                name: unit.to_si(float(row[i])) if unit else float(row[i])
                for i, name, unit in selected
            }
