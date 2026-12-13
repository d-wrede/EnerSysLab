"""Independent seasonal Solar-70 windows from an existing legacy archive.

Private inputs, snapshots and measurements stay below --output. No annual run
is performed. Run prepare once, then run variants serially in fresh processes.
"""

import argparse
import csv
import hashlib
import json
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import numpy as np
import yaml

SEASONS = dict(winter=0, spring=99, summer=181, autumn=273)


def numerical_diagnostics(block):
    """Measure accepted exchanges without counting rejected work as energy."""
    rows = block.rows
    steps = [r["dt_s"] for r in rows]
    stores = block.assembly.layout.stores
    cap = block.assembly.controls.routing.maximum_temperature_k
    throughput = sum(
        block.energies[k]
        for k in (
            "ptes_charge",
            "ptes_discharge",
            "buffer_charge",
            "buffer_discharge",
        )
    )
    return dict(
        accepted_dt_s=dict(
            min=min(steps), mean=float(np.mean(steps)), max=max(steps)
        ),
        accepted_control_intervals=len(rows),
        interface_signed_j=block.interface_signed_j,
        interface_absolute_j=block.interface_absolute_j,
        circuit_interface_absolute_j=block.circuit_interface_absolute_j.tolist(),
        heat_throughput_j=throughput,
        interface_absolute_fraction=(
            sum(block.circuit_interface_absolute_j) / throughput
            if throughput
            else None
        ),
        supply_below_setpoint_s=sum(
            r["dt_s"]
            for r in rows
            if r["network"]["mass_flow_kg_per_s"] > 0
            and r["network"]["supply_deficit_temperature_k"] > 1e-6
        ),
        storage={
            n: dict(
                substeps=sum(
                    r["storages"][n]["internal_substeps"] for r in rows
                ),
                max_substeps=max(
                    r["storages"][n]["internal_substeps"] for r in rows
                ),
                max_withdrawal_difference_k=max(
                    abs(a - b)
                    for r in rows
                    for a, b in zip(
                        r["storages"][n]["withdrawal_means_k"],
                        r["storages"][n]["routing_observations_k"],
                        strict=True,
                    )
                ),
                minimum_temperature_k=min(
                    min(r["storages"][n]["temperatures_k"]) for r in rows
                ),
                maximum_temperature_k=max(
                    max(r["storages"][n]["temperatures_k"]) for r in rows
                ),
                above_routing_cap_s=sum(
                    r["dt_s"]
                    for r in rows
                    if max(r["storages"][n]["temperatures_k"]) > cap + 1e-6
                ),
                port_energies_j=np.sum(
                    [r["storages"][n]["port_energy_j"] for r in rows], axis=0
                ).tolist(),
            )
            for n in stores
        },
    )


def digest(path):
    """Hash large existing archives without allocating their complete bytes."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compare_profiles(args):
    """Compare two profiles on a supplied routed plant, without an archive.

    Physics, sources and initial conditions come exclusively from the YAML.
    Imports are excluded; the two runs are serial in one process. This is a
    short suitability check, not an automatic accuracy selector.
    """
    from enersyslab.modular_config import (
        ModularConfiguration,
        RoutedLayout,
        load_modular,
    )
    from enersyslab.modular_results import export_routed
    from enersyslab.modular_runtime import build_modular

    base = load_modular(args.modular_scenario, duration_s=args.duration_s)
    if not isinstance(base, ModularConfiguration) or not all(
        isinstance(a, RoutedLayout) for a in base.plant.assemblies.values()
    ):
        raise ValueError("Profile comparison requires routed plant-1 YAML")
    if args.reference_profile == args.candidate_profile:
        raise ValueError("Choose two distinct numerical profiles")
    runs = {}
    for profile in (args.reference_profile, args.candidate_profile):
        data = base.model_dump()
        data["scenario"].pop("max_dt_s")
        data["scenario"]["numerical_profile"] = profile
        runtime = build_modular(ModularConfiguration.model_validate(data))
        runtime.simulation.capture_audits = False
        start = perf_counter()
        result = runtime.run()
        elapsed = perf_counter() - start
        folder = args.output / profile
        folder.mkdir(parents=True, exist_ok=True)
        export_routed(runtime, result, folder)
        (folder / "modular_configuration.json").write_text(
            json.dumps(runtime.config.model_dump(), indent=2) + "\n"
        )
        runs[profile] = dict(
            simulation_s=elapsed,
            numerical_settings=runtime.numerical_settings(),
            assemblies={
                name: dict(
                    energies_j=summary["energies_j"],
                    boilers=summary["boilers"],
                    numerics=numerical_diagnostics(part.view.coordinator),
                )
                for name, part in runtime.assemblies.items()
                for summary in [result["assemblies"][name]]
            },
        )
    reference, candidate = (
        runs[args.reference_profile],
        runs[args.candidate_profile],
    )
    comparison = dict(
        runs=runs,
        differences={
            name: {
                key: dict(
                    absolute_j=candidate["assemblies"][name]["energies_j"][key]
                    - energy,
                    relative=(
                        candidate["assemblies"][name]["energies_j"][key]
                        / energy
                        - 1
                    )
                    if energy
                    else None,
                )
                for key, energy in summary["energies_j"].items()
            }
            for name, summary in reference["assemblies"].items()
        },
        timing_policy="Serial in-process runs; imports and export excluded",
    )
    (args.output / "profile_comparison.json").write_text(
        json.dumps(comparison, indent=2) + "\n"
    )
    print(json.dumps(comparison, indent=2))


def prepare(args):
    from enersyslab.config import load_configuration

    plant, scenario = load_configuration(args.scenario)
    wanted = {day * 86400: name for name, day in SEASONS.items()}
    snapshots = {}
    with (args.archive / "ptes.csv").open() as stream:
        for row in csv.DictReader(stream):
            time = float(row["time_s"])
            if time not in wanted:
                continue
            name = wanted[time]
            state = {}
            for n in ("ptes", "buffer"):
                prefix = "" if n == "ptes" else "buffer_"
                state[n] = dict(
                    temperatures_k=[
                        float(row[f"{prefix}layer_{i}_temperature_deg_c"])
                        + 273.15
                        for i in range(
                            plant.components[n].parameters["layers"]
                        )
                    ]
                )
            state["ptes"]["ground_temperatures_k"] = [
                [
                    float(row[f"ground_layer_{i}_cell_{j}_temperature_deg_c"])
                    + 273.15
                    for j in range(
                        plant.components["ptes"].parameters["ground"]["layers"]
                    )
                ]
                for i in range(plant.components["ptes"].parameters["layers"])
            ]
            boilers = {
                n: dict(
                    mode=int(float(row[f"{n}_mode"])),
                    start_remaining_s=float(row[f"{n}_start_remaining_s"]),
                )
                for n in ("boiler", "boiler_2")
            }
            snapshots[name] = dict(
                offset_s=time, initial_state=state, boilers=boilers
            )
    if len(snapshots) != 4:
        raise ValueError("Missing seasonal reference endpoints")
    args.output.mkdir(parents=True, exist_ok=True)
    paths = [
        scenario.weather.weather_csv,
        scenario.weather.solar_csv,
        scenario.demand_csv,
        args.archive / "ptes.csv",
    ]
    (args.output / "windows.json").write_text(
        json.dumps(
            dict(
                windows=snapshots,
                hashes={str(p): digest(Path(p)) for p in paths},
                initialization=(
                    "Accepted legacy water/soil and boiler modes/start time; "
                    "energy books zeroed; missing routing hysteresis cold in "
                    "both runtimes. Mixed buffer keeps initial inventory."
                ),
                selection=(
                    "Jan 1: winter load; Apr 10: spring transitions; "
                    "Jul 1: summer charging; Oct 1: autumn discharge. "
                    "Based on C3d monthly totals and noon inventories."
                ),
            ),
            indent=2,
        )
        + "\n"
    )


def run(args):
    from enersyslab.config import load_configuration
    from enersyslab.demand import load_demand
    from enersyslab.diagnostics.instrumentation import (
        Timings,
        instrument_runtime,
    )
    from enersyslab.modular_config import ModularConfiguration, load_modular
    from enersyslab.modular_runtime import build_modular
    from enersyslab.pellet import BoilerState
    from enersyslab.simulation import build_simulation
    from enersyslab.solar import load_solar, sha256
    from enersyslab.weather import WeatherProvider

    basis = json.loads((args.output / "windows.json").read_text())
    snapshot = basis["windows"][args.season]
    folder = args.output / f"{args.season}-{args.variant}-{args.days}d"
    if args.temperature_tolerance_k is not None:
        folder = folder.with_name(
            folder.name + f"-tol{args.temperature_tolerance_k:g}"
        )
    if args.max_dt_s != 75:
        folder = folder.with_name(folder.name + f"-dt{args.max_dt_s:g}")
    if args.profile:
        folder = folder.with_name(folder.name + "-profile")
    folder.mkdir(parents=True, exist_ok=True)
    plant, scenario = load_configuration(args.scenario)
    for source in (
        scenario.weather.weather_csv,
        scenario.weather.solar_csv,
        scenario.demand_csv,
    ):
        if basis["hashes"].get(str(source)) != sha256(Path(source)):
            raise ValueError(f"Benchmark forcing changed: {source}")
    if scenario.solver.max_dt_s != 75:
        raise ValueError("Benchmark requires maximum communication step 75 s")
    scenario.solver.max_dt_s = args.max_dt_s
    scenario.duration_s = args.days * 86400
    scenario.initial_state = snapshot["initial_state"]
    mixed = args.variant in ("C", "D", "E")
    if mixed:
        from enersyslab.config import Component

        params = plant.components["buffer"].parameters
        if params["geometry"] != "cylinder":
            raise ValueError(
                "Benchmark mixed inventory requires cylinder layers"
            )
        plant.components["buffer"] = Component(
            kind="thermal_storage",
            model="mixed_water_tank",
            medium="water",
            parameters={k: params[k] for k in ("volume_m3", "ua_w_per_k")},
        )
        scenario.initial_state["buffer"] = dict(
            temperature_k=float(
                np.average(
                    snapshot["initial_state"]["buffer"]["temperatures_k"],
                    # Solar-70 uses equal-volume cylinder layers.
                    weights=np.ones(params["layers"]),
                )
            )
        )
    legacy = args.variant in ("A", "C")
    if legacy:
        weather = WeatherProvider.from_csv(scenario.weather.weather_csv)
        solar = load_solar(
            Path(scenario.weather.solar_csv),
            weather,
            Path(scenario.weather.weather_csv),
        )
        demand = load_demand(scenario.demand_csv, len(weather.hours))
        offset = snapshot["offset_s"]

        def forcing(time):
            time += offset
            row = demand[int(time // 3600)]
            return (
                weather.at(time).temperature_k,
                solar[int(time // 3600)],
                row.demand_power_w,
                row.supply_temperature_k,
                row.return_temperature_k,
            )

        runtime = build_simulation(plant, scenario)
        runtime.storage.forcing = forcing
        original_reset = runtime.storage.reset

        def reset():
            original_reset()
            runtime.storage.boiler_states = tuple(
                BoilerState(**snapshot["boilers"][n])
                for n in runtime.storage.boiler_names
            )

        runtime.storage.reset = reset
        block = runtime.storage
    else:
        config = load_modular(args.modular_scenario)
        data = config.model_dump()
        data["scenario"]["max_dt_s"] = args.max_dt_s
        data["scenario"]["duration_s"] = args.days * 86400
        data["scenario"]["sources"]["thermal"]["time_offset_s"] = snapshot[
            "offset_s"
        ]
        data["scenario"]["initial_state"].update(scenario.initial_state)
        data["scenario"]["initial_state"].update(snapshot["boilers"])
        data["plant"]["components"]["buffer"] = plant.components[
            "buffer"
        ].model_dump()
        if args.variant == "E":
            data["plant"]["execution_groups"][-1]["strategy"] = "explicit"
        if args.temperature_tolerance_k is not None:
            data["plant"]["execution_groups"][-1][
                "temperature_tolerance_k"
            ] = args.temperature_tolerance_k
        if args.numerical_profile:
            data["scenario"]["numerical_profile"] = args.numerical_profile
            data["scenario"].pop("max_dt_s")
            scenario.solver.max_dt_s = dict(
                detailed=75, engineering=300, screening=900
            )[args.numerical_profile]
        config = ModularConfiguration.model_validate(data)
        from enersyslab.config import Controls, read_yaml

        expected_controls = Controls.model_validate(
            read_yaml(Path(scenario.controls))
        )
        source = config.scenario.sources["thermal"]
        if (
            config.plant.components != plant.components
            or config.plant.media != plant.media
            or config.controls.assemblies["thermal"] != expected_controls
            or config.scenario.max_dt_s != scenario.solver.max_dt_s
            or any(
                Path(getattr(source, key)).resolve() != Path(value).resolve()
                for key, value in (
                    ("weather_csv", scenario.weather.weather_csv),
                    ("solar_csv", scenario.weather.solar_csv),
                    ("demand_csv", scenario.demand_csv),
                )
            )
        ):
            raise ValueError("Legacy/modular benchmark physical basis differs")
        runtime = build_modular(config)
        runtime.simulation.capture_audits = False
        block = runtime.assemblies["thermal"].view.coordinator
        (folder / "configuration.yaml").write_text(yaml.safe_dump(data))
        for section in ("plant", "controls"):
            (folder / f"{section}.yaml").write_text(
                yaml.safe_dump(data[section])
            )
        (folder / "scenario.yaml").write_text(
            yaml.safe_dump(
                dict(
                    modular_version="plant-1",
                    plant="plant.yaml",
                    controls="controls.yaml",
                    scenario=data["scenario"],
                )
            )
        )
    timings = Timings()
    with ExitStack() as patches:
        if args.profile:
            instrument_runtime(runtime, plant, timings, patches)
            members = (
                [block, block.buffer_storage]
                if legacy and not mixed
                else [block]
                if legacy
                else block.external.members
            )
            for i, member in enumerate(members):
                for method in (
                    "copy_trial_model",
                    "advance_trial_model",
                    "trial",
                    "prepare_commit",
                    "prepare_sample",
                    "install_sample",
                    "evaluate_interval",
                ):
                    if hasattr(member, method):
                        patches.enter_context(
                            patch.object(
                                member,
                                method,
                                timings.wrap(
                                    getattr(member, method), method, str(i)
                                ),
                            )
                        )
            from enersyslab import (
                heat_supply,
                routing_supervisor,
                solar_routing,
            )
            from enersyslab.adapters import solar_routing as old_adapter
            from enersyslab.routing_supervisor import RoutingSupervisor
            from enersyslab.substation import AggregateSubstation

            for owner, method in (
                (solar_routing, "piped_operating_point"),
                (solar_routing, "route_heat"),
                (routing_supervisor, "route_substation_network"),
                (old_adapter, "route_substation_network"),
                (old_adapter, "pellet_cascade_command"),
                (old_adapter, "boiler_interval"),
                (heat_supply, "pellet_cascade_command"),
                (heat_supply, "boiler_interval"),
                (RoutingSupervisor, "network_interval"),
                (AggregateSubstation, "operating_flow"),
            ):
                patches.enter_context(
                    patch.object(
                        owner,
                        method,
                        timings.wrap(getattr(owner, method), method),
                    )
                )
        start = perf_counter()
        result = runtime.run()
        elapsed = perf_counter() - start
        start = perf_counter()
        if legacy:
            balances = runtime.export(folder)
            if any(not gate["within_tolerance"] for gate in balances.values()):
                raise ValueError("Legacy benchmark physical gate failed")
            stats = dict(block.coupling_statistics)
            if block.buffer_storage:
                stats["buffer"] = block.buffer_storage.coupling_statistics
            energies = dict(
                zip(
                    block.rate_names,
                    block.routing_energies.tolist(),
                    strict=True,
                )
            )
            boilers = [asdict(s) for s in block.boiler_states]
            temperatures = block.committed.temperatures.tolist()
            accepted = len(runtime.scope.step_sizes) - 1
        else:
            from enersyslab.modular_results import export_routed

            export_routed(runtime, result, folder)
            summary = result["assemblies"]["thermal"]
            balances = summary["balances"]
            stats = dict(
                residual_evaluations=block.evaluations,
                storage_copies=block.external.copies,
                storage_advances=block.external.advances,
                substeps=block.external.internal_substeps,
                active_set_retries=block.active_set_retries,
                interface_absolute_j=block.interface_absolute_j,
                max_residual_k=block.maximum_temperature_residual_k,
                routing_evaluations=getattr(
                    block.assembly, "routing_evaluations", None
                ),
                tes_advances=block.external.members[0].advances
                + (0 if mixed else block.external.members[1].advances),
                analytic_advances=block.external.members[1].advances
                if mixed
                else 0,
            )
            energies = summary["energies_j"]
            boilers = list(summary["boilers"].values())
            temperatures = block.external.members[
                0
            ].state.temperatures.tolist()
            accepted = summary["accepted_intervals"]
        export_s = perf_counter() - start
    measurement = dict(
        variant=args.variant,
        season=args.season,
        days=args.days,
        profiled=args.profile,
        max_dt_s=args.max_dt_s,
        simulation_s=elapsed,
        export_s=export_s,
        accepted=accepted,
        rejected_attempts=sum(not a[0] for a in runtime.simulation.attempts)
        if not legacy
        else None,
        numerics=numerical_diagnostics(block) if not legacy else None,
        numerical_settings=runtime.numerical_settings()
        if not legacy
        else None,
        storages=summary["storages"] if not legacy else None,
        work=stats,
        energies_j=energies,
        boilers=boilers,
        ptes_deg_c=temperatures,
        balances=balances,
        exclusive_timings=timings.rows((elapsed + export_s) * 1e9)
        if args.profile
        else [],
    )
    (folder / "measurement.json").write_text(json.dumps(measurement, indent=2))
    print(
        json.dumps(
            {
                k: measurement[k]
                for k in ("variant", "season", "simulation_s", "work")
            }
        )
    )


def summarize(args):
    """Aggregate window energies and compare equal-physics trajectories."""
    from enersyslab.results import read_trace

    runs, histories = {}, {}
    for path in sorted(args.output.glob("*/measurement.json")):
        if "-profile" in path.parent.name or "-tol" in path.parent.name:
            continue
        m = json.loads(path.read_text())
        ptes = read_trace(path.parent / "ptes.csv")
        buffer = read_trace(path.parent / "buffer.csv")
        last = {key: float(v[-1]) for key, v in ptes.items()}
        energy = {}
        for name, channels in {
            "solar": (
                "existing_direct",
                "new_direct",
                "existing_charge",
                "new_charge",
            ),
            "collector": ("new_collector",),
            "direct": ("existing_direct", "new_direct"),
            "buffer_charge": ("existing_charge",),
            "ptes_charge": ("new_charge",),
            "buffer_discharge": ("buffer_discharge",),
            "ptes_discharge": ("ptes_discharge",),
            "pellet": ("pellet",),
            "delivered": ("delivered",),
            "demand": ("demand",),
            "unmet": ("unmet",),
        }.items():
            energy[name] = (
                sum(last[f"routing_{k}_energy_j"] for k in channels) / 3.6e9
            )
        for key in (
            "loss",
            "air_loss",
            "ground_transfer",
            "ground_stored",
            "ground_far",
        ):
            channel = f"{key}_energy_j"
            if channel in ptes:
                energy[f"ptes_{key}"] = (
                    ptes[channel][-1] - ptes[channel][0]
                ) / 3.6e9
        energy["ptes_inventory_change"] = (
            ptes["stored_energy_j"][-1] - ptes["stored_energy_j"][0]
        ) / 3.6e9
        energy["buffer_loss"] = (
            buffer["loss_energy_j"][-1] - buffer["loss_energy_j"][0]
        ) / 3.6e9
        mean = buffer["mean_temperature_k"]
        energy["buffer_inventory_change"] = (
            (mean[-1] - mean[0]) * 15 * 1000 * 4180 / 3.6e9
        )
        energy["fuel"] = sum(b["fuel_energy_j"] for b in m["boilers"]) / 3.6e9
        m["energies_mwh"] = {key: float(v) for key, v in energy.items()}
        m["starts"] = sum(b["starts"] for b in m["boilers"])
        consumers = read_trace(path.parent / "consumers.csv")
        active = consumers["mass_flow_kg_per_s"][1:] > 0
        deficit = consumers["supply_deficit_temperature_k"][1:]
        m["control"] = dict(
            supply_below_setpoint_s=float(
                np.sum(consumers["dt_s"][1:][active & (deficit > 1e-6)])
            ),
            maximum_supply_deficit_k=float(np.nanmax(deficit)),
            buffer_minimum_deg_c=float(
                np.min(mean := buffer["mean_temperature_k"])
            )
            - 273.15,
            buffer_maximum_deg_c=float(np.max(mean)) - 273.15,
            storage_above_90_deg_c=bool(
                np.max(mean) > 363.15 + 1e-6
                or any(
                    np.max(v) > 363.15 + 1e-6
                    for k, v in ptes.items()
                    if k.startswith("layer_") and k.endswith("temperature_k")
                )
            ),
        )
        for gate in m["balances"].values():
            if gate.get("within_tolerance") is False:
                raise ValueError(f"Failed physical balance in {path}")
        m.pop("exclusive_timings", None)
        m.pop("energies_j", None)
        key = path.parent.name
        runs[key] = m
        histories[key] = (
            ptes["time_s"].copy(),
            np.array([ptes[f"layer_{i}_temperature_k"] for i in range(10)]),
            buffer["time_s"].copy(),
            mean.copy(),
        )
    comparisons = {}
    for name in runs:
        season, variant, days, *_ = name.split("-")
        targets = [
            (f"{season}-{other}-{days}", other)
            for other in dict(A=("B", "C"), B=("D",), C=("D",), D=("E",)).get(
                variant, ()
            )
        ]
        if runs[name].get("max_dt_s", 75) == 75:
            targets += [
                (target, variant)
                for target, m in runs.items()
                if m["season"] == season
                and m["variant"] == variant
                and m["days"] == runs[name]["days"]
                and m.get("max_dt_s", 75) != 75
            ]
        for target, other in targets:
            if target not in runs:
                continue
            a, b = runs[name], runs[target]
            at, ap, abt, ab = histories[name]
            bt, bp, bbt, bb = histories[target]
            error = max(
                float(np.max(np.abs(np.interp(at, bt, y) - x)))
                for x, y in zip(ap, bp, strict=True)
            )
            comparisons[name + "/" + target] = dict(
                equal_physics=(variant, other)
                in (("A", "B"), ("C", "D"), ("D", "E"))
                or variant == other,
                energies={
                    key: dict(
                        a_mwh=value,
                        b_mwh=b["energies_mwh"][key],
                        difference_mwh=b["energies_mwh"][key] - value,
                        difference_percent=100
                        * (b["energies_mwh"][key] - value)
                        / abs(value)
                        if value
                        else None,
                    )
                    for key, value in a["energies_mwh"].items()
                },
                ptes_max_temperature_difference_k=error,
                buffer_max_temperature_difference_k=float(
                    np.max(np.abs(np.interp(abt, bbt, bb) - ab))
                ),
                starts_difference=b["starts"] - a["starts"],
                speedup=a["simulation_s"] / b["simulation_s"],
            )
    totals = {}
    for variant in "ABCDE":
        for step in (75, 300, 900):
            weeks = [
                m
                for m in runs.values()
                if m["variant"] == variant
                and m["days"] == 7
                and m.get("max_dt_s", 75) == step
            ]
            if len(weeks) != 4:
                continue
            totals[f"{variant}-{step}"] = dict(
                simulation_s=sum(m["simulation_s"] for m in weeks),
                energies_mwh={
                    key: sum(m["energies_mwh"][key] for m in weeks)
                    for key in weeks[0]["energies_mwh"]
                },
                starts=sum(m["starts"] for m in weeks),
            )
    (args.output / "summary.json").write_text(
        json.dumps(
            dict(
                runs=runs,
                comparisons=comparisons,
                four_independent_week_totals=totals,
                energy_policy="Actual window sums; no annual extrapolation.",
            ),
            indent=2,
        )
        + "\n"
    )
    print(f"Summarized {len(runs)} runs: {args.output / 'summary.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("prepare", "run", "summarize", "compare-profiles")
    )
    parser.add_argument(
        "--scenario",
        type=Path,
        default=Path(
            "projects/schloss_tempelhof/scenarios/tempelhof_solar_70.yaml"
        ),
    )
    parser.add_argument(
        "--modular-scenario",
        type=Path,
        default=Path(
            "projects/schloss_tempelhof/scenarios/modular_solar_70.yaml"
        ),
    )
    parser.add_argument(
        "--archive", type=Path, default=Path("/tmp/c3d/legacy-annual")
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--season", choices=SEASONS, default="winter")
    parser.add_argument("--variant", choices=list("ABCDE"), default="B")
    parser.add_argument("--days", type=int, choices=(1, 7), default=1)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--temperature-tolerance-k", type=float)
    numerics = parser.add_mutually_exclusive_group()
    numerics.add_argument("--max-dt-s", type=float, default=75)
    numerics.add_argument(
        "--numerical-profile", choices=("detailed", "engineering", "screening")
    )
    parser.add_argument(
        "--reference-profile",
        default="detailed",
        choices=("detailed", "engineering", "screening"),
    )
    parser.add_argument(
        "--candidate-profile",
        default="engineering",
        choices=("detailed", "engineering", "screening"),
    )
    parser.add_argument("--duration-s", type=float)
    args = parser.parse_args()
    if args.numerical_profile:
        if args.variant in ("A", "C"):
            parser.error("Numerical profiles require a modular variant")
        args.max_dt_s = dict(detailed=75, engineering=300, screening=900)[
            args.numerical_profile
        ]
    {
        "prepare": prepare,
        "run": run,
        "summarize": summarize,
        "compare-profiles": compare_profiles,
    }[args.action](args)


if __name__ == "__main__":
    main()
