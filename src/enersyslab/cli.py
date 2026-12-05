"""Command-line configuration validation and simulation."""

import argparse
import json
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
    args = parser.parse_args(argv)
    try:
        plant, scenario = load_configuration(args.scenario)
        if args.command == "simulate":
            from enersyslab.simulation import build_simulation

            balances = (
                build_simulation(plant, scenario).run().export(args.output)
            )
            print(json.dumps(balances, indent=2))
            return (
                0
                if all(item["within_tolerance"] for item in balances.values())
                else 1
            )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Configuration invalid: {exc}", file=sys.stderr)
        return 1
    print(
        f"Configuration valid: {len(plant.components)} components, "
        f"{len(plant.connections)} connections, {scenario.duration_s:g} s"
    )
    return 0
