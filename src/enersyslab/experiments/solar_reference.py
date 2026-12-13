"""Validated isolated D2 YAML fixture, separate from production schemas."""

from math import pi
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from enersyslab.dynamic_solar import (
    DynamicCollector,
    DynamicPipe,
    DynamicSolarCircuit,
)
from enersyslab.pipes import ThermalPipe
from enersyslab.solar_control import SampledSolarConfig, SampledSolarController
from enersyslab.solar_operating_point import NativeCollector, SolarCircuit


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Plant(StrictModel):
    area_m2: float = Field(gt=0)
    eta_0: float = Field(ge=0, le=1)
    a1_w_per_m2_k: float = Field(ge=0)
    a2_w_per_m2_k2: float = Field(ge=0)
    collector_capacity_j_per_m2_k: float = Field(gt=0)
    pipe_length_m: float = Field(gt=0)
    pipe_linear_loss_w_per_m_k: float = Field(ge=0)
    pipe_inner_diameter_m: float = Field(gt=0)
    pipe_cells: int = Field(ge=1)


class Scenario(StrictModel):
    duration_s: float = Field(gt=0)
    initial_temperature_deg_c: float = Field(gt=-273.15)
    sample_period_s: float = Field(gt=0)
    max_dt_s: float = Field(gt=0)
    relative_tolerance: float = Field(gt=0)


class Reference(StrictModel):
    version: int = Field(ge=1, le=1)
    plant: Plant
    controls: SampledSolarConfig
    scenario: Scenario

    def models(self):
        p = self.plant
        collector = NativeCollector(
            dict(
                reference_area_m2=p.area_m2,
                reference_area_basis="aperture",
                eta_0=p.eta_0,
                a1_w_per_m2_k=p.a1_w_per_m2_k,
                a2_w_per_m2_k2=p.a2_w_per_m2_k2,
            )
        )
        pipe = ThermalPipe(
            p.pipe_length_m, p.pipe_linear_loss_w_per_m_k, 293.15
        )
        dp = DynamicPipe(
            p.pipe_length_m * pi * p.pipe_inner_diameter_m**2 / 4,
            p.pipe_length_m * p.pipe_linear_loss_w_per_m_k,
            p.pipe_cells,
        )
        dynamic = DynamicSolarCircuit(
            DynamicCollector(
                p.area_m2,
                p.eta_0,
                p.a1_w_per_m2_k,
                p.a2_w_per_m2_k2,
                p.area_m2 * p.collector_capacity_j_per_m2_k,
            ),
            dp,
            dp,
        )
        return SolarCircuit(collector, pipe, pipe), dynamic

    @property
    def controller(self):
        return SampledSolarController(self.controls)


def load_reference(path):
    return Reference.model_validate(yaml.safe_load(Path(path).read_text()))
