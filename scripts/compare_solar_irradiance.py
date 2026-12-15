"""C5b offline irradiation comparison; never runs a plant simulation."""

import argparse
import csv
import json
import platform
from pathlib import Path
from time import perf_counter

import numpy as np
import yaml

from enersyslab.models import collector_effective_irradiance
from enersyslab.solar import Geometry, PlaneIrradiance, prepare_solar, sha256
from enersyslab.solar_preprocessing import Transposition, transpose
from enersyslab.weather import WeatherProvider

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "projects/schloss_tempelhof/preprocessing/solar_70_c5b.yaml"


def variants():
    """One-factor controls followed by diffuse models and quadrature check."""
    fixed = dict(
        solar_position="noaa", dni_policy="cosine_floor", samples_per_hour=1
    )
    return {
        "legacy": Transposition(model="legacy", **fixed),
        "isotropic_noaa_floor": Transposition(model="isotropic", **fixed),
        "isotropic_spa_floor": Transposition(
            model="isotropic", dni_policy="cosine_floor", samples_per_hour=1
        ),
        "isotropic_spa_cap": Transposition(
            model="isotropic", samples_per_hour=1
        ),
        "isotropic": Transposition(model="isotropic"),
        "haydavies": Transposition(model="haydavies"),
        "perez": Transposition(model="perez"),
        "perez_60": Transposition(model="perez", samples_per_hour=60),
    }


def effective(parameters, beam, diffuse, angle):
    shape = beam.shape
    values = [
        collector_effective_irradiance(parameters, PlaneIrradiance(b, d, a))
        for b, d, a in zip(
            beam.ravel(), diffuse.ravel(), angle.ravel(), strict=True
        )
    ]
    return np.array(values).reshape(shape)


def compare(config_path, output=None, weather_csv=None):
    config = yaml.safe_load(config_path.read_text())
    base = config_path.resolve().parent
    weather_path = weather_csv or (base / config["weather_csv"]).resolve()
    output = output or (base / config["output"]).resolve()
    plant_path = (base / config["plant"]).resolve()
    plant = yaml.safe_load(plant_path.read_text())
    parameters = plant["components"][config["collector"]]["parameters"]
    area = parameters["reference_area_m2"]
    geometry = Geometry.model_validate(config["geometry"])
    preferred = Transposition.model_validate(config["preferred"])
    if preferred != variants()["perez"]:
        raise ValueError(
            "Update comparison variants when changing preferred policy"
        )
    weather = WeatherProvider.from_csv(weather_path)
    if len(weather.hours) != 8760:
        raise ValueError("Comparison requires exactly one non-leap year")
    output.mkdir(parents=True, exist_ok=True)
    monthly_hours = np.repeat(
        np.arange(1, 13),
        np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]) * 24,
    )
    results, timings, metadata, preparation_timings = {}, {}, {}, {}
    start_total = perf_counter()
    for name, options in variants().items():
        start = perf_counter()
        transposed = transpose(weather, geometry, options)
        c = transposed.columns
        data = {
            "ghi": np.array(
                [
                    h.direct_horizontal_w_per_m2
                    + h.diffuse_horizontal_w_per_m2
                    for h in weather.hours
                ]
            ),
            "beam": c["beam_w_per_m2"],
            "sky_diffuse": c["sky_diffuse_w_per_m2"],
            "ground": c["ground_reflected_w_per_m2"],
            "poa": c["poa_w_per_m2"],
            "effective": effective(
                parameters,
                c["beam_w_per_m2"],
                c["diffuse_w_per_m2"],
                c["incidence_angle_deg"],
            ),
            "effective_sampled": effective(
                parameters,
                transposed.beam_samples,
                transposed.diffuse_samples,
                transposed.angle_samples,
            ).mean(axis=1),
            "unresolved_horizontal_beam": c[
                "unresolved_direct_horizontal_w_per_m2"
            ],
        }
        results[name] = data
        # Produce actual loadable files as well as comparison arrays.
        preparation_start = perf_counter()
        prepare_solar(
            weather_path,
            output / f"{name}.csv",
            geometry,
            **options.model_dump(),
        )
        preparation_timings[name] = perf_counter() - preparation_start
        timings[name] = perf_counter() - start
        metadata[name] = transposed.metadata
        if name == "isotropic_spa_cap":
            elevation = c["solar_elevation_deg"]
    rows = []
    for name, data in results.items():
        for month in range(13):
            period = (
                monthly_hours == month if month else np.ones(8760, dtype=bool)
            )
            masks = {
                "all": period,
                "low_sun_0_to_10_deg": period
                & (elevation > 0)
                & (elevation < 10),
                "midpoint_below_horizon": period & (elevation <= 0),
            }
            for subset, mask in masks.items():
                for metric, values in data.items():
                    value = float(values[mask].sum() / 1000)
                    reference = float(
                        results["legacy"][metric][mask].sum() / 1000
                    )
                    delta = value - reference
                    rows.append(
                        {
                            "variant": name,
                            "month": month,
                            "subset": subset,
                            "metric": metric,
                            "hours": int(mask.sum()),
                            "kwh_per_m2": value,
                            "mwh_field": value * area / 1000,
                            "delta_kwh_per_m2": delta,
                            "delta_mwh_field": delta * area / 1000,
                            "delta_percent": 100 * delta / reference
                            if reference
                            else "",
                        }
                    )
    with (output / "comparison.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "weather_sha256": sha256(weather_path),
        "plant_sha256": sha256(plant_path),
        "config_sha256": sha256(config_path),
        "script_sha256": sha256(Path(__file__)),
        "implementation_sha256": {
            name: sha256(ROOT / name)
            for name in (
                "src/enersyslab/solar.py",
                "src/enersyslab/solar_preprocessing.py",
                "src/enersyslab/models.py",
                "uv.lock",
            )
        },
        "geometry": geometry.model_dump(),
        "area_m2": area,
        "iam": {k: v for k, v in parameters.items() if k.startswith("iam_")},
        "python": platform.python_version(),
        "platform": platform.platform(),
        "variants": metadata,
        "variant_elapsed_s": timings,
        "preparation_elapsed_s": preparation_timings,
        "total_elapsed_s": perf_counter() - start_total,
        "timing_scope": (
            "transpose + IAM comparison + repeated file preparation; "
            "warm imports"
        ),
        "annual": {
            name: {key: float(v.sum() / 1000) for key, v in data.items()}
            for name, data in results.items()
        },
        "solar_sha256": {
            name: sha256(output / f"{name}.csv") for name in results
        },
        "subset_policy": (
            "Common geometric SPA midpoint elevation; month 0 is annual"
        ),
    }
    (output / "comparison.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--weather-csv", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            compare(args.config, args.output, args.weather_csv), indent=2
        )
    )
