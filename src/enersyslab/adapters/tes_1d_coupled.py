"""Two circuits using the probe's transactional PathSim lifecycle."""

import copy
import hashlib
import pickle

import numpy as np
from pathsim.blocks import Block
from thermal_energy_storage_model import (
    ConstantAmbientLoss,
    CylinderGeometry,
    LossModel,
    Port,
    StorageConfig,
    StorageInputs,
    ThermalStorage1D,
    TruncatedPyramidGeometry,
)

from enersyslab.adapters.tes_1d import TransactionalStorage
from enersyslab.adapters.tes_ground import PitGroundLoss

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


class CircuitCouplingError(ValueError):
    """No consistent interval-mean circuit outlet temperatures were found."""


class SurfaceAmbientLoss(LossModel):
    """Separate lid, side and floor U-values against one ambient boundary.

    TES-1D includes lid/floor in the boundary cells' wall areas. Correct only
    those cap contributions, preserving the lateral area of both end cells.
    Positive heat flow follows TES-1D's convention: into the water.
    """

    air_temperature_attr = "T_ambient"

    def __init__(self, parameters, geometry, ambient_deg_c):
        self.T_ambient = ambient_deg_c
        self.u_side = parameters["u_side_w_per_m2_k"]
        self.lid_ua_correction = (
            parameters["u_lid_w_per_m2_k"] - self.u_side
        ) * geometry.A_cross(geometry.height)
        self.floor_ua_correction = (
            parameters["u_floor_w_per_m2_k"] - self.u_side
        ) * geometry.A_cross(0.0)

    def Q_loss_nodes(self, T_nodes, A_wall_nodes, z_node_centers):
        del z_node_centers
        conductance = self.u_side * A_wall_nodes.copy()
        conductance[0] += self.lid_ua_correction
        conductance[-1] += self.floor_ua_correction
        return conductance * (self.T_ambient - T_nodes)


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
        coupling_temperature_tolerance_k=1e-10,
        coupling_enthalpy_tolerance_w=None,
        enforce_charge_temperature=False,
        ambient_temperature=None,
        ground_initial_temperature_k=None,
        ground_initial_temperatures_k=None,
        far_ground_temperature_k=None,
    ):
        if not np.isfinite(coupling_temperature_tolerance_k) or (
            coupling_temperature_tolerance_k <= 0
        ):
            raise ValueError("Coupling temperature tolerance must be positive")
        if coupling_enthalpy_tolerance_w is not None and (
            not np.isfinite(coupling_enthalpy_tolerance_w)
            or coupling_enthalpy_tolerance_w <= 0
        ):
            raise ValueError("Coupling enthalpy tolerance must be positive")
        self.coupling_temperature_tolerance_k = (
            coupling_temperature_tolerance_k
        )
        self.coupling_enthalpy_tolerance_w = coupling_enthalpy_tolerance_w
        self.parameters = parameters
        self.water = water
        self.initial = initial
        self.ambient = ambient
        self.boundary = boundary
        self.enforce_charge_temperature = enforce_charge_temperature
        self.ambient_temperature = ambient_temperature
        self.ground_initial_temperature_k = ground_initial_temperature_k
        self.ground_initial_temperatures_k = ground_initial_temperatures_k
        self.far_ground_temperature_k = far_ground_temperature_k
        self.channels = [
            "mean_temperature_k",
            "top_temperature_k",
            "charge_outlet_temperature_k",
            "discharge_outlet_temperature_k",
            "charge_outlet_mean_temperature_k",
            "discharge_outlet_mean_temperature_k",
            "stored_energy_j",
            *ENERGIES,
            *[f"layer_{i}_temperature_k" for i in range(parameters["layers"])],
        ]
        if parameters["loss_model"] == "transient_ground":
            self.channels += [
                "air_loss_energy_j",
                "ground_transfer_energy_j",
                "ground_stored_energy_j",
                "ground_far_energy_j",
                *[
                    f"ground_near_wall_{i}_temperature_k"
                    for i in range(parameters["layers"])
                ],
                *[
                    f"ground_layer_{i}_cell_{j}_temperature_k"
                    for i in range(parameters["layers"])
                    for j in range(parameters["ground"]["layers"])
                ],
                "lid_ambient_temperature_k",
                "ground_far_temperature_k",
            ]
        super().__init__()

    def ambient_at(self, time):
        return (
            self.ambient
            if self.ambient_temperature is None
            else self.ambient_temperature(time)
        )

    def restart_state(self):
        """Physical temperatures for a new scenario's initial_state."""
        state = {"temperatures_deg_c": self.committed.temperatures.tolist()}
        if self.parameters["loss_model"] == "transient_ground":
            state["ground_temperatures_deg_c"] = self.committed.loss_state[
                1:, :-1
            ].tolist()
        return state

    def reset(self):
        Block.reset(self)
        p = self.parameters
        if p.get("geometry", "cylinder") == "truncated_pyramid":
            geometry = TruncatedPyramidGeometry(
                a_top=p["top_side_length_m"],
                b_top=p["top_side_length_m"],
                a_bottom=p["bottom_side_length_m"],
                b_bottom=p["bottom_side_length_m"],
                height=p["height_m"],
            )
        else:
            geometry = CylinderGeometry.from_volume(
                p["volume_m3"], p["height_m"]
            )
        self.node_volumes = geometry.V_nodes(p["layers"])
        if p["loss_model"] == "surface_ambient":
            loss = SurfaceAmbientLoss(p, geometry, self.ambient_at(0) - 273.15)
        elif p["loss_model"] == "transient_ground":
            initial = (
                self.ground_initial_temperatures_k
                if self.ground_initial_temperatures_k is not None
                else self.ground_initial_temperature_k
            )
            loss = PitGroundLoss(
                p,
                geometry,
                self.ambient_at(0.0) - 273.15,
                np.asarray(initial) - 273.15,
                self.far_ground_temperature_k - 273.15,
            )
        else:
            loss = ConstantAmbientLoss(
                p["ua_w_per_k"]
                / float(sum(geometry.A_wall_nodes(p["layers"]))),
                self.ambient_at(0) - 273.15,
            )
        config = StorageConfig(
            volume=p["volume_m3"],
            height=p["height_m"],
            geometry=geometry,
            n_nodes=p["layers"],
            rho=self.water.density_kg_per_m3,
            cp=self.water.specific_heat_j_per_kg_k,
            lambda_fluid=p["effective_conductivity_w_per_m_k"],
            lambda_eff_factor=1.0,
            advection_scheme=p["advection_scheme"],
            loss_model=loss,
        )
        self.model = ThermalStorage1D(config)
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
        # Work counters include rejected attempts, but never physical state.
        self.coupling_statistics = dict(
            residual_evaluations=0,
            jacobian_evaluations=0,
            iterations=0,
            storage_copies=0,
            storage_advances=0,
            convergence_failures=0,
            maximum_converged_temperature_residual_k=0.0,
            maximum_converged_enthalpy_residual_w=0.0,
        )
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

    def copy_trial_model(self):
        """Isolate mutable external caches for one residual evaluation."""
        self.coupling_statistics["storage_copies"] += 1
        return copy.deepcopy(self.model)

    def advance_trial_model(self, model, dt, inputs):
        """Advance a private state with the external numerical model."""
        self.coupling_statistics["storage_advances"] += 1
        return model.step(self.committed.copy(), dt, inputs)

    def evaluate_interval(self, outlets, dt):
        """Evaluate one coupled residual without changing committed state."""
        self.coupling_statistics["residual_evaluations"] += 1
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
            T_ambient=self.ambient_at(self.committed.time) - 273.15,
        )
        model = self.copy_trial_model()
        result = self.advance_trial_model(model, dt, inputs)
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

    def interval_outlets(self):
        return self.port_temperatures(self.committed)

    def coupling_capacity_rates(self, trial):
        """Outlet enthalpy sensitivities m_dot * cp, in W/K.

        This residual measures closure of the outlet guesses. Independent
        port/circuit balance gates still check the actual boundary contract.
        """
        return np.array([s[0] for s in trial[4]]) * (
            self.water.specific_heat_j_per_kg_k
        )

    def step(self, t, dt):
        if self.candidate is not None:
            return True, 0.0, None
        self.calls += 1
        outlets = np.array(self.interval_outlets())
        # Damped Newton solve. Plain fixed-point iteration can be
        # arbitrarily slow for shared headers with almost equal circuit flows.
        residual, trial = self.evaluate_interval(outlets, dt)
        for _ in range(40):
            self.coupling_statistics["iterations"] += 1
            error = np.linalg.norm(residual, ord=np.inf)
            enthalpy_error = None
            if np.isfinite(error) and (
                error <= self.coupling_temperature_tolerance_k
            ):
                enthalpy_error = float(
                    np.max(
                        np.abs(residual * self.coupling_capacity_rates(trial))
                    )
                )
            if enthalpy_error is not None and (
                self.coupling_enthalpy_tolerance_w is None
                or enthalpy_error <= self.coupling_enthalpy_tolerance_w
            ):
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
                for name, value in (
                    ("temperature_residual_k", error),
                    ("enthalpy_residual_w", enthalpy_error),
                ):
                    key = f"maximum_converged_{name}"
                    self.coupling_statistics[key] = max(
                        self.coupling_statistics[key], float(value)
                    )
                self.trial_model, self.candidate = model, result
                self.interval_inputs = inputs
                self.interval_data = powers, streams, poa, tuple(outlets)
                return True, 0.0, None
            if not np.isfinite(error):
                break
            self.coupling_statistics["jacobian_evaluations"] += 1
            jacobian = np.empty((len(outlets), len(outlets)))
            for i in range(len(outlets)):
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
                difference, proposed_trial = self.evaluate_interval(
                    proposed, dt
                )
                if np.linalg.norm(difference, ord=np.inf) < error:
                    # Evaluation also installed subclass pending routing,
                    # boiler and buffer candidates. Nothing may reevaluate a
                    # different point between here and the convergence test.
                    outlets = proposed
                    residual, trial = difference, proposed_trial
                    break
            else:
                break
        self.coupling_statistics["convergence_failures"] += 1
        self.revert()
        raise CircuitCouplingError(
            "TES-1D circuit coupling did not converge "
            f"at time_s={self.committed.time:g}, dt_s={dt:g} "
            f"(outlet residual={error:.6g} K)"
        )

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
            float(np.average(layers, weights=self.node_volumes)),
            layers[0],
            *self.port_temperatures(state),
            *means,
            model.get_stored_energy(state),
            *energies,
            *layers,
        ]
        if self.parameters["loss_model"] == "transient_ground":
            values += model.config.loss_model.observations(
                state.loss_state, energies[ENERGIES.index("loss_energy_j")]
            )
            values += [
                self.interval_inputs.T_ambient + 273.15
                if self.candidate is not None
                else self.ambient_at(self.committed.time),
                self.far_ground_temperature_k,
            ]
        # PathSim updates only this prefix, preserving subclass channels.
        self.outputs.update_from_array(values)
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
