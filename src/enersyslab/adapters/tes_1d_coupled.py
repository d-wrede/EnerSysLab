"""Two circuits using the probe's transactional PathSim lifecycle."""

import copy
import hashlib
import pickle

import numpy as np
from pathsim.blocks import Block
from thermal_energy_storage_model import (
    ConstantAmbientLoss,
    Port,
    StorageConfig,
    StorageInputs,
    ThermalStorage1D,
)

from enersyslab.adapters.tes_1d import TransactionalStorage

ENERGIES = [
    "solar_energy_j",
    "boiler_energy_j",
    "demand_energy_j",
    "delivered_energy_j",
    "unmet_energy_j",
    "loss_energy_j",
    "incident_energy_j_per_m2",
    "charge_flow_energy_j",
    "discharge_flow_energy_j",
    "charge_interface_energy_j",
    "discharge_interface_energy_j",
    "charge_interface_absolute_energy_j",
    "discharge_interface_absolute_energy_j",
    "circuit_throughput_energy_j",
    "solar_pump_running_time_s",
]


class TwoCircuitStorage(TransactionalStorage):
    """Publish layer observations separately from interval outlet means.

    ``boundary(time, top, outlets)`` returns (powers, streams, POA). It is
    evaluated at the committed time/top, with iterated interval-mean outlets.
    Each external solve starts from private copies of committed state. Only
    successful PathSim sampling commits the converged coupled candidate.
    """

    def __init__(
        self,
        parameters,
        water,
        initial,
        ambient,
        boundary,
        *,
        enforce_charge_temperature=False,
    ):
        self.parameters = parameters
        self.water = water
        self.initial = initial
        self.ambient = ambient
        self.boundary = boundary
        self.enforce_charge_temperature = enforce_charge_temperature
        self.channels = [
            "temperature_k",
            "top_temperature_k",
            "charge_port_temperature_k",
            "discharge_port_temperature_k",
            "charge_outlet_mean_temperature_k",
            "discharge_outlet_mean_temperature_k",
            "stored_energy_j",
            *ENERGIES,
            *[f"layer_{i}_temperature_k" for i in range(parameters["layers"])],
        ]
        super().__init__()

    def reset(self):
        Block.reset(self)
        p = self.parameters
        config = StorageConfig(
            volume=p["volume_m3"],
            height=p["height_m"],
            n_nodes=p["layers"],
            rho=self.water.density_kg_per_m3,
            cp=self.water.specific_heat_j_per_kg_k,
            lambda_fluid=p["effective_conductivity_w_per_m_k"],
            lambda_eff_factor=1.0,
            advection_scheme=p["advection_scheme"],
            loss_model=ConstantAmbientLoss(0.0, self.ambient - 273.15),
        )
        self.model = ThermalStorage1D(config)
        # Equal total UA to the mixed baseline, distributed by wetted area
        # including lid and floor. Geometry and water properties stay explicit.
        self.model.config.loss_model.U_loss = p["ua_w_per_k"] / float(
            np.sum(self.model.A_wall)
        )
        self.committed = self.model.initialize(np.array(self.initial) - 273.15)
        self.outlet_ports = [
            Port(z=p[f"{name}_height_m"], m_dot=-1.0)
            for name in ("charge_out", "discharge_out")
        ]
        # Use the pinned PointDiffusor's exact mapping for observation too.
        self.weights = [self.model._port_weights(p) for p in self.outlet_ports]
        self.charge_in_weights = self.model._port_weights(
            Port(z=p["charge_in_height_m"], m_dot=1.0)
        )
        self.candidate = self.trial_model = self.interval_inputs = None
        self.interval_data = None
        self.last_trial = None
        self.calls = 0
        self.charge_blocked = False
        self.energies = np.zeros(len(ENERGIES))
        self.means = self.port_temperatures(self.committed)

    def port_temperatures(self, state):
        return tuple(
            sum(w * state.temperatures[k] for k, w in weights) + 273.15
            for weights in self.weights
        )

    def charge_in_temperature(self, state):
        """Temperature at the configured charge inlet, in kelvin."""
        return (
            sum(w * state.temperatures[k] for k, w in self.charge_in_weights)
            + 273.15
        )

    def snapshot(self):
        return {
            "time_s": self.committed.time,
            "state_sha256": hashlib.sha256(
                pickle.dumps((self.model, self.committed))
            ).hexdigest(),
            "energies": self.energies.tolist(),
            "means": self.means,
            "pending_trial": self.candidate is not None,
            "pending_inputs": self.interval_inputs is not None,
        }

    def buffer(self, dt):
        Block.buffer(self, dt)
        self.candidate = self.trial_model = None
        self.interval_inputs = self.interval_data = None
        self.charge_blocked = False

    def evaluate_interval(self, outlets, dt):
        """Evaluate one coupled residual without changing committed state."""
        powers, streams, poa = self.boundary(
            self.committed.time, self.committed.T_top + 273.15, outlets
        )
        p = self.parameters
        inputs = StorageInputs.two_port(
            m_dot_charge=streams[0][0],
            T_charge_in=streams[0][1] - 273.15,
            m_dot_discharge=streams[1][0],
            T_discharge_in=streams[1][1] - 273.15,
            height=p["height_m"],
            z_charge_in=p["charge_in_height_m"],
            z_charge_out=p["charge_out_height_m"],
            z_discharge_in=p["discharge_in_height_m"],
            z_discharge_out=p["discharge_out_height_m"],
            T_ambient=self.ambient - 273.15,
        )
        model = copy.deepcopy(self.model)
        result = model.step(self.committed.copy(), dt, inputs)
        by_label = {
            port.label: value + 273.15
            for port, value in zip(
                inputs.ports, result.port_temperatures, strict=True
            )
        }
        means = np.array(
            [
                by_label.get(name, initial)
                for name, initial in zip(
                    ("charge_out", "discharge_out"),
                    self.port_temperatures(self.committed),
                    strict=True,
                )
            ]
        )
        return means - outlets, (model, result, inputs, powers, streams, poa)

    def step(self, t, dt):
        if self.candidate is not None:
            return True, 0.0, None
        self.calls += 1
        outlets = np.array(self.port_temperatures(self.committed))
        # Two-variable damped Newton solve. Plain fixed-point iteration can be
        # arbitrarily slow for shared headers with almost equal circuit flows.
        for _ in range(40):
            residual, trial = self.evaluate_interval(outlets, dt)
            error = np.linalg.norm(residual, ord=np.inf)
            if np.isfinite(error) and error <= 1e-10:
                model, result, inputs, powers, streams, poa = trial
                if (
                    self.enforce_charge_temperature
                    and streams[0][0] > 0
                    and streams[0][1]
                    <= self.charge_in_temperature(self.committed)
                ):
                    # Solve the flowing branch first, then close an unsuitable
                    # charge circuit for this trial interval. Keeping this
                    # active set fixed avoids a discontinuous Newton residual.
                    self.charge_blocked = True
                    return self.step(t, dt)
                self.trial_model, self.candidate = model, result
                self.interval_inputs = inputs
                self.interval_data = powers, streams, poa, tuple(outlets)
                return True, 0.0, None
            if not np.isfinite(error):
                break
            jacobian = np.empty((2, 2))
            for i in range(2):
                shifted = outlets.copy()
                shifted[i] += 1e-4
                difference, _ = self.evaluate_interval(shifted, dt)
                jacobian[:, i] = (difference - residual) / 1e-4
            try:
                correction = np.linalg.solve(jacobian, -residual)
            except np.linalg.LinAlgError:
                break
            for damping in (1.0, 0.5, 0.25, 0.125, 0.0625, 0.03125):
                proposed = outlets + damping * correction
                difference, _ = self.evaluate_interval(proposed, dt)
                if np.linalg.norm(difference, ord=np.inf) < error:
                    outlets = proposed
                    break
            else:
                break
        self.revert()
        raise ValueError("TES-1D circuit coupling did not converge")

    def trial_values(self):
        out = self.candidate
        powers, streams, poa, outlets = self.interval_data
        dt = out.state.time - self.committed.time
        means = []
        # two_port omits zero-flow circuits; use labels rather than indices.
        by_label = {
            p.label: t + 273.15
            for p, t in zip(
                self.interval_inputs.ports, out.port_temperatures, strict=True
            )
        }
        flow = []
        for i, name in enumerate(("charge_out", "discharge_out")):
            mean = by_label.get(name, outlets[i])
            means.append(mean)
            mass, inlet = streams[i]
            cp = self.water.specific_heat_j_per_kg_k
            flow.append(mass * cp * (inlet - mean))
        solar, boiler, demand, delivered, unmet = powers
        # Compare actual independently calculated port/circuit powers. This
        # also detects a broken boundary contract, beyond temperature closure.
        mismatch = [flow[0] - solar, flow[1] - boiler + delivered]
        rates = np.array(
            [
                solar,
                boiler,
                demand,
                delivered,
                unmet,
                out.Q_loss,
                poa,
                *flow,
                *mismatch,
                *map(abs, mismatch),
                abs(solar) + abs(boiler) + abs(delivered),
                float(streams[0][0] > 0),
            ]
        )
        return means, self.energies + dt * rates

    def update(self, t):
        if self.candidate is not None and t >= self.candidate.state.time:
            state, model = self.candidate.state, self.trial_model
            means, energies = self.trial_values()
        else:
            state, model = self.committed, self.model
            means, energies = self.means, self.energies
        layers = state.temperatures + 273.15
        values = [
            float(np.mean(layers)),
            layers[0],
            *self.port_temperatures(state),
            *means,
            model.get_stored_energy(state),
            *energies,
            *layers,
        ]
        for channel, value in enumerate(values):
            self.outputs[channel] = value
        return 0.0

    def sample(self, t, dt):
        if self.candidate is None:
            return
        if self.candidate.state.time != t:
            raise RuntimeError("Storage and PathSim endpoint times differ")
        self.means, self.energies = self.trial_values()
        self.committed, self.model = self.candidate.state, self.trial_model
        self.candidate = self.trial_model = self.interval_inputs = None
        self.interval_data = None

    def revert(self):
        super().revert()
        self.interval_data = None
        self.charge_blocked = False
