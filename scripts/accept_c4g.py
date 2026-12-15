"""Run the C4g year and paired daily probes without changing plant physics.

Large exports and daily physical/controller snapshots remain below --output.
Only accepted midnight states are sampled; trial code is untouched.
"""

import argparse
import copy
import json
import platform
import subprocess
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from benchmark_modular_seasons import numerical_diagnostics

from enersyslab.buffer_cascade import BufferCascadeState
from enersyslab.modular_config import ModularConfiguration, load_modular
from enersyslab.modular_results import export_routed
from enersyslab.modular_runtime import build_modular
from enersyslab.numerical_comparison import work_counters
from enersyslab.reference_comparison import compare_reference
from enersyslab.results import iter_trace
from enersyslab.routing_supervisor import RoutingState
from enersyslab.solar import sha256
from enersyslab.substation import substation

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "projects/schloss_tempelhof/scenarios/solar_70_reference.yaml"


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def snapshot(block):
    """Record SI physical state and controller memory without counters."""
    ptes, buffer = block.external.members
    return dict(
        offset_s=float(block.time_s),
        initial_state=dict(
            ptes=dict(
                temperatures_k=(ptes.state.temperatures + 273.15).tolist(),
                ground_temperatures_k=(
                    ptes.state.loss_state[1:, :-1] + 273.15
                ).tolist(),
            ),
            buffer=dict(temperature_k=buffer.state.T_top + 273.15),
            **{
                name: dict(
                    mode=int(state.mode),
                    start_remaining_s=float(state.start_remaining_s),
                )
                for name, state in zip(
                    block.assembly.layout.boilers, block.states, strict=True
                )
            },
        ),
        routing_state=asdict(block.routing_state),
    )


def restore_routing(saved):
    data = dict(saved)
    cascade = dict(data.pop("cascade_state"))
    for key in ("on_age_s", "off_age_s"):
        cascade[key] = tuple(cascade[key])
    return RoutingState(**data, cascade_state=BufferCascadeState(**cascade))


def diagnostics(block):
    """Keep disjoint shortage signatures separate from causal assertions."""
    signatures = {}
    for row in block.rows:
        network = row["network"]
        if network["unmet_power_w"] <= 1e-6:
            continue
        flags = []
        if any(s["mode"] == 1 for s in row["boilers"].values()):
            flags.append("startup")
        if row["routing"].get("network_pump_limited", 0):
            flags.append("pump_clipped")
        if network["supply_deficit_temperature_k"] > 1e-6:
            flags.append("cold_supply")
        key = "+".join(flags) or "other"
        item = signatures.setdefault(key, dict(energy_kwh=0.0, hours=0.0))
        item["energy_kwh"] += network["unmet_power_w"] * row["dt_s"] / 3.6e6
        item["hours"] += row["dt_s"] / 3600
    return dict(
        **numerical_diagnostics(block),
        shortage_signatures=signatures,
        maximum_supply_deficit_k=max(
            row["network"]["supply_deficit_temperature_k"]
            for row in block.rows
        ),
        pump_clipped_hours=sum(
            row["dt_s"]
            for row in block.rows
            if row["routing"].get("network_pump_limited", 0)
        )
        / 3600,
    )


def run(config, folder, *, initial=None, daily=False):
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "configuration.json", config.model_dump())
    start = perf_counter()
    runtime = build_modular(config)
    runtime.simulation.capture_audits = False
    block = runtime.assemblies["thermal"].view.coordinator
    reset, install = block.reset, block.install_sample
    snapshots = {}

    def reset_with_memory():
        reset()
        if initial is not None:
            block.routing_state = restore_routing(initial["routing_state"])
        if daily:
            snapshots["0"] = snapshot(block)

    def install_and_observe(ready):
        install(ready)
        if daily and block.time_s > 0 and block.time_s % 86400 == 0:
            day = int(block.time_s / 86400)
            snapshots[str(day)] = snapshot(block)
            if day % 30 == 0:
                print(f"Accepted day {day}", flush=True)

    built = perf_counter()
    with (
        patch.object(block, "reset", reset_with_memory),
        patch.object(block, "install_sample", install_and_observe),
    ):
        result = runtime.run()
    finished = perf_counter()
    summary = {
        key: value
        for key, value in result["assemblies"]["thermal"].items()
        if key != "intervals"
    }
    measurement = dict(
        assembly_s=built - start,
        integration_s=finished - built,
        work=work_counters(runtime),
        numerical_settings=runtime.numerical_settings(),
        rejected_attempts=result["rejected_attempts"],
        diagnostics=diagnostics(block),
        summary=summary,
    )
    if daily:
        write_json(folder / "daily_snapshots.json", snapshots)
        # Select the actual hottest midnight, without changing its inventory.
        eligible = {k: v for k, v in snapshots.items() if int(k) < 365}
        measurement["hottest_midnight_day"] = int(
            max(
                eligible,
                key=lambda k: max(
                    eligible[k]["initial_state"]["ptes"]["temperatures_k"]
                ),
            )
        )
    write_json(folder / "measurement.json", measurement)
    export_start = perf_counter()
    export_routed(runtime, result, folder)
    measurement["export_s"] = perf_counter() - export_start
    write_json(folder / "measurement.json", measurement)
    print(
        f"{folder.name}: integration {measurement['integration_s']:.3f}s, "
        f"export {measurement['export_s']:.3f}s",
        flush=True,
    )
    return measurement


def analyze_shortages(folder):
    """Classify startup intervals using both endpoint and preceding state."""
    config = ModularConfiguration.model_validate(
        json.loads((folder / "configuration.json").read_text())
    )
    station = substation(config.plant.components["consumers"])
    traces = [
        iter_trace(
            folder / f"{name}.csv", channels=["time_s", "dt_s", *channels]
        )
        for name, channels in (
            (
                "consumers",
                [
                    "unmet_power_w",
                    "demand_power_w",
                    "mass_flow_kg_per_s",
                    "supply_temperature_k",
                ],
            ),
            ("boiler", ["mode", "start_remaining_s", "heat_power_w"]),
            ("boiler_2", ["mode", "start_remaining_s", "heat_power_w"]),
            ("buffer", ["mean_temperature_k"]),
        )
    ]
    previous_remaining = (0.0, 0.0)
    previous_buffer = None
    signatures, events = {}, []
    for network, lead, follower, buffer in zip(*traces, strict=True):
        states = lead, follower
        starting = any(
            state["mode"] == 1 or previous > 0
            for state, previous in zip(states, previous_remaining, strict=True)
        )
        previous_remaining = tuple(s["start_remaining_s"] for s in states)
        if network["dt_s"] and network["unmet_power_w"] > 1e-6:
            delivered_at_60 = station.evaluate(
                333.15,
                network["mass_flow_kg_per_s"],
                4180,
                network["demand_power_w"],
            )
            key = "startup_interval" if starting else "no_startup"
            item = signatures.setdefault(
                key, dict(energy_kwh=0.0, hours=0.0, intervals=0)
            )
            item["energy_kwh"] += (
                network["unmet_power_w"] * network["dt_s"] / 3.6e6
            )
            item["hours"] += network["dt_s"] / 3600
            item["intervals"] += 1
            events.append(
                dict(
                    time_s=network["time_s"],
                    unmet_power_w=network["unmet_power_w"],
                    dt_s=network["dt_s"],
                    starting=starting,
                    buffer_start_temperature_k=previous_buffer,
                    supply_temperature_k=network["supply_temperature_k"],
                    boiler_water_powers_w=[s["heat_power_w"] for s in states],
                    hydraulic_unmet_at_60_w=delivered_at_60[2],
                )
            )
        previous_buffer = buffer["mean_temperature_k"]
    return dict(signatures=signatures, intervals=events)


def analyze(output):
    """Reuse C4e and compare native common endpoints without interpolation."""
    project = ROOT / "projects/schloss_tempelhof/reference_data"
    compare_reference(
        output / "annual",
        project / "solites_solar_70.yaml",
        mapping=project / "solites_solar_70_c4f_mapping.yaml",
    )
    windows = {}
    for name in ("winter", "spring", "summer", "hot", "limit"):
        coarse, fine = (output / f"{name}-{dt}" for dt in (300, 75))
        measurements = [
            json.loads((p / "measurement.json").read_text())
            for p in (coarse, fine)
        ]
        temperatures = {}
        for store, layers in (("ptes", 10), ("buffer", 1)):
            channels = [f"layer_{i}_temperature_k" for i in range(layers)]
            reference = {
                r["time_s"]: r
                for r in iter_trace(
                    fine / f"{store}.csv", channels=["time_s", *channels]
                )
            }
            temperatures[store] = max(
                abs(row[k] - reference[row["time_s"]][k])
                for row in iter_trace(
                    coarse / f"{store}.csv", channels=["time_s", *channels]
                )
                for k in channels
            )
        windows[name] = dict(
            max_common_endpoint_temperature_difference_k=temperatures,
            energy_difference_kwh={
                k: (value - measurements[1]["summary"]["energies_j"][k])
                / 3.6e6
                for k, value in measurements[0]["summary"][
                    "energies_j"
                ].items()
            },
            coarse=measurements[0],
            fine=measurements[1],
        )
    write_json(
        output / "analysis.json",
        dict(
            shortage=analyze_shortages(output / "annual"),
            windows=windows,
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("annual", "windows", "analyze"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--seasons",
        nargs="+",
        choices=("winter", "spring", "summer", "hot", "limit"),
        default=["winter", "spring", "summer", "hot", "limit"],
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.mode == "analyze":
        analyze(args.output)
        return
    config = load_modular(ENTRY)
    if args.mode == "annual":
        provenance = dict(
            git_commit=subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
            ).strip(),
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
            sha256={
                str(path.relative_to(ROOT))
                if path.is_relative_to(ROOT)
                else str(path): sha256(path)
                for path in (
                    ENTRY,
                    ROOT
                    / "projects/schloss_tempelhof/plants"
                    / "solar_70_reference.yaml",
                    ROOT
                    / "projects/schloss_tempelhof/controls"
                    / "solar_70_reference.yaml",
                    ROOT / "uv.lock",
                    Path(__file__).resolve(),
                    *map(
                        Path,
                        (
                            config.scenario.sources["thermal"].weather_csv,
                            config.scenario.sources["thermal"].solar_csv,
                            config.scenario.sources["thermal"].demand_csv,
                        ),
                    ),
                )
            },
        )
        write_json(args.output / "provenance.json", provenance)
        run(config, args.output / "annual", daily=True)
    else:
        annual = args.output / "annual"
        snapshots = json.loads((annual / "daily_snapshots.json").read_text())
        hot = json.loads((annual / "measurement.json").read_text())[
            "hottest_midnight_day"
        ]
        # Include the charging day leading up to the hottest midnight.
        hot = max(0, hot - 1)
        for name, day in dict(
            winter=0, spring=99, summer=181, hot=hot, limit=hot
        ).items():
            if name not in args.seasons:
                continue
            initial = copy.deepcopy(snapshots[str(day)])
            if name == "limit":
                # Explicit synthetic boundary probe, not an annual restart.
                water = initial["initial_state"]["ptes"]["temperatures_k"]
                shift = 273.15 + 89.5 - max(water)
                initial["initial_state"]["ptes"]["temperatures_k"] = [
                    value + shift for value in water
                ]
            write_json(args.output / f"{name}-initial.json", initial)
            for dt in (300, 75):
                data = config.model_dump()
                data["scenario"].update(
                    duration_s=86400,
                    max_dt_s=dt,
                    numerical_profile="engineering"
                    if dt == 300
                    else "detailed",
                    initial_state=initial["initial_state"],
                )
                data["scenario"]["sources"]["thermal"]["time_offset_s"] = (
                    day * 86400
                )
                run(
                    ModularConfiguration.model_validate(data),
                    args.output / f"{name}-{dt}",
                    initial=initial,
                )


if __name__ == "__main__":
    main()
