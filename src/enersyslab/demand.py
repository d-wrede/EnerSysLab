"""Validated hourly demand boundaries, independent of simulation engines."""

import csv
import math
from dataclasses import dataclass
from pathlib import Path

from enersyslab.units import convert_document, quantity


@dataclass(frozen=True)
class DemandHour:
    interval_start_s: float
    demand_power_w: float
    supply_temperature_k: float
    return_temperature_k: float


def load_demand(path: str | Path, hours: int) -> tuple[DemandHour, ...]:
    """Read kW/°C (or legacy W/K) and validate hourly coverage in SI."""
    with Path(path).open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        fields = list(DemandHour.__dataclass_fields__)
        if reader.fieldnames not in (fields, [quantity(c)[0] for c in fields]):
            raise ValueError("Unsupported demand CSV columns")
        rows = tuple(
            DemandHour(
                **convert_document(
                    {k: float(v) for k, v in row.items()}, to_si=True
                )
            )
            for row in reader
        )
    if len(rows) != hours:
        raise ValueError("Demand must match weather hourly coverage")
    for i, row in enumerate(rows):
        if not (
            all(math.isfinite(v) for v in vars(row).values())
            and row.interval_start_s == i * 3600
            and row.demand_power_w >= 0
            and 0 < row.return_temperature_k < row.supply_temperature_k
        ):
            raise ValueError(f"Invalid demand boundary at hour {i}")
    return rows
