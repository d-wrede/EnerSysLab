"""Profile Solar70 YAML windows and isolated parameter alternatives locally.

Prepared solar values are sliced, never recalculated with a different calendar.
All configurations, input excerpts and physical results stay under --output.
Windows start from the configured temperatures, not a seasonal checkpoint.
Example: uv run --locked python scripts/benchmark_routing_costs.py SCENARIO
--output results/routing-costs --start-day 181 --days 1 --repeats 3
--variants current mixed-buffer fixed-network fixed-solar dt150 dt300
"""

import argparse
import cProfile
import csv
import hashlib
import json
import pstats
import subprocess
import sys
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from types import MethodType
from unittest.mock import patch

import yaml

VARIANTS = (
    "current",
    "cached-flow",
    "bulk-buffer",
    "mixed-buffer",
    "fixed-network",
    "fixed-solar",
    "dt37.5",
    "dt150",
    "dt300",
    "wide-hysteresis",
    "warm-ptes",
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(args):
    """Create auditable local YAML and prepared-input window snapshots."""
    from enersyslab.config import load_configuration

    plant, configured = load_configuration(args.scenario)
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    source = yaml.safe_load(args.scenario.read_text())
    if source["schema_version"] != "0.2":
        raise ValueError("Parameter alternatives require schema 0.2 YAML")
    paths = {
        "weather": Path(configured.weather.weather_csv),
        "solar": Path(configured.weather.solar_csv),
        "demand": Path(configured.demand_csv),
    }
    offset = args.start_day * 86400
    # One extra hour preserves temperature interpolation at the final edge.
    start, stop = args.start_day * 24, (args.start_day + args.days) * 24 + 1
    for name, path in paths.items():
        with path.open(newline="") as stream:
            reader = csv.DictReader(stream)
            fields = reader.fieldnames
            rows = list(reader)
        selected = rows[start:stop]
        if len(selected) < args.days * 24:
            raise ValueError("Window exceeds input coverage")
        for row in selected:
            for key in (
                "interval_start_s",
                "interval_end_s",
                "temperature_time_s",
            ):
                if key in row:
                    row[key] = str(float(row[key]) - offset)
        with (root / f"{name}.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(selected)
    metadata = json.loads(
        paths["solar"].with_suffix(".metadata.json").read_text()
    )
    provenance = {
        "source_scenario": str(args.scenario.resolve()),
        "source_input_sha256": {str(p): digest(p) for p in paths.values()},
        "source_start_day_zero_based": args.start_day,
        "source_offset_s": offset,
        "days": args.days,
        "clock_policy": "Prepared input window rebased to zero offline; "
        "original solar geometry/irradiance retained without recalculation.",
        "initial_state_policy": "Configured initial temperatures in each "
        "window; no seasonal state or boiler checkpoint.",
    }
    metadata.update(
        solar_sha256=digest(root / "solar.csv"),
        weather_sha256=digest(root / "weather.csv"),
        profiling_window=provenance,
    )
    (root / "solar.metadata.json").write_text(json.dumps(metadata, indent=2))
    (root / "window.json").write_text(json.dumps(provenance, indent=2))
    original_plant = yaml.safe_load(
        (args.scenario.parent / configured.plant).read_text()
    )
    original_controls = yaml.safe_load(Path(configured.controls).read_text())
    for variant in args.variants:
        # Roundtrip copies also preserve schema 0.2 boundary units.
        installation = yaml.safe_load(yaml.safe_dump(original_plant))
        controls = yaml.safe_load(yaml.safe_dump(original_controls))
        scenario = yaml.safe_load(yaml.safe_dump(source))
        components = installation["components"]
        if variant == "mixed-buffer":
            components["buffer"]["model"] = "mixed_water_tank"
            components["buffer"]["parameters"] = {
                "volume_m3": 15.0,
                "ua_w_per_k": 15.0,
            }
            scenario["initial_state"]["buffer"] = {"temperature_deg_c": 50.0}
        elif variant == "fixed-network":
            pump = components["network_supply_pump"]["parameters"]
            pump.pop("minimum_mass_flow_kg_per_s")
            pump.pop("maximum_mass_flow_kg_per_s")
        elif variant == "fixed-solar":
            limits = controls["routing"]["field_flows"]["new"]
            limits["minimum_mass_flow_kg_per_s"] = limits[
                "maximum_mass_flow_kg_per_s"
            ]
        elif variant in ("dt37.5", "dt150", "dt300"):
            dt = float(variant.removeprefix("dt"))
            scenario["solver"].update(initial_dt_s=dt, max_dt_s=dt)
        elif variant == "wide-hysteresis":
            controls["controllers"]["pellet"].update(
                restart_hysteresis_kw=20.0,
                stage_on_hysteresis_kw=30.0,
                stage_off_hysteresis_kw=40.0,
            )
        elif variant == "warm-ptes":
            scenario["initial_state"]["ptes"]["temperatures_deg_c"] = [
                75.0
            ] * plant.components["ptes"].parameters["layers"]
        folder = root / variant
        folder.mkdir()
        scenario.update(
            plant="plant.yaml",
            controls="controls.yaml",
            duration_s=args.days * 86400,
            weather={
                "weather_csv": str(root / "weather.csv"),
                "solar_csv": str(root / "solar.csv"),
            },
            demand_csv=str(root / "demand.csv"),
        )
        for name, value in (
            ("plant", installation),
            ("controls", controls),
            ("scenario", scenario),
        ):
            (folder / f"{name}.yaml").write_text(
                yaml.safe_dump(value, sort_keys=False)
            )


def worker(args):
    from enersyslab.config import load_configuration
    from enersyslab.diagnostics.duration import (
        override_duration,
        parse_duration,
    )
    from enersyslab.diagnostics.instrumentation import reproducibility
    from enersyslab.simulation import build_simulation

    cached_flow = None
    if args.scenario.parent.name == "cached-flow":
        from enersyslab.substation import AggregateSubstation

        # Experimental worker-only memoization of a pure function. Its key
        # includes every physical parameter, setpoint, duty and flow bound.
        cached_flow = lru_cache(maxsize=256)(
            AggregateSubstation.operating_flow
        )
        AggregateSubstation.operating_flow = cached_flow
    start = perf_counter()
    plant, scenario = load_configuration(args.scenario)
    if args.duration:
        scenario = override_duration(scenario, parse_duration(args.duration))
    loading = perf_counter() - start
    start = perf_counter()
    runtime = build_simulation(plant, scenario)
    if args.scenario.parent.name == "bulk-buffer":
        from benchmark_transfers import scalar_update

        from enersyslab.adapters.solar_routing import RoutedStorage
        from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage

        update = scalar_update(
            RoutedStorage,
            [
                ("super().update(t)", "_base_update(self, t)"),
                (
                    "        for i in range(len(self.buffer_channels)):\n"
                    "            self.outputs[start + i] = "
                    "self.buffer_storage.outputs[i]",
                    "        self.outputs[start : start + "
                    "len(self.buffer_channels)] = "
                    "self.buffer_storage.outputs.to_array()",
                ),
            ],
            _base_update=TwoCircuitStorage.update,
        )
        runtime.storage.update = MethodType(update, runtime.storage)
    construction = perf_counter() - start
    profiler = cProfile.Profile() if args.cprofile else None
    with ExitStack() as patches:
        if args.detailed:
            from enersyslab import solar_routing as routing
            from enersyslab.adapters import solar_routing as adapter
            from enersyslab.diagnostics.instrumentation import (
                Timings,
                instrument_runtime,
            )
            from enersyslab.substation import AggregateSubstation

            timings = Timings()
            solver = instrument_runtime(runtime, plant, timings, patches)
            if not runtime.storage.stratified_buffer:
                raise ValueError("Detailed scopes require a stratified buffer")
            buffer = runtime.storage.buffer_storage
            for name in (
                "evaluate_interval",
                "copy_trial_model",
                "advance_trial_model",
                "update",
                "sample",
                "trial_values",
            ):
                patches.enter_context(
                    patch.object(
                        buffer,
                        name,
                        timings.wrap(
                            getattr(buffer, name),
                            f"component.{name}",
                            "buffer",
                            "stratified_water_1d",
                        ),
                    )
                )
            for owner, name in (
                (adapter, "route_substation_network"),
                (adapter, "pellet_cascade_command"),
                (adapter, "boiler_interval"),
                (routing, "route_heat"),
                (routing, "piped_operating_point"),
                (AggregateSubstation, "operating_flow"),
            ):
                patches.enter_context(
                    patch.object(
                        owner,
                        name,
                        timings.wrap(getattr(owner, name), name),
                    )
                )
        if profiler:
            profiler.enable()
        start = perf_counter()
        runtime.run()
        simulation = perf_counter() - start
        if profiler:
            profiler.disable()
    start = perf_counter()
    balances = runtime.export(args.output)
    export = perf_counter() - start
    if not all(v["within_tolerance"] for v in balances.values()):
        raise RuntimeError(f"Balance failure in {args.output}")
    times, data = runtime.scope.read()
    statistics = dict(
        loading_s=loading,
        construction_s=construction,
        simulation_s=simulation,
        export_s=export,
        measured_phase_total_s=loading + construction + simulation + export,
        accepted_steps=len(times) - 1,
        channels=data.shape[0],
        trace_sha256={
            p.name: digest(p) for p in sorted(args.output.glob("*.csv"))
        },
        provenance=reproducibility(
            args.scenario,
            plant,
            scenario,
            "cprofile-simulation-only"
            if profiler
            else ("detailed-simulation-only" if args.detailed else "plain"),
            None,
        ),
        benchmark_script_sha256=digest(Path(__file__)),
    )
    if profiler:
        profiler.dump_stats(str(args.output / "simulation.pstats"))
        with (args.output / "cprofile.txt").open("w") as stream:
            pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats(
                "cumulative"
            ).print_stats(100)
            pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats(
                "tottime"
            ).print_stats(80)
    if cached_flow:
        statistics["flow_cache"] = cached_flow.cache_info()._asdict()
    if args.detailed:
        statistics["timings"] = timings.rows(simulation * 1e9)
        statistics["solver"] = solver.as_dict()
    (args.output / "measurement.json").write_text(
        json.dumps(statistics, indent=2) + "\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start-day", type=int, default=0)
    parser.add_argument("--days", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument(
        "--variants", nargs="+", choices=VARIANTS, default=["current"]
    )
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--cprofile", action="store_true")
    parser.add_argument("--detailed", action="store_true")
    parser.add_argument("--duration", help="Optional worker duration override")
    args = parser.parse_args()
    if args.cprofile and args.detailed:
        parser.error("Choose cProfile or detailed scopes separately")
    if not args.worker and (args.detailed or args.duration):
        parser.error("--detailed and --duration require --worker")
    if args.worker:
        worker(args)
        return
    if args.days < 1 or args.repeats < 1 or args.start_day < 0:
        parser.error("Require positive days/repeats and nonnegative start day")
    prepare(args)
    records = []
    for repeat in range(args.repeats + 1):
        for variant in args.variants:
            profile = repeat == args.repeats
            output = (
                args.output
                / variant
                / ("cprofile" if profile else f"plain-{repeat}")
            )
            command = [
                sys.executable,
                __file__,
                str(args.output / variant / "scenario.yaml"),
                "--worker",
                "--output",
                str(output),
            ]
            if profile:
                command.append("--cprofile")
            subprocess.run(command, check=True)
            record = json.loads((output / "measurement.json").read_text())
            record.update(variant=variant, repeat=repeat, profiled=profile)
            reference = next(
                (r for r in records if r["variant"] == variant), record
            )
            if reference["trace_sha256"] != record["trace_sha256"]:
                raise RuntimeError("Profiling/repetition changed native CSVs")
            records.append(record)
            (args.output / "measurements.json").write_text(
                json.dumps(records, indent=2) + "\n"
            )
            print(
                f"{variant} {repeat} profiled={profile}: "
                f"simulation={record['simulation_s']:.3f}s "
                f"export={record['export_s']:.3f}s",
                flush=True,
            )


if __name__ == "__main__":
    main()
