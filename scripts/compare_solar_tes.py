"""Prepare private weather YAMLs and measure the existing C2b assembly.

No plant, solver or scheduling implementation belongs in this script.
"""

import argparse
import hashlib
import json
import platform
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import numpy as np
import yaml
from scipy.optimize import root

from enersyslab import solar_operating_point, solar_routing
from enersyslab.experiments import interval_pathsim
from enersyslab.modular_config import load_modular, read_yaml
from enersyslab.modular_runtime import build_modular
from enersyslab.solar import load_solar
from enersyslab.weather import WeatherProvider

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "examples/solar_tes_comparison"
DAY = 86400
START = 192 * DAY  # July 12, 00:00 fixed MEZ, abstract non-leap year.
DURATION = 7 * DAY


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(weather_dir, output):
    output.mkdir(parents=True, exist_ok=True)
    weather_path = weather_dir / "weather.csv"
    solar_path = weather_dir / "solar_south_30.csv"
    weather = WeatherProvider.from_csv(weather_path)
    solar = load_solar(solar_path, weather, weather_path)
    template = read_yaml(DESIGN / "scenario_template.yaml")
    base = template["scenario"]["inputs"][0]
    # Offline midpoint sampling of linear temperature onto a 300 s held grid.
    # Irradiance remains the exact original hourly mean, without resampling.
    inputs = [
        {
            **base,
            "time_s": float(t),
            "irradiance_w_per_m2": float(solar[(START + t) // 3600]),
            "ambient_temperature_deg_c": (
                weather.at(START + t + 150).temperature_k - 273.15
            ),
        }
        for t in range(0, DURATION, 300)
    ]
    for dt in (75, 30):
        for variant in ("a", "c"):
            entry = {
                **template,
                "plant": str(DESIGN / "plant.yaml"),
                "controls": str(DESIGN / f"controls_{variant}.yaml"),
                "scenario": {
                    **template["scenario"],
                    "max_dt_s": float(dt),
                    "inputs": inputs,
                },
            }
            path = output / f"{variant}_{dt}.yaml"
            path.write_text(yaml.safe_dump(entry, sort_keys=False))
            load_modular(path)
    july = solar[181 * 24 : 212 * 24]
    week = solar[192 * 24 : 199 * 24]
    payload = {
        "period": "July 12 00:00 to July 19 00:00, fixed MEZ, TRY2015",
        "start_s": START,
        "duration_s": DURATION,
        "selection": "Fixed central July week, chosen before simulation",
        "poa_kwh_per_m2": sum(week) / 1000,
        "july_daily_mean_poa_kwh_per_m2": sum(july) / 31 / 1000,
        "week_daily_mean_poa_kwh_per_m2": sum(week) / 7 / 1000,
        "daily_poa_kwh_per_m2": [
            sum(week[i : i + 24]) / 1000 for i in range(0, 168, 24)
        ],
        "temperature_policy": "Linear source, offline 300 s midpoint hold",
        "irradiance_policy": "Unchanged hourly means, IAM=1 legacy solar",
        "source_sha256": {
            str(p.name): digest(p)
            for p in (
                weather_path,
                weather_dir / "metadata.json",
                solar_path,
                solar_path.with_suffix(".metadata.json"),
            )
        },
        "source_metadata": json.loads(
            solar_path.with_suffix(".metadata.json").read_text()
        ),
    }
    (output / "weather_provenance.json").write_text(
        json.dumps(payload, indent=2) + "\n"
    )
    print(json.dumps(payload, indent=2))


def measure(path, duration_s=None):
    config = load_modular(path)
    if duration_s is not None:
        data = config.model_dump()
        data["scenario"]["duration_s"] = duration_s
        data["scenario"]["inputs"] = [
            f for f in data["scenario"]["inputs"] if f["time_s"] < duration_s
        ]
        config = type(config).model_validate(data)
    runtime = build_modular(config)
    # Avoid quadratic retention of full physical rollback snapshots in the C1
    # audit harness. Native integration and conservation gates stay enabled.
    runtime.simulation.audit = lambda: None
    a, e = runtime.assembly, runtime.external
    work = dict(
        collector_evaluations=0,
        inverse_calls=0,
        inverse_calls_in_assembly=0,
        outer_residual_evaluations=0,
    )
    metrics = dict(
        tes_charge_j=0.0,
        tes_discharge_j=0.0,
        solar_delivered_j=0.0,
        solar_active_s=0.0,
        permitted_s=0.0,
        command_without_delivery_s=0.0,
        solar_below_requirement_s=0.0,
        load_below_requirement_s=0.0,
    )
    extrema = dict(
        solar_supply_min_k=None,
        solar_supply_max_k=None,
        hot_min_k=None,
        hot_max_k=None,
    )
    raw_original, install_original = a.raw, e._install_commit
    inverse_original = solar_routing.piped_operating_point
    outer_root_original = interval_pathsim.root
    last = None
    last_inputs = None
    depth = 0

    def raw(*args):
        nonlocal last, last_inputs, depth
        depth += 1
        try:
            last_inputs = tuple(tuple(float(x) for x in v) for v in args)
            last = raw_original(*args)
            return last
        finally:
            depth -= 1

    def inverse(*args, **kwargs):
        work["inverse_calls"] += 1
        work["inverse_calls_in_assembly"] += bool(depth)
        return inverse_original(*args, **kwargs)

    def outer_root(fun, *args, **kwargs):
        def residual(x):
            work["outer_residual_evaluations"] += 1
            return fun(x)

        return outer_root_original(residual, *args, **kwargs)

    def collector(original):
        def evaluate(*args, **kwargs):
            work["collector_evaluations"] += 1
            return original(*args, **kwargs)

        return evaluate

    def bound(name, value):
        if value is None:
            return
        for suffix, op in (("min", min), ("max", max)):
            key = f"{name}_{suffix}_k"
            extrema[key] = (
                value if extrema[key] is None else op(extrema[key], value)
            )

    def install(candidate, prepared):
        # Recorder preparation re-evaluated this accepted candidate. All plant
        # members have prepared; control installation still follows storage.
        _, headers, powers, _ = last
        dt, f = candidate.dt_s, a.forcing
        exchange = sum(candidate.exchange.enthalpy_j)
        metrics["tes_charge_j"] += max(exchange, 0.0)
        metrics["tes_discharge_j"] += max(-exchange, 0.0)
        metrics["solar_delivered_j"] += dt * headers.charge_power_w
        metrics["permitted_s"] += dt * f.charge_enabled
        hot = headers.hot.mixed_temperature_k
        bound("hot", hot)
        metrics["load_below_requirement_s"] += dt * (
            f.demand_mass_flow_kg_per_s > 0
            and hot < f.load_supply_temperature_k - 1e-6
        )
        flow = headers.storage_mass_flow_kg_per_s + f.demand_mass_flow_kg_per_s
        if flow > 1e-10:
            supply = (
                headers.cold.mixed_temperature_k
                + headers.charge_power_w / (flow * a.cp)
            )
            bound("solar_supply", supply)
            metrics["solar_active_s"] += dt
            metrics["solar_below_requirement_s"] += dt * (
                supply < f.required_supply_temperature_k - 1e-6
            )
        elif a.command.mass_flow_kg_per_s > 0:
            metrics["command_without_delivery_s"] += dt
        install_original(candidate, prepared)

    with ExitStack() as stack:
        stack.enter_context(patch.object(a, "raw", raw))
        stack.enter_context(patch.object(interval_pathsim, "root", outer_root))
        stack.enter_context(patch.object(e, "_install_commit", install))
        stack.enter_context(
            patch.object(solar_routing, "piped_operating_point", inverse)
        )
        for module in (solar_routing, solar_operating_point):
            stack.enter_context(
                patch.object(
                    module,
                    "collector_outlet",
                    collector(module.collector_outlet),
                )
            )
        initial_energy = e.model.get_stored_energy(e.state)
        start = perf_counter()
        failure = None
        try:
            result = runtime.run()
        except ValueError as exc:
            failure = str(exc)
            b = runtime.coordinator
            result = {
                "passed": False,
                "accepted_intervals": len(b.accepted),
                "external_advances": e.advances,
                "external_copies": e.copies,
                "interval_evaluations": b.evaluations,
                "algebraic_residual_evaluations": a.group.evaluations,
                "component_energy_j": dict(
                    zip(a.claim_ids, b.energies.tolist(), strict=True)
                ),
                "balance_residual_j": float(
                    e.model.get_stored_energy(e.state)
                    - initial_energy
                    - sum(b.energies)
                    + e.loss_j
                ),
                "component_interface_absolute_j": dict(
                    zip(
                        a.claim_ids,
                        b.circuit_interface_absolute_j.tolist(),
                        strict=True,
                    )
                ),
                "mass_residual_kg": b.mass_residual_kg,
                "interface_absolute_j": b.interface_absolute_j,
                "temperature_residual_k": b.maximum_temperature_residual_k,
                "final_temperatures_k": (
                    e.state.temperatures + 273.15
                ).tolist(),
                "dt_s": [item[1] for item in b.accepted],
            }
        elapsed = perf_counter() - start
    energies = result["component_energy_j"]
    if work["inverse_calls_in_assembly"]:
        raise ValueError("Inverse search leaked into thermal residual")
    return {
        "variant": config.controls.variant,
        "max_dt_s": config.scenario.max_dt_s,
        "duration_s": config.scenario.duration_s,
        "completed_s": e.state.time,
        "failure": failure,
        "failure_context": None
        if failure is None
        else {
            "forcing": a.forcing.model_dump(),
            "command": vars(a.command),
            "committed_observation_k": e.observe(),
            "last_raw_header_k": last[0] if last else None,
            "last_raw_inputs_k": last_inputs,
            "last_raw_residual_k": [
                float(y - x)
                for x, y in zip(last_inputs[0], last[0], strict=True)
            ]
            if last
            else None,
        },
        "runtime_s": elapsed,
        "work": work,
        "metrics": {
            **{
                k.replace("_j", "_kwh"): v / 3.6e6
                for k, v in metrics.items()
                if k.endswith("_j")
            },
            **{k: v for k, v in metrics.items() if not k.endswith("_j")},
            "collector_kwh": energies["collector.heat"] / 3.6e6,
            "pipe_loss_kwh": -sum(
                v for k, v in energies.items() if k.endswith(".loss")
            )
            / 3.6e6,
            "load_delivered_kwh": -energies["load.heat"] / 3.6e6,
            "load_requested_kwh": sum(
                f.heat_demand_w * (min(end, e.state.time) - f.time_s) / 3.6e6
                for f, end in zip(
                    config.scenario.inputs,
                    [x.time_s for x in config.scenario.inputs[1:]]
                    + [config.scenario.duration_s],
                    strict=True,
                )
                if f.time_s < e.state.time
            ),
            **{
                k.replace("_k", "_deg_c"): None if v is None else v - 273.15
                for k, v in extrema.items()
            },
        },
        "result": {
            k: v
            for k, v in result.items()
            if k
            not in (
                "time_s",
                "dt_s",
                "upper_temperature_k",
                "lower_temperature_k",
                "transitions_s",
            )
        },
        "actual_dt_range_s": [
            min(dt for dt in result["dt_s"] if dt > 0),
            max(result["dt_s"]),
        ],
        "configuration_sha256": digest(path),
    }


def diagnose(inputs, output):
    """Probe root initialization at saved failures; never continue a run."""
    rows = []
    for dt in (75, 30):
        for variant in ("a", "c"):
            context = json.loads(
                (inputs.parent / f"failure_{variant}_{dt}_1.json").read_text()
            )
            a = build_modular(
                load_modular(inputs / f"{variant}_{dt}.yaml")
            ).assembly
            from enersyslab.modular_config import Forcing
            from enersyslab.solar_control import SampledSolarState

            a.forcing = Forcing.model_validate(context["forcing"])
            a.command = SampledSolarState(**context["command"])
            withdrawal = context["last_raw_inputs_k"][1]

            def residual(x, a=a, withdrawal=withdrawal):
                return np.asarray(a.raw(x, withdrawal)[0]) - x

            solutions = []
            for hot in (60.0, 70.0, 80.0, 90.0):
                for cold in (40.0, 45.0, 50.0, 55.0, 60.0):
                    value = root(
                        residual,
                        np.array([hot, cold]) + 273.15,
                        method="hybr",
                        options={"xtol": 1e-10},
                    ).x
                    error = float(max(abs(residual(value))))
                    if error < 1e-10 and not any(
                        max(abs(value - np.asarray(y))) < 1e-6
                        for y in solutions
                    ):
                        solutions.append(value.tolist())
            rows.append(
                {
                    "variant": variant.upper(),
                    "max_dt_s": dt,
                    "original_residual_k": context["last_raw_residual_k"],
                    "withdrawal_k": withdrawal,
                    "alternative_header_roots_k": solutions,
                    "interpretation": "Diagnostic algebraic roots only; "
                    "no continued integrated solution",
                }
            )
    output.write_text(json.dumps(rows, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--weather-dir", type=Path, required=True)
    prep.add_argument("--output", type=Path, required=True)
    run = sub.add_parser("run")
    run.add_argument("--inputs", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument("--duration-s", type=float)
    run.add_argument("--steps", type=int, nargs="+", default=[75, 30])
    diag = sub.add_parser("diagnose")
    diag.add_argument("--inputs", type=Path, required=True)
    diag.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "diagnose":
        diagnose(args.inputs, args.output)
        return
    if args.command == "prepare":
        prepare(args.weather_dir, args.output)
        return
    if args.repeats < 1:
        parser.error("Require at least one repeat")
    payload = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "versions": {
            p: version(p)
            for p in ("pathsim", "numpy", "scipy", "thermal-energy-storage-1d")
        },
        "timing": "Runtime.run including reset, checks and light counters; "
        "excluding build, YAML parsing, export and full audit snapshots",
        "file_sha256": {
            str(p.relative_to(ROOT)): digest(p)
            for p in (
                Path(__file__).resolve(),
                ROOT / "uv.lock",
                ROOT / "src/enersyslab/modular_runtime.py",
                ROOT / "src/enersyslab/solar_control.py",
                ROOT / "src/enersyslab/solar_routing.py",
                *sorted(DESIGN.glob("*.yaml")),
            )
        },
        "weather": json.loads(
            (args.inputs / "weather_provenance.json").read_text()
        ),
        "measurements": [],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Alternate order to distribute cache/host drift across configurations.
    for dt in args.steps:
        for repeat in range(args.repeats):
            for v in ("a", "c") if repeat % 2 == 0 else ("c", "a"):
                path = args.inputs / f"{v}_{dt}.yaml"
                row = measure(path, args.duration_s)
                row["repeat"] = repeat + 1
                if row["failure_context"] is not None:
                    context = row["failure_context"]
                    context_path = args.inputs.parent / (
                        f"failure_{v}_{dt}_{repeat + 1}.json"
                    )
                    context_path.write_text(
                        json.dumps(context, indent=2) + "\n"
                    )
                    # Do not publish individual third-party weather samples.
                    row["failure_context"] = {
                        k: value
                        for k, value in context.items()
                        if k != "forcing"
                    }
                payload["measurements"].append(row)
                args.output.write_text(json.dumps(payload, indent=2) + "\n")
                print(
                    json.dumps(
                        {
                            k: row[k]
                            for k in (
                                "variant",
                                "max_dt_s",
                                "repeat",
                                "runtime_s",
                                "metrics",
                                "completed_s",
                                "failure",
                            )
                        }
                    ),
                    flush=True,
                )

    if any(row["failure"] for row in payload["measurements"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
