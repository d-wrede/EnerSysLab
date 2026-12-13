"""Experimental two-connection thermal contract, independent of any engine."""

from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass(frozen=True)
class NumericalCapabilities:
    """Explicit limitations; no external LTE estimate or adaptive selection."""

    method: str
    internal_substeps: bool
    error_estimate: bool = False
    outlet_semantics: str = "mass-weighted held-interval withdrawal mean"


@dataclass(frozen=True)
class HeldBoundary:
    """Positive net flow enters upper connection, negative enters lower."""

    net_mass_flow_kg_per_s: float
    inlet_temperature_k: float

    def __post_init__(self):
        if not np.isfinite(self.net_mass_flow_kg_per_s) or (
            not np.isfinite(self.inlet_temperature_k)
            or self.inlet_temperature_k <= 0
        ):
            raise ValueError("Invalid held SI boundary")


@dataclass(frozen=True)
class GroupBoundary:
    """Stable member ordering for one joint held communication interval."""

    members: tuple[HeldBoundary, ...]

    @property
    def net_mass_flow_kg_per_s(self):
        return tuple(b.net_mass_flow_kg_per_s for b in self.members)

    @property
    def inlet_temperature_k(self):
        return tuple(b.inlet_temperature_k for b in self.members)


@dataclass(frozen=True)
class Exchange:
    """Stable upper/lower IDs, signed into storage; h=cp*T_K."""

    mass_kg: tuple[float, ...]
    enthalpy_j: tuple[float, ...]
    loss_j: float


@dataclass(frozen=True)
class AssemblyEvaluation:
    """Independent connected-component claims and actual interface closure.

    Power and residual tuples use stable assembly-owned interface ordering.
    Residuals are actual transported power minus component power, signed into
    the external model; separate entries must never cancel an acceptance gate.
    """

    boundary: HeldBoundary | GroupBoundary
    interface_k: tuple[float, ...]
    powers_w: tuple[float, ...]
    interface_residuals_w: tuple[float, ...]
    member_powers_w: tuple[float, ...] = ()


class IntervalCandidate(Protocol):
    """Public trial observations and exchanges at the integration boundary."""

    end_time_s: float
    endpoint_observations_k: tuple[float, ...]
    withdrawal_means_k: tuple[float, ...]
    exchange: Exchange
    substeps: int
    boundary: HeldBoundary | GroupBoundary


class ThermalIntervalModel(Protocol):
    """Minimal thermal interval contract; no PathSim or plant dependency.

    Candidates own complete private physical/numerical state. The coordinator
    reads their endpoint, observations and exchange, never TES internals.
    """

    energy_j: float
    loss_j: float

    def reset(self) -> None: ...
    def observe(self) -> tuple[float, ...]: ...
    def trial(
        self,
        dt: float,
        boundary: HeldBoundary | GroupBoundary,
        *,
        explicit_single: bool = False,
    ) -> IntervalCandidate: ...
    def prepare_commit(self, candidate: IntervalCandidate) -> object: ...
    def _install_commit(
        self, candidate: IntervalCandidate, prepared: object
    ) -> None: ...
    def commit(self, candidate: IntervalCandidate) -> None: ...
    def discard(self, candidate: IntervalCandidate | None) -> None: ...
