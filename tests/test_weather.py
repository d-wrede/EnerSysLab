"""Synthetic offline weather tests: no external files or downloads."""

import csv
import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from enersyslab.cli import main
from enersyslab.weather import WeatherProvider, import_try

FIXTURE = Path(__file__).parent / "fixtures/weather/synthetic_try.dat"


def test_round_trip_and_time_reference(tmp_path):
    provider = import_try(FIXTURE, tmp_path, expected_hours=3)
    assert WeatherProvider.from_csv(tmp_path / "weather.csv") == provider
    with (tmp_path / "weather.csv").open() as stream:
        row = next(csv.DictReader(stream))
    assert float(row["temperature_deg_c"]) == 0
    assert "temperature_k" not in row
    first = provider.hours[0]
    assert first.interval_start_s == 0
    assert first.interval_end_s == 3600
    assert first.temperature_time_s == 1800
    assert provider.at(0).temperature_k == 273.15
    assert provider.at(1800).temperature_k == 273.15
    assert provider.at(3600).temperature_k == pytest.approx(278.15)
    assert provider.at(5400).temperature_k == 283.15
    assert provider.at(10799).temperature_k == 273.15
    metadata = json.loads((tmp_path / "metadata.json").read_text())
    assert (
        metadata["source"]["sha256"]
        == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    )
    assert metadata["time"]["utc_offset"] == "+01:00"
    assert metadata["time"]["daylight_saving"] is False
    assert metadata["complete_year"] is False


def test_held_irradiance_conserves_both_components(tmp_path):
    provider = import_try(FIXTURE, tmp_path, expected_hours=3)
    for i, hour in enumerate(provider.hours):
        # Irregular subhour intervals including exact hour boundaries.
        offsets = [0, 1, 299, 900, 1799, 2700, 3599, 3600]
        energy_b = energy_d = 0
        for start, end in zip(offsets[:-1], offsets[1:], strict=True):
            value = provider.at(i * 3600 + start)
            energy_b += value.direct_horizontal_w_per_m2 * (end - start)
            energy_d += value.diffuse_horizontal_w_per_m2 * (end - start)
        assert energy_b == hour.direct_horizontal_w_per_m2 * 3600
        assert energy_d == hour.diffuse_horizontal_w_per_m2 * 3600
    assert provider.at(3599.999).direct_horizontal_w_per_m2 == 10
    assert provider.at(3600).direct_horizontal_w_per_m2 == 100
    # Out-of-order solver trials must not affect subsequent results.
    initial = provider.at(0)
    provider.at(8000)
    provider.at(3600)
    assert provider.at(0) == initial
    for time in [-1, 10800, float("nan"), float("inf")]:
        with pytest.raises(ValueError, match="coverage"):
            provider.at(time)


@pytest.mark.parametrize(
    "mutation, message",
    [
        ("duplicate", "Duplicate hours: 1.*missing hours: 1"),
        ("first", "missing hours: 1"),
        ("last", "missing hours: 1"),
        ("order", "chronological"),
        ("hour0", "HH must"),
        ("nan", "Nonfinite"),
        ("negative", "negative irradiance"),
        ("leap", "day is out of range"),
        ("grid", "Grid coordinates"),
    ],
)
def test_bad_source_is_rejected_without_output(tmp_path, mutation, message):
    lines = FIXTURE.read_text().splitlines()
    if mutation == "duplicate":
        lines[-1] = lines[-2]
    elif mutation == "first":
        del lines[3]
    elif mutation == "last":
        del lines[-1]
    elif mutation == "order":
        lines[-1], lines[-2] = lines[-2], lines[-1]
    else:
        fields = lines[-1].split()
        if mutation == "hour0":
            fields[4] = "0"
        elif mutation == "nan":
            fields[5] = "nan"
        elif mutation == "negative":
            fields[12] = "-1"
        elif mutation == "leap":
            fields[2:4] = ["2", "29"]
        elif mutation == "grid":
            fields[0] = "4015500"
        lines[-1] = " ".join(fields)
    source = tmp_path / "bad.dat"
    source.write_text("\n".join(lines))
    output = tmp_path / "prepared"
    with pytest.raises(ValueError, match=message):
        import_try(source, output, expected_hours=3)
    assert not output.exists()


def test_full_year_cli_and_default_completeness(tmp_path, capsys):
    assert (
        main(
            [
                "import-try",
                str(FIXTURE),
                "--output",
                str(tmp_path / "incomplete"),
            ]
        )
        == 1
    )
    assert "missing hours: 8757" in capsys.readouterr().err
    source = tmp_path / "year.dat"
    header = FIXTURE.read_text().splitlines()[:3]
    rows = []
    for i in range(8760):
        date = datetime(2001, 1, 1) + timedelta(hours=i)
        rows.append(
            f"4014500 2491500 {date.month} {date.day} "
            f"{date.hour + 1} 0 1000 180 2 4 5 80 10 20 300 -350 0"
        )
    source.write_text("\n".join(header + rows))
    output = tmp_path / "year"
    assert main(["import-try", str(source), "--output", str(output)]) == 0
    provider = WeatherProvider.from_csv(output / "weather.csv")
    assert provider.duration_s == 365 * 86400
    assert provider.hours[23].interval_end_s == 86400
    assert provider.hours[24].interval_start_s == 86400
    assert provider.hours[-1].temperature_time_s == 365 * 86400 - 1800


def test_prepared_grid_is_validated(tmp_path):
    provider = import_try(FIXTURE, tmp_path, expected_hours=3)
    with pytest.raises(ValueError, match="contiguous"):
        WeatherProvider((replace(provider.hours[0], interval_end_s=4000),))
    with pytest.raises(ValueError, match="finite"):
        WeatherProvider(
            (replace(provider.hours[0], temperature_k=float("nan")),)
        )
