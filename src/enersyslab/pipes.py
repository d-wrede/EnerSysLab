"""Stationary thermal pipe independent of integration libraries."""

from dataclasses import dataclass
from functools import lru_cache
from math import expm1, isfinite


@dataclass(frozen=True)
class ThermalPipe:
    """Uniform surroundings and constant cp, without inventory or delay."""

    length_m: float
    linear_loss_w_per_m_k: float
    ambient_temperature_k: float

    def __post_init__(self):
        if not all(isfinite(v) for v in vars(self).values()):
            raise ValueError("Pipe parameters must be finite")
        if min(self.length_m, self.linear_loss_w_per_m_k) < 0:
            raise ValueError("Pipe length and loss coefficient must be >= 0")
        if self.ambient_temperature_k <= 0:
            raise ValueError("Pipe ambient temperature must be > 0 K")

    def evaluate(self, inlet_temperature_k, mass_flow_kg_per_s, cp):
        """Return outlet K and signed loss W (negative below surroundings).

        At standstill the outlet proxy equals the inlet and transported heat
        is zero. Reverse flow is unsupported; inlet follows flow direction.
        """
        if not all(
            isfinite(v) for v in (inlet_temperature_k, mass_flow_kg_per_s, cp)
        ):
            raise ValueError("Pipe inputs must be finite")
        if mass_flow_kg_per_s < 0 or cp <= 0 or inlet_temperature_k <= 0:
            raise ValueError("Require flow >= 0, cp > 0 and temperature > 0")
        if mass_flow_kg_per_s == 0:
            return inlet_temperature_k, 0.0
        conductance = mass_flow_kg_per_s * cp
        drop = (inlet_temperature_k - self.ambient_temperature_k) * -expm1(
            -self.length_m * self.linear_loss_w_per_m_k / conductance
        )
        return inlet_temperature_k - drop, conductance * drop


@lru_cache(maxsize=128)
def thermal_pipe(length_m, linear_loss_w_per_m_k, ambient_temperature_k):
    """Reuse immutable models, keyed by every physical design parameter.

    No runtime state is retained; reset does not require invalidation.
    """
    return ThermalPipe(length_m, linear_loss_w_per_m_k, ambient_temperature_k)
