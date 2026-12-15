"""Optional pvlib transposition, imported only by offline preparation tools."""

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd
import pvlib
from pydantic import Field, model_validator

from enersyslab.config import Contract
from enersyslab.solar import plane_irradiance, sun_vector


class Transposition(Contract):
    model: Literal["legacy", "isotropic", "haydavies", "perez"] = "perez"
    solar_position: Literal["spa", "noaa"] = "spa"
    dni_policy: Literal["extraterrestrial_cap", "cosine_floor"] = (
        "extraterrestrial_cap"
    )
    samples_per_hour: int = Field(default=12, ge=1, le=120)

    @model_validator(mode="after")
    def legacy_is_fixed(self):
        if self.model == "legacy" and (
            self.solar_position != "noaa"
            or self.dni_policy != "cosine_floor"
            or self.samples_per_hour != 1
        ):
            raise ValueError(
                "Legacy requires NOAA, cosine_floor and one sample"
            )
        return self


@dataclass
class Transposed:
    columns: dict
    metadata: dict
    beam_samples: np.ndarray
    diffuse_samples: np.ndarray
    angle_samples: np.ndarray


def transpose(weather, geometry, options):
    """Integrate constant hourly DNI over positive geometric solar elevation.

    B is a horizontal interval mean. Infer constant hourly DNI from mean
    positive cos(zenith), capped at extraterrestrial normal irradiance. Report
    the unresolved horizontal B instead of moving it into diffuse radiation.
    DHI remains the supplied mean, including twilight. Geometry uses a
    non-leap 2001 calendar, fixed UTC+1, no DST and unrefracted zenith.
    """
    count, samples = len(weather.hours), options.samples_per_hour
    times_s = np.arange(count)[:, None] * 3600 + (
        np.arange(samples)[None, :] + 0.5
    ) * (3600 / samples)
    times = pd.DatetimeIndex(
        pd.Timestamp("2001-01-01", tz="Etc/GMT-1")
        + pd.to_timedelta(times_s.ravel(), unit="s")
    )
    if options.solar_position == "spa":
        position = pvlib.solarposition.get_solarposition(
            times,
            geometry.latitude_deg,
            geometry.longitude_deg,
            altitude=0,
            pressure=0,
            method="nrel_numpy",
        )
        zenith = position.zenith.to_numpy().reshape(count, samples)
        azimuth = position.azimuth.to_numpy().reshape(count, samples)
        up = np.cos(np.radians(zenith))
    else:
        vectors = np.array(
            [
                sun_vector(t, geometry.latitude_deg, geometry.longitude_deg)
                for t in times_s.ravel()
            ]
        )
        up = vectors[:, 2].reshape(count, samples)
        zenith = np.degrees(np.arccos(np.clip(up, -1, 1)))
        azimuth = np.degrees(np.arctan2(vectors[:, 0], vectors[:, 1]))
        azimuth = azimuth.reshape(count, samples) % 360
    angle = pvlib.irradiance.aoi(
        geometry.tilt_deg, geometry.azimuth_deg, zenith, azimuth
    )
    direct = np.array([h.direct_horizontal_w_per_m2 for h in weather.hours])
    diffuse = np.array([h.diffuse_horizontal_w_per_m2 for h in weather.hours])
    ghi = direct + diffuse
    extra = np.asarray(pvlib.irradiance.get_extra_radiation(times))
    extra = extra.reshape(count, samples)
    positive_up = np.maximum(up, 0)
    mean_up = positive_up.mean(axis=1)
    denominator = (
        np.maximum(mean_up, 0.1)
        if options.dni_policy == "cosine_floor"
        else mean_up
    )
    dni = np.divide(
        direct, denominator, out=np.zeros(count), where=denominator > 0
    )
    if options.dni_policy == "extraterrestrial_cap":
        dni = np.minimum(dni, extra.min(axis=1))
    sample_dni = np.where(up > 0, dni[:, None], 0)
    beam = sample_dni * np.maximum(np.cos(np.radians(angle)), 0)
    ground = np.broadcast_to(
        pvlib.irradiance.get_ground_diffuse(
            geometry.tilt_deg, ghi, albedo=geometry.albedo
        )[:, None],
        beam.shape,
    ).copy()
    sky_isotropic = np.broadcast_to(
        pvlib.irradiance.isotropic(geometry.tilt_deg, diffuse)[:, None],
        beam.shape,
    ).copy()
    if options.model in ("legacy", "isotropic"):
        sky = sky_isotropic
    else:
        # Never pass below-horizon geometry into anisotropic formulae. Their
        # airmass/projection ratios are undefined there; retain measured DHI
        # with isotropic twilight sky instead of deleting it or producing NaN.
        sky = sky_isotropic.copy()
        dhi = np.broadcast_to(diffuse[:, None], beam.shape)
        # Perez clearness is undefined for DHI=DNI=0. Zero supplied DHI has
        # exactly zero sky irradiance; do not evaluate empirical coefficients.
        daylight = (up > 0) & (dhi > 0)
        airmass = pvlib.atmosphere.get_relative_airmass(zenith[daylight])
        result = pvlib.irradiance.get_total_irradiance(
            geometry.tilt_deg,
            geometry.azimuth_deg,
            zenith[daylight],
            azimuth[daylight],
            sample_dni[daylight],
            np.broadcast_to(ghi[:, None], beam.shape)[daylight],
            dhi[daylight],
            dni_extra=extra[daylight],
            airmass=airmass,
            albedo=geometry.albedo,
            model=options.model,
            model_perez="allsitescomposite1990",
        )
        sky[daylight] = result["poa_sky_diffuse"]
    if geometry.tilt_deg == 0:
        # Enforce the horizontal identity even where empirical anisotropic
        # formulae bound the zenith denominator near the horizon.
        sky = np.broadcast_to(diffuse[:, None], beam.shape).copy()
    mean_beam = beam.mean(axis=1)
    # The existing runtime has one angle/hour. Preserve optical independence:
    # this angle depends on geometry/beam, never on an IAM curve.
    mean_angle = np.divide(
        (beam * angle).sum(axis=1),
        beam.sum(axis=1),
        out=angle.mean(axis=1),
        where=beam.sum(axis=1) > 0,
    )
    if options.model == "legacy":
        legacy = [plane_irradiance(h, geometry) for h in weather.hours]
        mean_beam = np.array([p.beam_w_per_m2 for p in legacy])
        mean_angle = np.array([p.incidence_angle_deg for p in legacy])
        beam = mean_beam[:, None]
        angle = mean_angle[:, None]
    mean_sky, mean_ground = sky.mean(axis=1), ground.mean(axis=1)
    mean_diffuse = mean_sky + mean_ground
    if options.model == "legacy":
        # Match the historical summation order bit for bit.
        mean_diffuse = np.array([p.diffuse_w_per_m2 for p in legacy])
    columns = {
        "interval_start_s": np.arange(count) * 3600,
        "poa_w_per_m2": mean_beam + mean_diffuse,
        "beam_w_per_m2": mean_beam,
        "diffuse_w_per_m2": mean_diffuse,
        "incidence_angle_deg": mean_angle,
        "sky_diffuse_w_per_m2": mean_sky,
        "ground_reflected_w_per_m2": mean_ground,
        "dni_w_per_m2": dni,
        "solar_elevation_deg": (90 - zenith).mean(axis=1),
        "unresolved_direct_horizontal_w_per_m2": np.maximum(
            direct - dni * mean_up, 0
        ),
    }
    for key, values in columns.items():
        if not np.isfinite(values).all():
            raise ValueError(f"Nonfinite transposition output: {key}")
        if key.endswith("w_per_m2") and (values < 0).any():
            raise ValueError(f"Negative transposition output: {key}")
    return Transposed(
        columns,
        {
            "transposition": options.model_dump(),
            "pvlib_version": pvlib.__version__,
            "calendar": "2001 non-leap proxy; UTC+01:00; no DST",
            "zenith": "geometric; altitude=0 m; pressure=0 Pa (no refraction)",
            "perez_coefficients": "allsitescomposite1990",
            "angle_policy": "beam-weighted mean incidence; no IAM applied",
            "twilight_policy": "isotropic DHI where sun is below horizon",
            "dni_cap": (
                "extraterrestrial normal; retain residual B separately"
                if options.dni_policy == "extraterrestrial_cap"
                else "none; historical cosine floor 0.1"
            ),
        },
        beam,
        sky + ground,
        angle,
    )
