"""Run the common D2 solar assembly through its validated YAML entry point."""

import argparse
import json
from pathlib import Path

from enersyslab.experiments.solar_comparison import (
    build_comparison,
    summarize,
    synthetic_provider,
)
from enersyslab.experiments.solar_reference import load_reference

parser = argparse.ArgumentParser()
parser.add_argument("scenario", type=Path)
parser.add_argument("--variant", choices=list("ABCD"), default="C")
args = parser.parse_args()
reference = load_reference(args.scenario)
s = reference.scenario
circuit, dynamic = reference.models()
run = build_comparison(
    args.variant,
    circuit,
    dynamic,
    synthetic_provider,
    period_s=s.sample_period_s,
    max_dt_s=s.max_dt_s,
    controller=reference.controller,
    initial_temperature_k=s.initial_temperature_deg_c + 273.15,
    tolerance=s.relative_tolerance,
)
run.simulation.run(s.duration_s, reset=True)
print(json.dumps(summarize(run), indent=2))
