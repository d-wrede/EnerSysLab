"""Transactional adapter for the existing constant-power mixed tank law.

As in the legacy routed runtime, ideal exchangers impose held thermal powers.
The exchanges are charge/discharge heat, not absolute water enthalpy.
"""

from dataclasses import dataclass
from math import expm1
from types import SimpleNamespace

import numpy as np

from enersyslab.experiments.external_interval import Candidate
from enersyslab.experiments.interval_contract import Exchange


@dataclass(frozen=True)
class BufferBoundary:
    charge_power_w: float
    discharge_power_w: float
    ambient_temperature_k: float
    net_mass_flow_kg_per_s: float = 0.0
    inlet_temperature_k: float = 293.15


@dataclass(frozen=True)
class BufferState:
    temperatures: np.ndarray
    time: float

    @property
    def T_top(self):
        return float(self.temperatures[0])

    @property
    def T_bottom(self):
        return self.T_top


class BufferModel:
    """Result-tool view of a single uniform inventory, in TES adapter units."""

    def __init__(self, tank):
        self.tank = tank
        self._V_nodes = np.array([tank.volume_m3])
        self.config = SimpleNamespace(
            geometry=SimpleNamespace(V_nodes=lambda layers: self._V_nodes)
        )

    def get_stored_energy(self, state):
        return self.tank.capacity_j_per_k * state.T_top


class AnalyticBuffer:
    """Pure analytical candidates, installed only by the common barrier."""

    def __init__(self, tank, initial_temperature_k):
        self.model = BufferModel(tank)
        self.initial_temperature_k = initial_temperature_k
        self.design = SimpleNamespace(
            volume_m3=tank.volume_m3,
            layers=1,
            parameters={"model": "mixed_water_tank"},
        )
        self.reset()

    def reset(self):
        self.state = BufferState(
            np.array([self.initial_temperature_k - 273.15]), 0.0
        )
        self.owner = object()
        self.generation = 0
        self.energy_j = self.loss_j = 0.0
        self.copies = self.advances = self.internal_substeps = 0

    def observe(self):
        return (self.state.T_top + 273.15,) * 2

    def fingerprint(self):
        return self.state.time, self.observe(), self.energy_j, self.loss_j

    def trial(self, dt, boundary, *, explicit_single=False):
        if (
            not np.isfinite(dt)
            or dt <= 0
            or not all(
                np.isfinite(v)
                for v in (
                    boundary.charge_power_w,
                    boundary.discharge_power_w,
                    boundary.ambient_temperature_k,
                )
            )
        ):
            raise ValueError("Invalid analytical buffer boundary")
        tank = self.model.tank
        power = boundary.charge_power_w - boundary.discharge_power_w
        final = tank.constant_power_temperature(
            dt, self.observe()[0], power, boundary.ambient_temperature_k
        )
        state = BufferState(np.array([final - 273.15]), self.state.time + dt)
        tau = tank.ua_w_per_k * dt / tank.capacity_j_per_k
        factor = -expm1(-tau) / tau if tau else 1.0
        # Mean of the exact constant-power trajectory. A short series avoids
        # cancellation in the small-tau source term.
        source_factor = (
            0.5 - tau / 6 + tau**2 / 24 - tau**3 / 120
            if abs(tau) < 1e-3
            else (1 - factor) / tau
        )
        mean_lift = (
            self.observe()[0] - boundary.ambient_temperature_k
        ) * factor + power * dt / tank.capacity_j_per_k * source_factor
        loss = tank.ua_w_per_k * dt * mean_lift
        self.advances += 1
        return Candidate(
            self.owner,
            self.generation,
            self.model,
            SimpleNamespace(state=state),
            self.observe(),
            Exchange(
                (0.0, 0.0),
                (
                    dt * boundary.charge_power_w,
                    -dt * boundary.discharge_power_w,
                ),
                loss,
            ),
            0,
            boundary,
            dt,
        )

    def prepare_commit(self, candidate):
        if (
            not candidate.active
            or candidate.owner is not self.owner
            or candidate.generation != self.generation
            or not np.isfinite(candidate.dt_s)
            or candidate.dt_s <= 0
            or not np.isfinite(candidate.end_time_s)
            or abs(candidate.end_time_s - self.state.time - candidate.dt_s)
            > 1e-10
        ):
            raise ValueError("Foreign or stale analytical buffer candidate")
        state = candidate.result.state
        if candidate.exchange.mass_kg != (0.0, 0.0):
            raise ValueError("Analytical buffer exchanges heat without mass")
        energy = sum(candidate.exchange.enthalpy_j)
        delta = self.model.get_stored_energy(state) - (
            self.model.get_stored_energy(self.state)
        )
        loss = candidate.exchange.loss_j
        boundary = candidate.boundary
        expected = candidate.dt_s * np.array(
            (boundary.charge_power_w, -boundary.discharge_power_w)
        )
        if not np.all(np.isfinite((*candidate.exchange.enthalpy_j, loss))) or (
            np.max(
                np.abs(np.asarray(candidate.exchange.enthalpy_j) - expected)
            )
            > 1e-3 + 1e-8 * np.max(np.abs(expected))
        ):
            raise ValueError("Analytical buffer exchange gate failed")
        tolerance = 1e-3 + 1e-8 * max(abs(delta), abs(energy))
        if not np.isfinite(delta) or abs(delta - energy + loss) > tolerance:
            raise ValueError("Analytical buffer conservation gate failed")
        return state, self.energy_j + energy, self.loss_j + loss

    def _install_commit(self, candidate, prepared):
        self.state, self.energy_j, self.loss_j = prepared
        self.generation += 1
        candidate.active = False

    def commit(self, candidate):
        self._install_commit(candidate, self.prepare_commit(candidate))

    def discard(self, candidate):
        if candidate is not None:
            if candidate.owner is not self.owner:
                raise ValueError("Foreign analytical buffer candidate")
            candidate.active = False
