"""Command-line configuration validation."""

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
    args = parser.parse_args(argv)
    try:
        plant, scenario = load_configuration(args.scenario)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Configuration invalid: {exc}", file=sys.stderr)
        return 1
    print(
        f"Configuration valid: {len(plant.components)} components, "
        f"{len(plant.connections)} connections, {scenario.duration_s:g} s"
    )
    return 0
