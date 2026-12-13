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
    initial_temperatures_k: tuple[float, ...] | None = None
    parameters: dict | None = None
    ambient_temperature_k: float = 293.15
    ground_temperature_k: float | None = None
    ground_temperatures_k: tuple[tuple[float, ...], ...] | None = None
    far_ground_temperature_k: float | None = None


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
    construction fixes point diffusors, upwind and constant water properties.
    Geometry and losses reuse the production adapter's construction. The old
    lossless fixture remains the default. Unknown pins fail closed.
    """

    def __init__(self, design=Design()):
        if version("thermal-energy-storage-1d") != "2.1.0":
            raise ValueError("Unaudited TES-1D version")
        if design.solver not in ("explicit", "implicit"):
            raise ValueError("Unsupported integration method")
        if (design.parameters or {}).get(
            "loss_model"
        ) == "transient_ground" and design.solver != "explicit":
            raise ValueError(
                "Transient ground requires explicit TES integration"
            )
        self.design = design
        self.capabilities = NumericalCapabilities(
            design.solver, design.solver == "explicit"
        )
        self.reset()

    def reset(self):
        d = self.design
        if d.parameters is not None:
            from types import SimpleNamespace

            from enersyslab.adapters.tes_factory import create_storage

            self.model, self.state, _ = create_storage(
                d.parameters,
                SimpleNamespace(
                    density_kg_per_m3=d.density_kg_per_m3,
                    specific_heat_j_per_kg_k=d.cp_j_per_kg_k,
                ),
                d.initial_temperatures_k,
                d.ambient_temperature_k,
                ground_temperature=d.ground_temperature_k,
                ground_temperatures=d.ground_temperatures_k,
                far_ground_temperature=d.far_ground_temperature_k,
                solver=d.solver,
            )
        else:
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
            self.state = self.model.initialize(
                np.linspace(60, 30, d.layers)
                if d.initial_temperatures_k is None
                else np.asarray(d.initial_temperatures_k) - 273.15
            )
        self.owner = object()
        self.generation = 0
        self.copies = self.advances = self.internal_substeps = 0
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
        model, state = self.copy_trial_model()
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
            (self.design.parameters or {}).get("loss_model")
            == "transient_ground"
            or self.design.solver != "explicit"
            or substeps != 1
        ):
            raise ValueError(
                "Explicit coupling requires a verified single step"
            )
        result = self.advance_trial_model(
            model,
            state,
            dt,
            StorageInputs(
                ports=ports,
                T_ambient=(
                    self.design.ambient_temperature_k
                    if boundary.ambient_temperature_k is None
                    else boundary.ambient_temperature_k
                )
                - 273.15,
            ),
        )
        self.internal_substeps += substeps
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

    def copy_trial_model(self):
        """Private copy boundary exposed to optional existing profiling."""
        copied = copy.deepcopy((self.model, self.state))
        self.copies += 1
        return copied

    def advance_trial_model(self, model, state, dt, inputs):
        """External advance boundary, preserving the existing model call."""
        result = model.step(state, dt, inputs)
        self.advances += 1
        return result

    def _validate_ground(self, model, state, total_loss):
        """Use the existing ground ledger independently of water energy."""
        if (self.design.parameters or {}).get(
            "loss_model"
        ) != "transient_ground":
            return
        if not np.all(np.isfinite(state.loss_state)):
            raise ValueError("Nonfinite candidate ground state")
        air, _, stored, far, *_ = model.config.loss_model.observations(
            state.loss_state, total_loss
        )
        residual = total_loss - air - stored - far
        if not np.isfinite(residual) or abs(residual) > (
            1e-3 + 1e-8 * max(abs(total_loss), abs(air), abs(stored), abs(far))
        ):
            raise ValueError("Candidate ground conservation gate failed")

    def prepare_commit(self, candidate):
        """Validate all fallible work before a group transfers any state.

        The returned tuple is a private prepared assignment, never a signal.
        Groups are single-threaded and may not call user code between prepare
        and installation. This is an acceptance barrier, not crash recovery.
        """
        if (
            not candidate.active
            or candidate.owner is not self.owner
            or candidate.generation != self.generation
        ):
            raise ValueError("Foreign or stale external candidate")
        if (
            candidate.dt_s <= 0
            or not np.isfinite(candidate.dt_s)
            or not np.isfinite(candidate.end_time_s)
            or abs(candidate.end_time_s - self.state.time - candidate.dt_s)
            > 1e-10
        ):
            raise ValueError("Invalid candidate endpoint")
        exchange = candidate.exchange
        values = (*exchange.mass_kg, *exchange.enthalpy_j, exchange.loss_j)
        if not np.all(np.isfinite(values)):
            raise ValueError("Nonfinite candidate exchange")
        expected = candidate.dt_s * candidate.boundary.net_mass_flow_kg_per_s
        if (
            max(abs(np.asarray(exchange.mass_kg) - (expected, -expected)))
            > 1e-12
        ):
            raise ValueError("Candidate mass conservation gate failed")
        means = np.asarray(candidate.withdrawal_means_k)
        if not np.all(np.isfinite(means)) or np.any(means <= 0):
            raise ValueError("Invalid candidate withdrawal means")
        net = candidate.boundary.net_mass_flow_kg_per_s
        inlet = candidate.boundary.inlet_temperature_k
        expected_enthalpy = (
            (
                expected * self.design.cp_j_per_kg_k * inlet,
                -expected * self.design.cp_j_per_kg_k * means[1],
            )
            if net > 0
            else (
                expected * self.design.cp_j_per_kg_k * means[0],
                -expected * self.design.cp_j_per_kg_k * inlet,
            )
            if net < 0
            else (0.0, 0.0)
        )
        enthalpy = np.asarray(exchange.enthalpy_j)
        if np.any(
            abs(enthalpy - expected_enthalpy)
            > (
                1e-3
                + 1e-8 * np.maximum(abs(enthalpy), np.abs(expected_enthalpy))
            )
        ):
            raise ValueError("Candidate port enthalpy gate failed")
        delta = candidate.model.get_stored_energy(candidate.result.state) - (
            candidate.model.get_stored_energy(self.state)
        )
        energy = sum(exchange.enthalpy_j)
        if not np.all(np.isfinite(candidate.result.state.temperatures)):
            raise ValueError("Nonfinite candidate state")
        if not np.isfinite(delta) or abs(delta - energy + exchange.loss_j) > (
            1e-3 + 1e-8 * max(abs(delta), abs(energy))
        ):
            raise ValueError("Candidate energy conservation gate failed")
        self._validate_ground(
            candidate.model,
            candidate.result.state,
            self.loss_j + exchange.loss_j,
        )
        return (
            candidate.model,
            candidate.result.state,
            self.energy_j + energy,
            self.loss_j + exchange.loss_j,
            self.generation + 1,
        )

    def _install_commit(self, candidate, prepared):
        # Only plain attribute transfers; no callback, solve, or validation.
        (
            self.model,
            self.state,
            self.energy_j,
            self.loss_j,
            self.generation,
        ) = prepared
        candidate.active = False

    def commit(self, candidate):
        self._install_commit(candidate, self.prepare_commit(candidate))

    def discard(self, candidate):
        """Discard by dropping the caller's reference; no committed writes."""
        if candidate is not None and candidate.owner is not self.owner:
            raise ValueError("Foreign external candidate")
        if candidate is not None:
            candidate.active = False
