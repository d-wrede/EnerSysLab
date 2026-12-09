"""Offline DWD TRY import and stateless weather queries (no PathSim)."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from enersyslab.units import convert_document, quantity

COLUMNS = [
    "RW",
    "HW",
    "MM",
    "DD",
    "HH",
    "t",
    "p",
    "WR",
    "WG",
    "N",
    "x",
    "RF",
    "B",
    "D",
    "A",
    "E",
    "IL",
]
YEAR_HOURS = 8760
HANDBOOK = {
    "title": "Ortsgenaue Testreferenzjahre von Deutschland",
    "edition": "July 2017",
    "printed_pages": [6, 8, 10],
    "sha256": (
        "069204206afcb8eb8b555d8f7b49d92851114a6941324b4f18f613fbd095fda7"
    ),
    "url": "https://www.bbsr.bund.de/BBSR/DE/forschung/programme/zb/"
    "Auftragsforschung/5EnergieKlimaBauen/2013/testreferenzjahre/"
    "try-handbuch.pdf?__blob=publicationFile&v=6",
}
TIME_CONVENTION = {
    "origin": "January 1 00:00 MEZ of an abstract 365-day year",
    "utc_offset": "+01:00",
    "daylight_saving": False,
    "source_hour_labels": "1..24; HH=24 ends the labelled day",
    "radiation_intervals": "[interval_start_s, interval_end_s)",
    "temperature_timestamp": "HH minus 1800 s",
    "temperature_interpolation": "linear; constant outside sample centres",
    "radiation_interpolation": "preceding-hour mean, held constant",
    "outside_coverage": "error; no automatic annual repetition",
}


@dataclass(frozen=True)
class WeatherHour:
    interval_start_s: float
    interval_end_s: float
    temperature_time_s: float
    temperature_k: float
    direct_horizontal_w_per_m2: float
    diffuse_horizontal_w_per_m2: float


@dataclass(frozen=True)
class Weather:
    temperature_k: float
    direct_horizontal_w_per_m2: float
    diffuse_horizontal_w_per_m2: float


@dataclass(frozen=True)
class WeatherProvider:
    """Immutable hourly data; query seconds since January 1 00:00 MEZ.

    Coverage is [0, duration_s). Temperature is linear between half-hour
    centres and constant over the outer half hours. Radiation is right
    continuous at hour boundaries. Queries never advance mutable state.
    """

    hours: tuple[WeatherHour, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "hours", tuple(self.hours))
        if not self.hours:
            raise ValueError("Weather data is empty")
        for i, hour in enumerate(self.hours):
            if not all(math.isfinite(v) for v in asdict(hour).values()):
                raise ValueError("Weather values must be finite")
            if (
                hour.interval_start_s != i * 3600
                or hour.interval_end_s != (i + 1) * 3600
                or hour.temperature_time_s != i * 3600 + 1800
            ):
                raise ValueError("Weather intervals must be contiguous hours")
            if (
                hour.temperature_k <= 0
                or min(
                    hour.direct_horizontal_w_per_m2,
                    hour.diffuse_horizontal_w_per_m2,
                )
                < 0
            ):
                raise ValueError("Invalid temperature or negative irradiance")

    @property
    def duration_s(self) -> float:
        return self.hours[-1].interval_end_s

    def at(self, time_s: float) -> Weather:
        if not math.isfinite(time_s) or not 0 <= time_s < self.duration_s:
            raise ValueError(f"Time outside weather coverage: {time_s}")
        hour = self.hours[int(time_s // 3600)]
        position = (time_s - 1800) / 3600
        left = max(0, min(math.floor(position), len(self.hours) - 1))
        right = min(left + 1, len(self.hours) - 1)
        fraction = max(0.0, min(position - left, 1.0))
        temperature = self.hours[left].temperature_k + fraction * (
            self.hours[right].temperature_k - self.hours[left].temperature_k
        )
        return Weather(
            temperature,
            hour.direct_horizontal_w_per_m2,
            hour.diffuse_horizontal_w_per_m2,
        )

    @classmethod
    def from_csv(cls, path: str | Path) -> WeatherProvider:
        """Read °C (or legacy K); validate the hourly grid in SI."""
        with Path(path).open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            fields = list(WeatherHour.__dataclass_fields__)
            if reader.fieldnames not in (
                fields,
                [quantity(c)[0] for c in fields],
            ):
                raise ValueError("Unsupported weather CSV columns")
            return cls(
                tuple(
                    WeatherHour(
                        **convert_document(
                            {key: float(value) for key, value in row.items()},
                            to_si=True,
                        )
                    )
                    for row in reader
                )
            )


def import_try(
    source: str | Path,
    output: str | Path,
    *,
    expected_hours: int = YEAR_HOURS,
) -> WeatherProvider:
    """Validate TRY and write weather.csv + metadata.json without networking.

    Default requires a complete non-leap year. A shorter January prefix may
    be requested explicitly for synthetic fixtures, never inferred from data.
    Source bytes and the complete header are preserved in provenance.
    """
    if not 1 <= expected_hours <= YEAR_HOURS:
        raise ValueError("expected_hours must be in 1..8760")
    source, output = Path(source), Path(output)
    raw = source.read_bytes()
    lines = raw.decode("ascii").splitlines()
    try:
        delimiter = next(
            i for i, line in enumerate(lines) if line.strip() == "***"
        )
    except StopIteration as exc:
        raise ValueError("TRY header delimiter *** missing") from exc
    header = lines[: delimiter + 1]
    if not any(line.split() == COLUMNS for line in header):
        raise ValueError("Unsupported TRY column order")
    hours: list[WeatherHour] = []
    indices: list[int] = []
    grid = None
    # Calendar arithmetic only; not an observed year.
    epoch = datetime(2001, 1, 1)
    for number, line in enumerate(lines[delimiter + 1 :], delimiter + 2):
        fields = line.split()
        try:
            if len(fields) != len(COLUMNS):
                raise ValueError("Expected 17 columns")
            values = list(map(float, fields))
            if not all(math.isfinite(value) for value in values):
                raise ValueError("Nonfinite TRY value")
            rw, hw, month, day, hour = map(int, fields[:5])
            if not 1 <= hour <= 24:
                raise ValueError("HH must be in 1..24")
            date = datetime(2001, month, day)
            index = (date - epoch).days * 24 + hour - 1
            if not 0 <= index < expected_hours:
                raise ValueError("Hour outside requested calendar coverage")
            if grid is None:
                grid = (rw, hw)
            if grid != (rw, hw):
                raise ValueError("Grid coordinates change within TRY")
            hours.append(
                WeatherHour(
                    index * 3600,
                    (index + 1) * 3600,
                    index * 3600 + 1800,
                    values[5] + 273.15,
                    values[12],
                    values[13],
                )
            )
            indices.append(index)
        except ValueError as exc:
            raise ValueError(f"TRY line {number}: {exc}") from exc
    seen: set[int] = set()
    duplicates: set[int] = set()
    for index in indices:
        if index in seen:
            duplicates.add(index)
        seen.add(index)
    missing = set(range(expected_hours)) - seen
    if duplicates or missing:

        def labels(items: set[int]) -> list[str]:
            return [
                (epoch + timedelta(hours=i)).strftime("%m-%d %H:00")
                for i in sorted(items)[:8]
            ]

        raise ValueError(
            f"Duplicate hours: {len(duplicates)} {labels(duplicates)}; "
            f"missing hours: {len(missing)} {labels(missing)} "
            "(labels are interval starts in MEZ)"
        )
    if indices != sorted(indices):
        raise ValueError("TRY hours are out of chronological order")
    provider = WeatherProvider(tuple(hours))
    # All validation completes before creating any output.
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "weather.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=list(convert_document(asdict(hours[0])))
        )
        writer.writeheader()
        writer.writerows(convert_document(asdict(hour)) for hour in hours)
    metadata = {
        "schema_version": "0.2",
        "source": {
            "provider": "Deutscher Wetterdienst (DWD)",
            "product_url": "https://www.dwd.de/DE/leistungen/"
            "testreferenzjahre/testreferenzjahre.html",
            "path": str(source),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "header": "\n".join(header),
            "crs": "EPSG:3034",
            "easting_m": grid[0],
            "northing_m": grid[1],
        },
        "format_reference": HANDBOOK,
        "time": TIME_CONVENTION,
        "row_count": len(hours),
        "duration_s": provider.duration_s,
        "complete_year": expected_hours == YEAR_HOURS,
        "columns": {
            name: (
                "°C"
                if name == "temperature_deg_c"
                else "W/m2"
                if name.endswith("w_per_m2")
                else "s"
            )
            for name in convert_document(asdict(hours[0]))
        },
        "conversion": {
            "temperature": "t (degrees Celsius); runtime converts to K",
            "direct_horizontal": "B (not DNI)",
            "diffuse_horizontal": "D",
        },
        "csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
    }
    (output / "metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return provider
