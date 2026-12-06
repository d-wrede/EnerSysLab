"""Isolated transactional coupling experiment, not a registered plant model.

Run with ``uv run --locked --extra tes-1d python -m
enersyslab.adapters.tes_1d``. PathSim controls attempts and accepted intervals;
the external explicit Euler solver controls its own stability substeps.
"""

import copy
import hashlib
import json
import pickle

import numpy as np
from pathsim import Connection, Simulation
from pathsim.blocks import ODE, Block, Constant
from pathsim.solvers import RKBS32
from thermal_energy_storage_model import (
    StorageConfig,
    StorageInputs,
    ThermalStorage1D,
    TransientGroundLoss,
)

from enersyslab.simulation import AcceptedScope


def synthetic_storage():
    """One litre, four layers, constant water properties, transient ground."""
    model = ThermalStorage1D(
        StorageConfig(
            volume=0.001,
            height=0.2,
            n_nodes=4,
            rho=1000.0,
            cp=4180.0,
            advection_scheme="upwind",
            loss_model=TransientGroundLoss(
                U_lid=0.3,
                T_ambient_lid=20.0,
                lambda_soil=1.5,
                rho_soil=1800.0,
                cp_soil=1000.0,
                d_total=0.2,
            ),
        )
    )
    state = model.initialize(np.linspace(70.0, 40.0, 4))
    return model, state


def boundary_inputs(mass_flow_kg_per_s, inlet_temperature_k):
    """Water charge inlet at top and equal outlet at bottom; SI boundary."""
    return StorageInputs.two_port(
        m_dot_charge=mass_flow_kg_per_s,
        T_charge_in=inlet_temperature_k - 273.15,
        height=0.2,
        T_ambient=293.15 - 273.15,
    )


class TransactionalStorage(Block):
    """Hold beginning-of-interval inputs, commit only in successful sample.

    The dummy engine opts into PathSim's dynamic buffer/revert/step lifecycle.
    It does not integrate the external state or estimate its error. A private
    model copy also isolates caches, warning flags and any loss-model state.
    Copying the whole model is intentionally conservative for this small probe.
    """

    input_port_labels = {"mass_flow_kg_per_s": 0, "inlet_temperature_k": 1}

    def __init__(self):
        super().__init__()
        self.initial_value = 0.0
        self.reset()

    def reset(self):
        super().reset()
        self.model, self.committed = synthetic_storage()
        self.candidate = None
        self.trial_model = None
        self.calls = 0
        self.interval_inputs = None
        self.last_trial = None
        self.flow_energy_j = self.loss_energy_j = 0.0
        self.outlet_temperature_k = self.committed.T_bottom + 273.15
        self.stored_energy_j = self.model.get_stored_energy(self.committed)

    def snapshot(self):
        """Physical state and fingerprint of all committed solver internals."""
        state = self.committed
        return {
            "time_s": state.time,
            "temperatures_k": (state.temperatures + 273.15).tolist(),
            "headspace_temperature_k": (
                None
                if state.T_headspace is None
                else state.T_headspace + 273.15
            ),
            "loss_state_k": (
                None
                if state.loss_state is None
                else (state.loss_state + 273.15).tolist()
            ),
            "model_sha256": hashlib.sha256(
                pickle.dumps(self.model)
            ).hexdigest(),
            "flow_energy_j": self.flow_energy_j,
            "loss_energy_j": self.loss_energy_j,
            "outlet_temperature_k": self.outlet_temperature_k,
            "stored_energy_j": self.stored_energy_j,
            "pending_trial": self.candidate is not None,
            "pending_model": self.trial_model is not None,
            "pending_inputs": self.interval_inputs is not None,
        }

    def buffer(self, dt):
        super().buffer(dt)
        self.candidate = self.trial_model = None
        self.interval_inputs = boundary_inputs(self.inputs[0], self.inputs[1])

    def step(self, t, dt):
        if self.candidate is None:
            self.trial_model = copy.deepcopy(self.model)
            self.candidate = self.trial_model.step(
                self.committed.copy(), dt, self.interval_inputs
            )
            self.calls += 1
            self.last_trial = {
                "time_s": self.candidate.state.time,
                "temperatures_k": (
                    self.candidate.state.temperatures + 273.15
                ).tolist(),
                "mass_flow_kg_per_s": (
                    self.interval_inputs.ports[0].m_dot
                    if self.interval_inputs.ports
                    else 0.0
                ),
                "inlet_temperature_k": (
                    self.interval_inputs.ports[0].T_in + 273.15
                    if self.interval_inputs.ports
                    else 273.15
                ),
            }
        return True, 0.0, None

    def revert(self):
        super().revert()
        self.candidate = self.trial_model = self.interval_inputs = None

    def _values(self, state, outlet, energy, flow, loss):
        return [*list(state.temperatures + 273.15), outlet, energy, flow, loss]

    def update(self, t):
        # Candidate endpoint is visible for final evaluation and native Scope.
        # Earlier RK stages observe the last committed state.
        if self.candidate is not None and t >= self.candidate.state.time:
            out = self.candidate
            outlet = out.port_temperatures[1] + 273.15
            dt = out.state.time - self.committed.time
            inlet = self.interval_inputs.ports[0]
            flow = (
                dt
                * inlet.m_dot
                * self.model.config.cp
                * (inlet.T_in - out.port_temperatures[1])
            )
            values = self._values(
                out.state,
                outlet,
                self.trial_model.get_stored_energy(out.state),
                self.flow_energy_j + flow,
                self.loss_energy_j + dt * out.Q_loss,
            )
        else:
            values = self._values(
                self.committed,
                self.outlet_temperature_k,
                self.stored_energy_j,
                self.flow_energy_j,
                self.loss_energy_j,
            )
        for channel, value in enumerate(values):
            self.outputs[channel] = value
        return 0.0

    def sample(self, t, dt):
        if self.candidate is None:
            return  # Initial sample.
        if self.candidate.state.time != t:
            raise RuntimeError("Storage and PathSim endpoint times differ")
        self.committed = self.candidate.state
        self.model = self.trial_model
        self.outlet_temperature_k = self.outputs[4]
        self.stored_energy_j = self.outputs[5]
        self.flow_energy_j, self.loss_energy_j = (
            self.outputs[6],
            self.outputs[7],
        )
        self.candidate = self.trial_model = self.interval_inputs = None


class ProbeSimulation(Simulation):
    """Observe real PathSim decisions without changing their outcome."""

    def __init__(self, storage, *args, **kwargs):
        self.storage = storage
        self.attempts = []
        super().__init__(*args, **kwargs)

    def _timestep(self, dt=None, adaptive=True):
        before = self.storage.snapshot()
        pathsim_start = self.time
        calls = self.storage.calls
        outcome = super()._timestep(dt, adaptive)
        self.attempts.append(
            {
                "start_s": before["time_s"],
                "pathsim_start_s": pathsim_start,
                "pathsim_after_s": self.time,
                "dt_s": dt,
                "accepted": bool(outcome[0]),
                "adapter_calls": self.storage.calls - calls,
                "before": before,
                "trial": self.storage.last_trial,
                "after": self.storage.snapshot(),
            }
        )
        return outcome


def run_probe():
    """A decaying ODE forces real LTE rejection of a long first step."""
    storage = TransactionalStorage()
    scope = AcceptedScope()
    flow, inlet = Constant(0.5), Constant(353.15)
    driver = ODE(lambda x, u, t: -x, 1.0)
    simulation = ProbeSimulation(
        storage,
        [storage, driver, scope, flow, inlet],
        [Connection(storage[i], scope[i]) for i in range(8)]
        + [Connection(flow, storage[0]), Connection(inlet, storage[1])],
        Solver=RKBS32,
        dt=2.0,
        dt_max=2.0,
        tolerance_lte_abs=1e-5,
        tolerance_lte_rel=1e-5,
        log=False,
    )
    simulation.run(2.0)
    return simulation, storage, scope


if __name__ == "__main__":
    simulation, storage, scope = run_probe()
    times, values = scope.read()
    print(
        json.dumps(
            {
                "attempts": simulation.attempts,
                "accepted_times_s": times.tolist(),
                "accepted_dt_s": scope.step_sizes,
                "accepted_values": values.T.tolist(),
                "balance_residual_j": float(
                    values[5, -1]
                    - values[5, 0]
                    - values[6, -1]
                    + values[7, -1]
                ),
            },
            indent=2,
        )
    )
