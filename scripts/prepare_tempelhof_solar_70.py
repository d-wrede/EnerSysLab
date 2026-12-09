"""Prepare the provisional Tempelhof load and south/30 degree solar forcing.

Uses only local TRY weather and tracked aggregate assumptions. No private
presentation, network access or site measurements are required.
"""

import argparse
import calendar
import csv
import json
from pathlib import Path

import numpy as np
import yaml

from enersyslab.solar import Geometry, prepare_solar, sha256
from enersyslab.weather import WeatherProvider

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WEATHER = (
    ROOT
    / "data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr"
    / "weather.csv"
)
DEFAULT_ASSUMPTIONS = (
    ROOT / "projects/schloss_tempelhof/inputs/tempelhof_solar_70.yaml"
)


def prepare(weather_csv, assumptions_path, output):
    assumptions = yaml.safe_load(assumptions_path.read_text())
    weather = WeatherProvider.from_csv(weather_csv)
    if len(weather.hours) != 8760:
        raise ValueError("Reference profile requires a complete non-leap year")
    monthly = np.asarray(assumptions["monthly_demand_mwh"], dtype=float)
    if (
        monthly.shape != (12,)
        or not np.isfinite(monthly).all()
        or (monthly <= 0).any()
    ):
        raise ValueError("Expected twelve positive finite monthly energies")
    monthly *= assumptions["annual_demand_mwh"] / monthly.sum()
    ambient = np.array([h.temperature_k - 273.15 for h in weather.hours])
    degree = np.maximum(assumptions["heating_limit_deg_c"] - ambient, 0)
    weights = (
        assumptions["shape_base_kw"]
        + assumptions["shape_heat_loss_kw_per_k"] * degree
    )
    powers = np.empty(8760)
    start = 0
    for month, energy in enumerate(monthly, 1):
        end = start + calendar.monthrange(2001, month)[1] * 24
        powers[start:end] = weights[start:end] / weights[start:end].sum()
        powers[start:end] *= energy * 1e6  # MWh / one hour -> W
        start = end
    minimum, maximum = (
        assumptions[k]
        for k in ("return_minimum_deg_c", "return_maximum_deg_c")
    )
    span = (
        assumptions["heating_limit_deg_c"]
        - assumptions["return_design_outdoor_deg_c"]
    )
    returns = np.clip(
        maximum - degree * (maximum - minimum) / span, minimum, maximum
    )
    output.mkdir(parents=True, exist_ok=True)
    path = output / "tempelhof_solar_70_demand.csv"
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "interval_start_s",
                "demand_power_kw",
                "supply_temperature_deg_c",
                "return_temperature_deg_c",
            ]
        )
        writer.writerows(
            (
                i * 3600,
                float(power) / 1000,
                assumptions["supply_temperature_deg_c"],
                float(returns[i]),
            )
            for i, power in enumerate(powers)
        )
    prepare_solar(
        weather_csv,
        output / "solar_south_30.csv",
        Geometry.model_validate(assumptions["solar_geometry"]),
    )
    metadata = {
        "source": assumptions["source"],
        "weather_sha256": sha256(weather_csv),
        "assumptions_sha256": sha256(assumptions_path),
        "preparation_script_sha256": sha256(Path(__file__)),
        "demand_sha256": sha256(path),
        "monthly_demand_mwh": monthly.tolist(),
        "annual_demand_mwh": float(powers.sum() / 1e6),
        "time": "Hourly interval means, Jan 1 00:00 MEZ; no DST; 365 days",
        "shape": "base + heating slope * max(heating limit - TRY hour T, 0); "
        "normalize independently within each month",
        "return": "clip(Tmax - degree*(Tmax-Tmin)/(limit-design), Tmin, Tmax)",
        "assumptions": assumptions,
    }
    path.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weather-csv", type=Path, default=DEFAULT_WEATHER)
    parser.add_argument(
        "--assumptions", type=Path, default=DEFAULT_ASSUMPTIONS
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_WEATHER.parent)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.weather_csv, args.assumptions, args.output), indent=2
        )
    )
