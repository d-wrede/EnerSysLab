"""Command-line configuration validation and simulation."""

import argparse
import sys
from pathlib import Path

import yaml

from enersyslab.config import load_configuration


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="enersyslab")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser(
        "validate", help="Validate plant and scenario"
    )
    validate.add_argument("scenario", type=Path)
    run = commands.add_parser("simulate", help="Run the PathSim water graph")
    run.add_argument("scenario", type=Path)
    run.add_argument("--output", type=Path, default=Path("results"))
    modular_commands = []
    for name in ("validate-modular", "simulate-modular"):
        modular = commands.add_parser(name, help="Bounded modular YAML system")
        modular.add_argument("scenario", type=Path)
        if name == "simulate-modular":
            modular.add_argument(
                "--output", type=Path, default=Path("results")
            )
        modular_commands.append(modular)
    for command in (validate, run, *modular_commands):
        command.add_argument(
            "--initial-state-from",
            type=Path,
            help=(
                "Load storage temperatures from restart_state.yaml "
                "or a run directory"
            ),
        )
    plot = commands.add_parser("plot", help="Plot a completed saved run")
    plot.add_argument("run_directory", type=Path)
    plot.add_argument("--output", type=Path)
    plot.add_argument("--start-s", type=float)
    plot.add_argument("--end-s", type=float)
    plot.add_argument("--show", action="store_true")
    plot.add_argument(
        "--profile",
        choices=("overview", "detailed", "debug"),
        default="overview",
    )
    plot.add_argument("--component", action="append", dest="components")
    plot.add_argument("--group", action="append", dest="groups")
    plot.add_argument("--channel", action="append", dest="channels")
    plot.add_argument(
        "--raw-channels",
        action="store_true",
        help="Include every original channel, including aliases",
    )
    plot.add_argument(
        "--renderer",
        choices=("plotly", "matplotlib"),
        help="Plotly HTML (default) or traditional Matplotlib PNG figures",
    )
    plot.add_argument(
        "--format",
        choices=("html", "png"),
        help="Output format; html selects Plotly, png selects Matplotlib",
    )
    plot.add_argument(
        "--relative-time", action="store_true", help="Use simulation hours"
    )
    plot.add_argument(
        "--full-resolution",
        action="store_true",
        help="Plot every original point in the selected time window",
    )
    plot.add_argument(
        "--max-points",
        type=int,
        help="Override automatic point budget per curve (2 to 50000)",
    )
    replay = commands.add_parser("replay", help="Export an offline PTES film")
    replay.add_argument("run_directory", type=Path)
    replay.add_argument("--output", type=Path)
    replay.add_argument("--step-s", type=float, default=900)
    replay.add_argument("--latitude", type=float, default=49.12812418)
    replay.add_argument("--longitude", type=float, default=10.20565679)
    replay.add_argument("--data-only", action="store_true")
    weather = commands.add_parser(
        "import-try",
        help="Prepare local DWD TRY as weather.csv + metadata.json",
    )
    weather.add_argument("source", type=Path)
    weather.add_argument("--output", type=Path, required=True)
    solar = commands.add_parser(
        "prepare-solar", help="Offline POA transposition"
    )
    solar.add_argument("weather_csv", type=Path)
    solar.add_argument("--output", type=Path, required=True)
    solar.add_argument(
        "--model",
        choices=("legacy", "isotropic", "haydavies", "perez"),
        default="legacy",
    )
    solar.add_argument(
        "--solar-position", choices=("spa", "noaa"), default="spa"
    )
    solar.add_argument(
        "--dni-policy",
        choices=("extraterrestrial_cap", "cosine_floor"),
        default="extraterrestrial_cap",
    )
    solar.add_argument("--samples-per-hour", type=int, default=12)
    for name in (
        "latitude-deg",
        "longitude-deg",
        "tilt-deg",
        "azimuth-deg",
        "albedo",
    ):
        solar.add_argument("--" + name, type=float, required=True)
    for command in (run, modular_commands[1]):
        command.add_argument(
            "--export-profile", choices=("summary", "selected", "full")
        )
        command.add_argument("--export-max-points", type=int)
        for selector in ("component", "group", "channel"):
            command.add_argument(
                "--export-" + selector,
                action="append",
                dest="export_" + selector + "s",
            )
        command.add_argument(
            "--plots", choices=("overview", "detailed", "debug")
        )
        command.add_argument(
            "--plot-renderer",
            choices=("plotly", "matplotlib"),
        )
        duration_options = command.add_mutually_exclusive_group()
        duration_options.add_argument(
            "--duration-s", type=float, help="Validated short-run override"
        )
        duration_options.add_argument("--duration", help="Short run, e.g. 12h")
        command.add_argument("--profile", action="store_true")
        command.add_argument("--profiler", choices=("pyinstrument",))
    benchmark = commands.add_parser(
        "compare-numerics", help="Run benchmark YAML"
    )
    benchmark.add_argument("benchmark", type=Path)
    benchmark.add_argument("--output", type=Path, required=True)
    performance = benchmark.add_mutually_exclusive_group()
    performance.add_argument("--performance-reference", type=Path)
    performance.add_argument("--record-performance-reference", type=Path)
    benchmark.add_argument("--warning-fraction", type=float, default=0.1)
    benchmark.add_argument("--regression-fraction", type=float, default=0.2)
    reference = commands.add_parser(
        "compare-reference", help="Compare saved results with external data"
    )
    reference.add_argument("run_directory", type=Path)
    reference.add_argument("--reference", type=Path, required=True)
    reference.add_argument("--mapping", type=Path)
    reference.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "compare-reference":
            from enersyslab.reference_comparison import compare_reference

            print(
                compare_reference(
                    args.run_directory,
                    args.reference,
                    mapping=args.mapping,
                    output=args.output,
                )
            )
            return 0
        if args.command == "compare-numerics":
            if args.performance_reference or args.record_performance_reference:
                from enersyslab.performance_regression import run_performance

                report = run_performance(
                    args.benchmark,
                    args.output,
                    args.performance_reference
                    or args.record_performance_reference,
                    record=bool(args.record_performance_reference),
                    warning=args.warning_fraction,
                    limit=args.regression_fraction,
                )
                return report["exit_status"]
            from enersyslab.numerical_benchmark import run_benchmark

            report = run_benchmark(args.benchmark, args.output)
            return int(
                any(
                    not r["passed"]
                    for w in report["windows"].values()
                    for r in w["runs"].values()
                )
            )
        if args.command in (
            "validate",
            "simulate",
            "validate-modular",
            "simulate-modular",
        ):
            from enersyslab.modular_config import read_yaml

            raw = read_yaml(args.scenario)
            if args.command.endswith("-modular") or (
                isinstance(raw, dict) and "modular_version" in raw
            ):
                from enersyslab.modular_tooling import modular_command

                return modular_command(args)
        if args.command == "replay":
            from enersyslab.replay import export_replay

            path = export_replay(
                args.run_directory,
                output=args.output,
                step_s=args.step_s,
                latitude=args.latitude,
                longitude=args.longitude,
                data_only=args.data_only,
            )
            print(f"Wrote {path}")
            return 0
        if args.command == "plot":
            from enersyslab.plotting import plot_run

            paths = plot_run(
                args.run_directory,
                relative_time=args.relative_time,
                output=args.output,
                start_s=args.start_s,
                end_s=args.end_s,
                show=args.show,
                format=args.format,
                renderer=args.renderer,
                profile=args.profile,
                components=args.components,
                groups=args.groups,
                channels=args.channels,
                raw_channels=args.raw_channels,
                max_points=args.max_points,
                full_resolution=args.full_resolution,
            )
            print(
                f"Wrote {len(paths)} plots"
                + (f" to {paths[0].parent}" if paths else "")
            )
            return 0
        if args.command == "prepare-solar":
            from enersyslab.solar import Geometry, prepare_solar

            geometry = Geometry.model_validate(
                {
                    key: getattr(args, key)
                    for key in (
                        "latitude_deg",
                        "longitude_deg",
                        "tilt_deg",
                        "azimuth_deg",
                        "albedo",
                    )
                }
            )
            prepare_solar(
                args.weather_csv,
                args.output,
                geometry,
                model=args.model,
                solar_position=args.solar_position,
                dni_policy=args.dni_policy,
                samples_per_hour=args.samples_per_hour,
            )
            return 0
        if args.command == "import-try":
            from enersyslab.weather import import_try

            provider = import_try(args.source, args.output)
            print(f"Imported {len(provider.hours)} hours to {args.output}")
            return 0
        duration = None
        if args.command == "simulate":
            from enersyslab.diagnostics.duration import parse_duration

            duration = (
                parse_duration(args.duration)
                if args.duration is not None
                else args.duration_s
            )
            if args.profiler and not args.profile:
                raise ValueError("--profiler requires --profile")
        if args.command == "simulate" and args.profile:
            from enersyslab.diagnostics.runner import run_profiled

            balances = run_profiled(args, duration)
        else:
            plant, scenario = load_configuration(
                args.scenario, initial_state_from=args.initial_state_from
            )
        if args.command == "simulate" and not args.profile:
            from enersyslab.diagnostics.duration import override_duration
            from enersyslab.simulation import build_simulation

            configured_duration = scenario.duration_s
            scenario = override_duration(scenario, duration)
            from enersyslab.result_processing import apply_cli_requests

            apply_cli_requests(scenario, args)
            runtime = build_simulation(plant, scenario)
            runtime.manifest["run_overrides"] = {
                "duration_s": duration,
                "configured_target_duration_s": configured_duration,
                "initial_state_from": (
                    str(args.initial_state_from)
                    if args.initial_state_from
                    else None
                ),
            }
            balances = runtime.run().export(args.output)
        if args.command == "simulate":
            from enersyslab.run_summary import failed_checks, summary_lines

            print("\n".join(summary_lines(balances, args.output)))
            return 1 if failed_checks(balances) else 0

    except (OSError, ValueError, yaml.YAMLError) as exc:
        kind = {
            "import-try": "TRY input",
            "plot": "Saved results",
            "compare-reference": "Reference comparison",
            "replay": "Saved replay results",
        }.get(args.command, "Configuration")
        print(f"{kind} invalid: {exc}", file=sys.stderr)
        return 1
    print(
        f"Configuration valid: {len(plant.components)} components, "
        f"{len(plant.connections)} connections, {scenario.duration_s:g} s"
    )
    return 0
