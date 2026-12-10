"""Run analytical two-header boundaries from isolated, validated YAML.

Usage: uv run --locked python examples/thermal_junctions/reference.py \
examples/thermal_junctions/boundaries.yaml
"""

import json
import sys
from pathlib import Path

import yaml
from pydantic import Field

from enersyslab.config import Contract, NonNegative, Water
from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import ThermalJunction
from enersyslab.units import convert_values, quantity


class Mode(Contract):
    name: str = Field(min_length=1)
    charge_kg_per_s: NonNegative
    discharge_kg_per_s: NonNegative


class Boundaries(Contract):
    medium: str = Field(min_length=1)
    properties: Water
    charge_supply_deg_c: float = Field(gt=-273.15, allow_inf_nan=False)
    discharge_return_deg_c: float = Field(gt=-273.15, allow_inf_nan=False)
    storage_upper_deg_c: float = Field(gt=-273.15, allow_inf_nan=False)
    storage_lower_deg_c: float = Field(gt=-273.15, allow_inf_nan=False)
    modes: list[Mode] = Field(min_length=1)


def main(path):
    boundaries = Boundaries.model_validate(
        yaml.safe_load(Path(path).read_text())
    )
    junction = ThermalJunction(boundaries.medium, boundaries.properties)
    _, temperature_unit = quantity("temperature_k")
    _, power_unit = quantity("power_w")
    for mode in boundaries.modes:
        result = two_header_storage(
            junction,
            mode.charge_kg_per_s,
            mode.discharge_kg_per_s,
            temperature_unit.to_si(boundaries.charge_supply_deg_c),
            temperature_unit.to_si(boundaries.discharge_return_deg_c),
            temperature_unit.to_si(boundaries.storage_upper_deg_c),
            temperature_unit.to_si(boundaries.storage_lower_deg_c),
        )
        print(
            json.dumps(
                {
                    "mode": mode.name,
                    "hot_deg_c": convert_values(
                        result.hot.mixed_temperature_k, temperature_unit
                    ),
                    "cold_deg_c": convert_values(
                        result.cold.mixed_temperature_k, temperature_unit
                    ),
                    "storage_kg_per_s": result.storage_mass_flow_kg_per_s,
                    "storage_kw": power_unit.to_display(
                        result.storage_power_w
                    ),
                    "charge_kw": power_unit.to_display(result.charge_power_w),
                    "discharge_kw": power_unit.to_display(
                        result.discharge_power_w
                    ),
                    "balance_residual_w": (
                        result.storage_power_w
                        - result.charge_power_w
                        + result.discharge_power_w
                    ),
                }
            )
        )


if __name__ == "__main__":
    main(sys.argv[1])
