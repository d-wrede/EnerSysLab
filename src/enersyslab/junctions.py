"""Prescribed-flow, zero-volume mixing independent of simulation engines.

This experimental boundary evaluation extends the units/medium conventions of
``config.ModelDefinition``; it is not a second production topology registry.
"""

from dataclasses import dataclass
from math import fsum, isfinite
from typing import Protocol


class ConstantThermalProperties(Protocol):
    """Structural view of the existing config.Water property contract."""

    @property
    def density_kg_per_m3(self) -> float: ...

    @property
    def specific_heat_j_per_kg_k(self) -> float: ...


@dataclass(frozen=True)
class JunctionFlow:
    """One prescribed boundary: positive enters, negative leaves junction.

    Temperature is required only for inflow. Reversal requires the new upstream
    temperature. Supplied zero-flow temperatures are validated but ignored.
    Medium is the plant's medium key, including at inactive boundaries.
    """

    name: str
    medium: str
    mass_flow_kg_per_s: float
    temperature_k: float | None = None


@dataclass(frozen=True)
class JunctionResult:
    """No stored state; None temperature means no transported fluid."""

    mixed_temperature_k: float | None
    outlet_temperatures_k: tuple[tuple[str, float], ...]
    mass_residual_kg_per_s: float
    enthalpy_residual_w: float


@dataclass(frozen=True)
class ThermalJunction:
    """Adiabatic perfect mixing for one constant-property fluid.

    All branch flows are prescribed externally. A residual branch must be
    calculated by the assembly before evaluation; this object solves no flows.
    Tolerances only admit floating point residuals, never hide an imbalance.
    Specific enthalpy uses h=cp*T with the same reference on every branch.
    """

    medium: str
    properties: ConstantThermalProperties
    mass_tolerance_kg_per_s: float = 1e-12
    enthalpy_tolerance_w: float = 1e-7

    def __post_init__(self):
        if not self.medium:
            raise ValueError("A medium identity is required")
        for value in (
            self.properties.density_kg_per_m3,
            self.properties.specific_heat_j_per_kg_k,
        ):
            if not isfinite(value) or value <= 0:
                raise ValueError(
                    "Medium properties must be finite and positive"
                )
        for value in (
            self.mass_tolerance_kg_per_s,
            self.enthalpy_tolerance_w,
        ):
            if not isfinite(value) or value < 0:
                raise ValueError("Balance tolerances must be finite and >= 0")

    def evaluate(self, flows: tuple[JunctionFlow, ...]) -> JunctionResult:
        """Validate complete boundaries and distribute the mixed temperature.

        Even a small one-sided flow is invalid; all-zero flow alone returns
        None. An empty boundary list is invalid.
        """
        if not flows or any(not f.name for f in flows):
            raise ValueError("Named junction boundaries are required")
        if len({f.name for f in flows}) != len(flows):
            raise ValueError("Junction boundary names must be unique")
        for flow in flows:
            if flow.medium != self.medium:
                raise ValueError("Incompatible medium identity")
            if flow.mass_flow_kg_per_s is None or not isfinite(
                flow.mass_flow_kg_per_s
            ):
                raise ValueError(
                    "Every branch requires a finite prescribed flow"
                )
            temperature = flow.temperature_k
            if temperature is not None and (
                not isfinite(temperature) or temperature <= 0
            ):
                raise ValueError("Temperature must be finite and > 0 K")
            if flow.mass_flow_kg_per_s > 0 and temperature is None:
                raise ValueError("Every inflow requires upstream temperature")
        incoming = tuple(f for f in flows if f.mass_flow_kg_per_s > 0)
        outgoing = tuple(f for f in flows if f.mass_flow_kg_per_s < 0)
        residual = fsum(f.mass_flow_kg_per_s for f in flows)
        if abs(residual) > self.mass_tolerance_kg_per_s:
            raise ValueError("Junction mass balance failed")
        if not incoming and not outgoing:
            return JunctionResult(None, (), residual, 0.0)
        if not incoming or not outgoing:
            raise ValueError("Active junction requires inflow and outflow")
        total_in = fsum(f.mass_flow_kg_per_s for f in incoming)
        temperature = (
            fsum(f.mass_flow_kg_per_s * f.temperature_k for f in incoming)
            / total_in
        )
        cp = self.properties.specific_heat_j_per_kg_k
        energy_residual = cp * fsum(
            f.mass_flow_kg_per_s
            * (f.temperature_k if f.mass_flow_kg_per_s > 0 else temperature)
            for f in flows
        )
        if not isfinite(temperature) or not isfinite(energy_residual):
            raise ValueError("Junction calculation overflow")
        if abs(energy_residual) > self.enthalpy_tolerance_w:
            raise ValueError("Junction enthalpy balance failed")
        return JunctionResult(
            temperature,
            tuple((f.name, temperature) for f in outgoing),
            residual,
            energy_residual,
        )
