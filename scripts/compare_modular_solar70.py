"""Compare existing Solar-70 archives without executing another annual run.

Example: uv run --locked python scripts/compare_modular_solar70.py \
    /tmp/c3d/legacy-annual /tmp/c3d/modular-annual \
    --output /tmp/solar70-comparison.json

The modular plant-1 archive in this baseline stores SI even though its outer
result_version is 2.0. Legacy CSVs declare engineering units in headers.
Non-boiler network heat includes initial inventory, without an origin tracer.
"""

import argparse
import calendar
import csv
import json
from pathlib import Path

import numpy as np

MWH_J = 3.6e9
ROUTING = {
    "collector": ("new_collector",),
    "solar": (
        "existing_direct",
        "new_direct",
        "existing_charge",
        "new_charge",
    ),
    "direct": ("existing_direct", "new_direct"),
    "buffer_charge": ("existing_charge",),
    "ptes_charge": ("new_charge",),
    "buffer_discharge": ("buffer_discharge",),
    "ptes_discharge": ("ptes_discharge",),
    "pellet": ("pellet",),
    "demand": ("demand",),
    "delivered": ("delivered",),
    "unmet": ("unmet",),
    "pipe_loss": ("solar_supply_pipe_loss", "solar_return_pipe_loss"),
}


def modular_records(path):
    """Stream accepted rows, retaining bounded JSON parsing memory."""
    decoder = json.JSONDecoder()
    with path.open() as stream:
        buffer = ""
        marker = '"intervals":'
        while marker not in buffer:
            chunk = stream.read(65536)
            if not chunk:
                raise ValueError("Missing modular intervals")
            buffer += chunk
        _, buffer = buffer.split(marker, 1)
        buffer = buffer.lstrip()
        if not buffer.startswith("["):
            raise ValueError("Expected an interval array")
        buffer = buffer[1:]
        while True:
            buffer = buffer.lstrip(" \r\n\t,")
            if buffer.startswith("]"):
                return
            try:
                record, end = decoder.raw_decode(buffer)
            except json.JSONDecodeError:
                chunk = stream.read(65536)
                if not chunk:
                    raise ValueError("Incomplete modular archive") from None
                buffer += chunk
                continue
            buffer = buffer[end:]
            yield record


def modular_summary(path):
    """Read the bounded plant-1 summary before its potentially large rows."""
    with path.open() as stream:
        prefix = ""
        while '"intervals":' not in prefix:
            chunk = stream.read(65536)
            if not chunk:
                raise ValueError("Missing modular intervals")
            prefix += chunk
    prefix = prefix.split('"intervals":', 1)[0]
    result = json.loads(prefix + '"intervals": []}}}')
    summary = result["assemblies"]["thermal"]
    if summary["units"] != "SI":
        raise ValueError("Expected the original SI plant-1 archive")
    return result


def check_archive_basis(legacy, modular):
    """Reject archives with different physical or forcing assumptions."""
    from enersyslab.config import (
        Controls,
        Plant,
        StratifiedInputs,
        StratifiedState,
    )
    from enersyslab.units import convert_document

    manifest = json.loads((legacy / "manifest.json").read_text())
    config = json.loads((modular / "modular_configuration.json").read_text())
    old_plant = Plant.model_validate(manifest["plant"]).model_dump()
    old_controls = Controls.model_validate(manifest["controls"]).model_dump()
    old = convert_document(manifest["scenario"], to_si=True)
    new = config["scenario"]
    checks = dict(
        components=old_plant["components"] == config["plant"]["components"],
        media=old_plant["media"] == config["plant"]["media"],
        controls=old_controls == config["controls"]["assemblies"]["thermal"],
        duration=old["duration_s"] == new["duration_s"],
        maximum_step=old["solver"]["max_dt_s"] == new["max_dt_s"],
        initial_state=all(
            StratifiedState.model_validate(old["initial_state"][n])
            == StratifiedState.model_validate(new["initial_state"][n])
            for n in ("ptes", "buffer")
        ),
        boundaries=all(
            StratifiedInputs.model_validate(old["inputs"][n])
            == StratifiedInputs.model_validate(new["storage_inputs"][n])
            for n in ("ptes", "buffer")
        ),
        forcing_offset=new["sources"]["thermal"]["time_offset_s"] == 0,
        boilers_initially_off=all(
            new["initial_state"][n] == dict(mode=0, start_remaining_s=0)
            for n in ("boiler", "boiler_2")
        ),
    )
    # Provenance follows the interval array. Its bounded tail can be read
    # without loading the complete annual result into memory.
    path = modular / "modular_result.json"
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 8192))
        tail = stream.read().decode()
    provenance = json.JSONDecoder().raw_decode(
        tail.rsplit('"provenance":', 1)[1].lstrip()
    )[0]
    for key in ("weather_csv", "solar_csv", "demand_csv"):
        old_path = (
            old["demand_csv"] if key == "demand_csv" else old["weather"][key]
        )
        hashes = [
            digest
            for name, digest in manifest["hashes"].items()
            if Path(name).resolve() == Path(old_path).resolve()
        ]
        checks[key] = hashes == [provenance[key]["sha256"]]
    if not all(checks.values()):
        raise ValueError(f"Incomparable archive basis: {checks}")
    return checks


def month_edges():
    return np.cumsum(
        [0, *[calendar.monthrange(2001, m)[1] * 86400 for m in range(1, 13)]]
    )


def summarize_modular(directory):
    archive = modular_summary(directory / "modular_result.json")
    summary = archive["assemblies"]["thermal"]
    totals, months, samples = {}, [], {}
    edges, month = month_edges(), 0
    monthly = {}
    initial_time, count = 0.0, 0
    maximum_station_error_w = maximum_mass_error_kg_per_s = 0.0
    ranges = {n: [float("inf"), -float("inf")] for n in ("ptes", "buffer")}
    for row in modular_records(directory / "modular_result.json"):
        t, dt = row["time_s"], row["dt_s"]
        if abs(t - initial_time - dt) > 1e-7 or not 0 < dt <= 75 + 1e-7:
            raise ValueError("Invalid accepted interval timing")
        initial_time, count = t, count + 1
        network, routing = row["network"], row["routing"]
        increments = {
            name: dt * sum(routing[k] for k in keys)
            for name, keys in ROUTING.items()
        }
        for name, store in row["storages"].items():
            increments[name + "_loss"] = store["loss_energy_j"]
            temperatures = np.asarray(store["temperatures_k"])
            if not np.all(np.isfinite(temperatures)) or np.any(
                (temperatures < 273.15) | (temperatures > 373.15)
            ):
                raise ValueError("Invalid water temperature")
            ranges[name][0] = min(ranges[name][0], float(min(temperatures)))
            ranges[name][1] = max(ranges[name][1], float(max(temperatures)))
            error = abs(
                store["net_mass_flow_kg_per_s"]
                - store["charge_mass_flow_kg_per_s"]
                + store["discharge_mass_flow_kg_per_s"]
            )
            maximum_mass_error_kg_per_s = max(
                maximum_mass_error_kg_per_s, error
            )
        station_error = abs(
            network["mass_flow_kg_per_s"]
            * 4180
            * (
                network["supply_temperature_k"]
                - network["return_temperature_k"]
            )
            - network["delivered_power_w"]
        )
        maximum_station_error_w = max(maximum_station_error_w, station_error)
        if station_error > 1e-5 or maximum_mass_error_kg_per_s > 1e-10:
            raise ValueError("Independent station/mass gate failed")
        for boiler in row["boilers"].values():
            if boiler["mode"] not in (0, 1, 2):
                raise ValueError("Invalid boiler mode")
            if boiler["mode"] != 2 and boiler["heat_power_w"] > 0:
                # A starting interval may cross into running, whose endpoint
                # is then mode 2. An off endpoint must carry no useful heat.
                raise ValueError("Heat from an inactive boiler")
        for key, value in increments.items():
            totals[key] = totals.get(key, 0) + value
            # Monthly boundaries coincide with the hourly event grid.
            if t - dt < edges[month] - 1e-7 or t > edges[month + 1] + 1e-7:
                raise ValueError("Interval crosses a calendar boundary")
            monthly[key] = monthly.get(key, 0) + value
        if abs(t - edges[month + 1]) < 1e-7:
            months.append({k: v / MWH_J for k, v in monthly.items()})
            monthly, month = {}, month + 1
        if abs(t % 86400 - 43200) < 1e-7:
            samples[str(t)] = dict(
                supply_k=network["supply_temperature_k"],
                return_k=network["return_temperature_k"],
                ptes_k=row["storages"]["ptes"]["temperatures_k"],
                buffer_k=row["storages"]["buffer"]["temperatures_k"],
                modes=[b["mode"] for b in row["boilers"].values()],
            )
        last = row
    for name in ROUTING:
        if abs(totals[name] - summary["energies_j"][name]) > (
            1e-3 + 1e-8 * abs(totals[name])
        ):
            raise ValueError("Streamed energy differs from archive summary")
    totals["fuel"] = sum(b["fuel_energy_j"] for b in last["boilers"].values())
    totals["starts"] = sum(b["starts"] for b in last["boilers"].values())
    totals["startup_loss"] = sum(
        b["start_loss_energy_j"] for b in last["boilers"].values()
    )
    ptes = summary["storages"]["ptes"]
    for key, channel in (
        ("ground_transfer", "ground_transfer_energy_j"),
        ("ground_inventory_change", "ground_stored_energy_j"),
        ("ground_far", "ground_far_energy_j"),
        ("air_loss", "air_loss_energy_j"),
    ):
        totals[key] = ptes[channel]
    for name in ("ptes", "buffer"):
        store = summary["storages"][name]
        totals[name + "_inventory_change"] = (
            store["final_energy_j"] - store["initial_energy_j"]
        )
    return dict(
        annual={k: v / MWH_J for k, v in totals.items() if k != "starts"},
        starts=totals["starts"],
        months=months,
        samples=samples,
        intervals=count,
        final_time_s=initial_time,
        water_temperature_ranges_k=ranges,
        state_summary=summary["storages"],
        balances=summary["balances"],
        rejected_attempts=archive["rejected_attempts"],
        interval_evaluations=summary["evaluations"],
        active_set_retries=summary["active_set_retries"],
        interface_absolute_j=summary["interface_absolute_j"],
        circuit_interface_absolute_j=summary["circuit_interface_absolute_j"],
        maximum_station_error_w=maximum_station_error_w,
        maximum_mass_error_kg_per_s=maximum_mass_error_kg_per_s,
    )


def summarize_legacy(directory):
    months, samples = [], {}
    initial = None
    edges, month, previous = month_edges(), 0, {}
    with (directory / "ptes.csv").open() as stream:
        for row in csv.DictReader(stream):
            t = float(row["time_s"])
            if initial is None:
                initial = row.copy()
            totals = {
                name: sum(float(row[f"routing_{k}_energy_kwh"]) for k in keys)
                / 1000
                for name, keys in ROUTING.items()
            }
            for name in ("buffer", "ptes"):
                totals[name + "_loss"] = (
                    float(row[f"routing_{name}_loss_energy_kwh"]) / 1000
                )
            if month < 12 and abs(t - edges[month + 1]) < 1e-7:
                months.append(
                    {k: v - previous.get(k, 0) for k, v in totals.items()}
                )
                previous, month = totals.copy(), month + 1
            if abs(t % 86400 - 43200) < 1e-7:
                samples[str(t)] = dict(
                    supply_k=float(row["network_supply_temperature_deg_c"])
                    + 273.15,
                    return_k=float(row["network_return_temperature_deg_c"])
                    + 273.15,
                    ptes_k=[
                        float(row[f"layer_{i}_temperature_deg_c"]) + 273.15
                        for i in range(10)
                    ],
                    buffer_k=[
                        float(row[f"buffer_layer_{i}_temperature_deg_c"])
                        + 273.15
                        for i in range(5)
                    ],
                    modes=[
                        int(float(row[f"{n}_mode"]))
                        for n in ("boiler", "boiler_2")
                    ],
                )
    totals["fuel"] = sum(
        float(row[f"{n}_fuel_energy_kwh"]) / 1000
        for n in ("boiler", "boiler_2")
    )
    totals["startup_loss"] = sum(
        float(row[f"{n}_start_loss_energy_kwh"]) / 1000
        for n in ("boiler", "boiler_2")
    )
    for key, channel in (
        ("ground_transfer", "ground_transfer_energy_kwh"),
        ("ground_inventory_change", "ground_stored_energy_kwh"),
        ("ground_far", "ground_far_energy_kwh"),
        ("air_loss", "air_loss_energy_kwh"),
    ):
        totals[key] = float(row[channel]) / 1000
    for name, channel in (
        ("ptes", "stored_energy_kwh"),
        ("buffer", "buffer_stored_energy_kwh"),
    ):
        totals[name + "_inventory_change"] = (
            float(row[channel]) - float(initial[channel])
        ) / 1000
    return dict(
        annual=totals,
        starts=sum(
            int(float(row[f"{n}_starts"])) for n in ("boiler", "boiler_2")
        ),
        months=months,
        samples=samples,
        final_time_s=t,
        initial_state={
            name: float(value)
            for name, value in initial.items()
            if "stored_energy" in name or "layer_" in name
        },
        final_state={
            name: float(value)
            for name, value in row.items()
            if "stored_energy" in name or "layer_" in name
        },
        balances=json.loads((directory / "energy_balance.json").read_text()),
        routing_summary=json.loads(
            (directory / "routing_summary.json").read_text()
        ),
    )


def compare(old, new):
    if old["final_time_s"] != new["final_time_s"]:
        raise ValueError("Cannot compare different simulation durations")
    for values in (old, new):
        e = values["annual"]
        e["non_boiler_network"] = e["delivered"] - e["pellet"]
        values["coverage_percent"] = (
            100 * e["non_boiler_network"] / e["demand"]
        )
    result = {}
    for k in old["annual"]:
        a, b = old["annual"][k], new["annual"][k]
        result[k] = dict(
            legacy_mwh=a,
            modular_mwh=b,
            difference_mwh=b - a,
            difference_percent=100 * (b - a) / abs(a) if a else None,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("legacy", type=Path)
    parser.add_argument("modular", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    checks = check_archive_basis(args.legacy, args.modular)
    old, new = summarize_legacy(args.legacy), summarize_modular(args.modular)
    result = dict(
        basis=checks, comparison=compare(old, new), legacy=old, modular=new
    )
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["comparison"], indent=2))


if __name__ == "__main__":
    main()
