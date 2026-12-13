"""C1 external-model contract and thin PathSim interval coordinator.

No plant identities or control/routing policy belong in these adapters.
Explicit support is deliberately limited to the constructed, pinned fixture.
"""

import copy
import hashlib
import pickle
from dataclasses import dataclass
from importlib.metadata import version

import numpy as np
from thermal_energy_storage_model import (
    ConstantAmbientLoss,
    Port,
    StorageConfig,
    StorageInputs,
    ThermalStorage1D,
)

from enersyslab.experiments.interval_contract import (
    Exchange,
    HeldBoundary,
    NumericalCapabilities,
)


@dataclass(frozen=True)
class Design:
    """SI immutable design for two coincident top/bottom point connections."""

    volume_m3: float = 1.0
    height_m: float = 2.0
    layers: int = 6
    density_kg_per_m3: float = 1000.0
    cp_j_per_kg_k: float = 4180.0
    solver: str = "explicit"


@dataclass
class Candidate:
    """Private complete external object graph plus integrated exchanges."""

    owner: object
    generation: int
    model: object
    result: object
    withdrawal_means_k: tuple[float, float]
    exchange: Exchange
    substeps: int
    boundary: HeldBoundary
    dt_s: float
    active: bool = True

    @property
    def end_time_s(self):
        return self.result.state.time

    @property
    def endpoint_observations_k(self):
        state = self.result.state
        return state.T_top + 273.15, state.T_bottom + 273.15


class ExternalTES:
    """PathSim-independent model wrapper; full copies isolate mutable caches.

    Immutable design is separate from committed model/numerical state. The
    fixture's construction fixes point diffusors, upwind, constant properties,
    no headspace/exchanger, and zero ambient loss. Unknown pins fail closed.
    """

    def __init__(self, design=Design()):
        if version("thermal-energy-storage-1d") != "2.1.0":
            raise ValueError("Unaudited TES-1D version")
        if design.solver not in ("explicit", "implicit"):
            raise ValueError("Unsupported integration method")
        self.design = design
        self.capabilities = NumericalCapabilities(
            design.solver, design.solver == "explicit"
        )
        self.reset()

    def reset(self):
        d = self.design
        self.model = ThermalStorage1D(
            StorageConfig(
                volume=d.volume_m3,
                height=d.height_m,
                n_nodes=d.layers,
                rho=d.density_kg_per_m3,
                cp=d.cp_j_per_kg_k,
                solver=d.solver,
                advection_scheme="upwind",
                lambda_fluid=0.6,
                lambda_eff_factor=1.0,
                loss_model=ConstantAmbientLoss(0, 20),
            )
        )
        self.state = self.model.initialize(np.linspace(60, 30, d.layers))
        self.owner = object()
        self.generation = 0
        self.copies = self.advances = 0
        self.energy_j = self.loss_j = 0.0
        self._configuration = pickle.dumps(self.model.config)

    def observe(self):
        """Instantaneous layer observations, never interval fluid means."""
        return self.state.T_top + 273.15, self.state.T_bottom + 273.15

    def fingerprint(self):
        return hashlib.sha256(
            pickle.dumps(
                (
                    self.model,
                    self.state,
                    self.energy_j,
                    self.loss_j,
                )
            )
        ).hexdigest()

    def trial(self, dt, boundary, *, explicit_single=False):
        """No mutation of committed physical fields or numerical caches."""
        if not np.isfinite(dt) or dt <= 0:
            raise ValueError("A finite positive interval is required")
        if pickle.dumps(self.model.config) != self._configuration:
            raise ValueError("Unsupported mutated external configuration")
        # One deepcopy preserves aliases within, but none across, candidates.
        model, state = copy.deepcopy((self.model, self.state))
        self.copies += 1
        net, inlet = (
            boundary.net_mass_flow_kg_per_s,
            boundary.inlet_temperature_k,
        )
        height = self.design.height_m
        ports = (
            [
                Port(z=height, m_dot=net, T_in=inlet - 273.15),
                Port(z=0, m_dot=-net),
            ]
            if net > 0
            else [
                Port(z=0, m_dot=-net, T_in=inlet - 273.15),
                Port(z=height, m_dot=net),
            ]
            if net < 0
            else []
        )
        substeps = (
            model._required_substeps(state, dt, ports, [])
            if self.design.solver == "explicit"
            else 1
        )
        if explicit_single and (
            self.design.solver != "explicit" or substeps != 1
        ):
            raise ValueError(
                "Explicit coupling requires a verified single step"
            )
        result = model.step(state, dt, StorageInputs(ports=ports))
        self.advances += 1
        upper, lower = self.observe()
        mass = (dt * net, -dt * net)
        energy = (0.0, 0.0)
        cp = self.design.cp_j_per_kg_k
        if net:
            withdrawal = result.port_temperatures[1] + 273.15
            if net > 0:
                lower = withdrawal
                energy = (dt * net * cp * inlet, -dt * net * cp * lower)
            else:
                upper = withdrawal
                energy = (dt * net * cp * upper, -dt * net * cp * inlet)
        exchange = Exchange(mass, energy, dt * result.Q_loss)
        delta = model.get_stored_energy(result.state) - (
            model.get_stored_energy(state)
        )
        residual = delta - sum(energy) + exchange.loss_j
        if abs(residual) > 1e-3 + 1e-8 * max(abs(delta), abs(sum(energy))):
            raise ValueError("External internal conservation gate failed")
        return Candidate(
            self.owner,
            self.generation,
            model,
            result,
            (upper, lower),
            exchange,
            substeps,
            boundary,
            dt,
        )

    def commit(self, candidate):
        if (
            not candidate.active
            or candidate.owner is not self.owner
            or (candidate.generation != self.generation)
        ):
            raise ValueError("Foreign or stale external candidate")
        # Transfer ownership; coordinator never exposes candidates as signals.
        self.model, self.state = candidate.model, candidate.result.state
        self.energy_j += sum(candidate.exchange.enthalpy_j)
        self.loss_j += candidate.exchange.loss_j
        self.generation += 1
        candidate.active = False

    def discard(self, candidate):
        """Discard by dropping the caller's reference; no committed writes."""
        if candidate is not None and candidate.owner is not self.owner:
            raise ValueError("Foreign external candidate")
        if candidate is not None:
            candidate.active = False
