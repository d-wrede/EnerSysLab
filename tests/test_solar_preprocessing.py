"""Synthetic transposition invariants and historical/runtime compatibility."""

import csv
import json
from dataclasses import asdict

import numpy as np
import pytest

from enersyslab.models import collector_effective_irradiance
from enersyslab.solar import (
    Geometry,
    load_solar,
    plane_irradiance,
    prepare_solar,
)
from enersyslab.weather import WeatherHour, WeatherProvider

pytest.importorskip("pvlib")
from enersyslab.solar_preprocessing import Transposition, transpose  # noqa: E402

GEOMETRY = Geometry(
    latitude_deg=49.12812418,
    longitude_deg=10.20565679,
    tilt_deg=30,
    azimuth_deg=180,
    albedo=0.2,
)


def weather(count=24, direct=100, diffuse=50):
    return WeatherProvider(
        tuple(
            WeatherHour(
                i * 3600,
                (i + 1) * 3600,
                i * 3600 + 1800,
                283.15,
                direct,
                diffuse,
            )
            for i in range(count)
        )
    )


def write_weather(path, provider):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=asdict(provider.hours[0]))
        writer.writeheader()
        writer.writerows(asdict(h) for h in provider.hours)


@pytest.mark.parametrize("model", ["isotropic", "haydavies", "perez"])
@pytest.mark.parametrize("tilt", [0, 30, 90])
def test_finite_nonnegative_components_and_horizontal_identity(model, tilt):
    data = transpose(
        weather(),
        GEOMETRY.model_copy(update={"tilt_deg": tilt}),
        Transposition(model=model),
    ).columns
    for key, values in data.items():
        assert np.isfinite(values).all(), key
        if key.endswith("w_per_m2"):
            assert (values >= 0).all(), key
    np.testing.assert_allclose(
        data["poa_w_per_m2"],
        data["beam_w_per_m2"]
        + data["sky_diffuse_w_per_m2"]
        + data["ground_reflected_w_per_m2"],
    )
    if tilt == 0:
        np.testing.assert_allclose(data["sky_diffuse_w_per_m2"], 50)
        np.testing.assert_allclose(data["ground_reflected_w_per_m2"], 0)
        np.testing.assert_allclose(
            data["poa_w_per_m2"]
            + data["unresolved_direct_horizontal_w_per_m2"],
            150,
        )


@pytest.mark.parametrize("model", ["isotropic", "haydavies", "perez"])
def test_dark_night_and_overcast_twilight(model):
    options = Transposition(model=model)
    dark = transpose(weather(direct=0, diffuse=0), GEOMETRY, options)
    np.testing.assert_array_equal(dark.columns["poa_w_per_m2"], 0)
    overcast = transpose(weather(direct=0), GEOMETRY, options)
    np.testing.assert_array_equal(overcast.columns["beam_w_per_m2"], 0)
    expected = 50 * (1 + np.cos(np.radians(30))) / 2
    assert overcast.columns["sky_diffuse_w_per_m2"][0] == pytest.approx(
        expected
    )


def test_low_sun_cap_and_partial_sunset_hour():
    # January 1 at this site: 16:00..17:00 spans geometric sunset.
    source = weather(direct=20)
    midpoint = transpose(
        source, GEOMETRY, Transposition(model="isotropic", samples_per_hour=1)
    ).columns
    interval = transpose(source, GEOMETRY, Transposition(model="isotropic"))
    c = interval.columns
    assert midpoint["solar_elevation_deg"][16] < 0
    assert midpoint["beam_w_per_m2"][16] == 0
    assert c["beam_w_per_m2"][16] > 0
    assert c["dni_w_per_m2"].max() < 1420
    assert c["unresolved_direct_horizontal_w_per_m2"][0] == 20
    assert c["beam_w_per_m2"][0] == 0
    # Wherever the cap is inactive, horizontal B is exactly reconstructed.
    assert c["unresolved_direct_horizontal_w_per_m2"][12] < 1e-10
    high = transpose(weather(direct=2000), GEOMETRY, Transposition())
    assert high.columns["dni_w_per_m2"].max() < 1420
    assert high.columns["unresolved_direct_horizontal_w_per_m2"][12] > 0


def test_legacy_and_pvlib_isotropic_control():
    options = Transposition(
        model="isotropic",
        solar_position="noaa",
        dni_policy="cosine_floor",
        samples_per_hour=1,
    )
    source = weather()
    result = transpose(source, GEOMETRY, options)
    for i, hour in enumerate(source.hours):
        legacy = plane_irradiance(hour, GEOMETRY)
        assert result.columns["poa_w_per_m2"][i] == pytest.approx(
            legacy, abs=1e-10
        )
        assert result.columns["incidence_angle_deg"][i] == pytest.approx(
            legacy.incidence_angle_deg, abs=1e-10
        )


def test_fixed_mez_midpoints_and_no_dst(monkeypatch):
    import pvlib

    original = pvlib.solarposition.get_solarposition
    captured = []

    def capture(times, *args, **kwargs):
        captured.append(times)
        return original(times, *args, **kwargs)

    monkeypatch.setattr(pvlib.solarposition, "get_solarposition", capture)
    transpose(
        weather(count=24 * 366 - 24),
        GEOMETRY,
        Transposition(model="isotropic", samples_per_hour=1),
    )
    times = captured[0]
    assert str(times[0]) == "2001-01-01 00:30:00+01:00"
    assert str(times[-1]) == "2001-12-31 23:30:00+01:00"
    assert all(t.utcoffset().total_seconds() == 3600 for t in times)
    assert np.all(np.diff(times.as_unit("ns").asi8) == 3600 * 10**9)


def test_prepared_extended_roundtrip_and_single_iam(tmp_path):
    source = weather(direct=0)
    path = tmp_path / "weather.csv"
    solar_path = tmp_path / "solar.csv"
    write_weather(path, source)
    prepare_solar(path, solar_path, GEOMETRY, model="perez")
    loaded = load_solar(solar_path, source, path)
    expected = transpose(source, GEOMETRY, Transposition())
    for value, beam, diffuse, angle in zip(
        loaded,
        expected.columns["beam_w_per_m2"],
        expected.columns["diffuse_w_per_m2"],
        expected.columns["incidence_angle_deg"],
        strict=True,
    ):
        assert value.beam_w_per_m2 == beam
        assert value.diffuse_w_per_m2 == diffuse
        assert value.incidence_angle_deg == angle
        assert collector_effective_irradiance(
            {"iam_diffuse": 0.93}, value
        ) == (pytest.approx(beam + 0.93 * diffuse))
    metadata = json.loads(solar_path.with_suffix(".metadata.json").read_text())
    assert metadata["transposition"]["model"] == "perez"
    assert metadata["pvlib_version"]


def test_default_legacy_file_is_unchanged(tmp_path):
    path = tmp_path / "weather.csv"
    source = weather()
    write_weather(path, source)
    prepare_solar(path, tmp_path / "legacy.csv", GEOMETRY)
    loaded = load_solar(tmp_path / "legacy.csv", source, path)
    assert tuple(map(float, loaded)) == tuple(
        float(plane_irradiance(h, GEOMETRY)) for h in source.hours
    )
    with (tmp_path / "legacy.csv").open() as stream:
        assert len(next(csv.reader(stream))) == 5


def test_cli_selects_model(tmp_path):
    from enersyslab.cli import main

    path = tmp_path / "weather.csv"
    write_weather(path, weather())
    args = [
        "prepare-solar",
        str(path),
        "--output",
        str(tmp_path / "solar.csv"),
        "--model",
        "haydavies",
    ]
    for key, value in GEOMETRY.model_dump().items():
        args.extend(["--" + key.replace("_", "-"), str(value)])
    assert main(args) == 0
    assert (
        json.loads((tmp_path / "solar.metadata.json").read_text())[
            "transposition"
        ]["model"]
        == "haydavies"
    )


def test_invalid_options():
    with pytest.raises(ValueError):
        Transposition(samples_per_hour=0)
    with pytest.raises(ValueError):
        Transposition(model="legacy")
    with pytest.raises(ValueError):
        Transposition(model="unsupported")


@pytest.mark.parametrize("model", ["isotropic", "haydavies", "perez"])
def test_tilted_noon_matches_pvlib_oracle(model):
    import pandas as pd
    import pvlib

    result = transpose(
        weather(direct=100, diffuse=50),
        GEOMETRY,
        Transposition(model=model, samples_per_hour=1),
    ).columns
    time = pd.DatetimeIndex([pd.Timestamp("2001-01-01 12:30", tz="Etc/GMT-1")])
    position = pvlib.solarposition.get_solarposition(
        time,
        GEOMETRY.latitude_deg,
        GEOMETRY.longitude_deg,
        pressure=0,
        altitude=0,
    )
    zenith = position.zenith.to_numpy()
    expected = pvlib.irradiance.get_total_irradiance(
        30,
        180,
        zenith,
        position.azimuth.to_numpy(),
        100 / np.cos(np.radians(zenith)),
        150,
        50,
        dni_extra=pvlib.irradiance.get_extra_radiation(time),
        albedo=0.2,
        model=model,
    )
    for key, oracle in (
        ("beam_w_per_m2", "poa_direct"),
        ("sky_diffuse_w_per_m2", "poa_sky_diffuse"),
        ("ground_reflected_w_per_m2", "poa_ground_diffuse"),
    ):
        assert result[key][12] == pytest.approx(
            float(np.asarray(expected[oracle]).ravel()[0])
        )
