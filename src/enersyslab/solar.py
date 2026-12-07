"""Offline hourly isotropic transposition; no geometry in runtime queries."""

import csv
import hashlib
import json
from math import cos, pi, radians, sin
from pathlib import Path

from pydantic import Field

from enersyslab.config import Contract
from enersyslab.models import collector_power, heated_outlet
from enersyslab.weather import WeatherProvider


def potential_collector_outlet(
    parameters, irradiance, inlet_k, ambient_k, nominal_flow, cp, admission=1.0
):
    """Steady outlet at nominal flow, also when the real pump is stopped.

    This zero-capacity startup proxy is not a stagnation temperature. It uses
    the same efficiency and curtailment as the flowing collector model.
    """
    power = (
        collector_power(parameters, irradiance, inlet_k, ambient_k) * admission
    )
    return heated_outlet(inlet_k, power, nominal_flow, cp), power


class Geometry(Contract):
    latitude_deg: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude_deg: float = Field(ge=-180, le=180, allow_inf_nan=False)
    tilt_deg: float = Field(ge=0, le=90, allow_inf_nan=False)
    azimuth_deg: float = Field(ge=0, le=360, allow_inf_nan=False)
    albedo: float = Field(ge=0, le=1, allow_inf_nan=False)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sun_vector(t, latitude_deg, longitude_deg):
    """NOAA approximate sun vector at seconds since Jan 1, fixed MEZ."""
    day, hour_of_day = t // 86400, (t % 86400) / 3600
    gamma = 2 * pi / 365 * (day + (hour_of_day - 12) / 24)
    decl = (
        0.006918
        - 0.399912 * cos(gamma)
        + 0.070257 * sin(gamma)
        - 0.006758 * cos(2 * gamma)
        + 0.000907 * sin(2 * gamma)
        - 0.002697 * cos(3 * gamma)
        + 0.00148 * sin(3 * gamma)
    )
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * cos(gamma)
        - 0.032077 * sin(gamma)
        - 0.014615 * cos(2 * gamma)
        - 0.040849 * sin(2 * gamma)
    )
    angle = radians(
        (hour_of_day * 60 + eqtime + 4 * longitude_deg - 60) / 4 - 180
    )
    lat = radians(latitude_deg)
    east = -cos(decl) * sin(angle)
    north = cos(lat) * sin(decl) - sin(lat) * cos(decl) * cos(angle)
    up = sin(lat) * sin(decl) + cos(lat) * cos(decl) * cos(angle)
    return east, north, up


def plane_irradiance(hour, geometry):
    """NOAA approximate midpoint sun vector, isotropic sky/ground.

    Azimuth clockwise from north. DNI reconstruction uses cos(zenith)>=0.1
    as a declared low-sun regularization. B remains horizontal input.
    """
    east, north, up = sun_vector(
        hour.temperature_time_s, geometry.latitude_deg, geometry.longitude_deg
    )
    tilt, az = map(radians, (geometry.tilt_deg, geometry.azimuth_deg))
    incidence = (
        east * sin(tilt) * sin(az)
        + north * sin(tilt) * cos(az)
        + up * cos(tilt)
    )
    direct = hour.direct_horizontal_w_per_m2
    diffuse = hour.diffuse_horizontal_w_per_m2
    beam = direct * max(0.0, incidence) / max(up, 0.1) if up > 0 else 0.0
    return (
        beam
        + diffuse * (1 + cos(tilt)) / 2
        + (direct + diffuse) * geometry.albedo * (1 - cos(tilt)) / 2
    )


def prepare_solar(weather_csv: Path, output: Path, geometry: Geometry):
    weather = WeatherProvider.from_csv(weather_csv)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["interval_start_s", "poa_w_per_m2"])
        writer.writerows(
            (h.interval_start_s, plane_irradiance(h, geometry))
            for h in weather.hours
        )
    metadata = {
        "method": "NOAA-midpoint/isotropic-v1; fixed MEZ; cos floor 0.1",
        "geometry": geometry.model_dump(),
        "weather_sha256": sha256(weather_csv),
        "solar_sha256": sha256(output),
        "radiation_policy": "hourly interval mean held constant",
    }
    output.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )


def load_solar(path: Path, weather: WeatherProvider, weather_path=None):
    import math

    metadata = json.loads(path.with_suffix(".metadata.json").read_text())
    Geometry.model_validate(metadata["geometry"])
    if metadata["solar_sha256"] != sha256(path):
        raise ValueError("Prepared solar checksum mismatch; prepare again")
    if weather_path is not None and metadata["weather_sha256"] != sha256(
        weather_path
    ):
        raise ValueError("Prepared solar belongs to different weather")
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["interval_start_s", "poa_w_per_m2"]:
            raise ValueError("Invalid prepared solar columns")
        rows = list(reader)
    if len(rows) != len(weather.hours):
        raise ValueError("Solar/weather coverage mismatch")
    values = []
    for i, row in enumerate(rows):
        value = float(row["poa_w_per_m2"])
        if (
            float(row["interval_start_s"]) != i * 3600
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError("Invalid prepared solar interval/value")
        values.append(value)
    return tuple(values)
