"""Transactional two-store assembly using the existing TES-1D adapter."""

from dataclasses import asdict

import numpy as np

from enersyslab.adapters.tes_1d_coupled import (
    CircuitCouplingError,
    TwoCircuitStorage,
)
from enersyslab.controllers import pellet_cascade_command
from enersyslab.models import MixedWaterTank
from enersyslab.pellet import BoilerState, boiler_interval
from enersyslab.solar_routing import (
    PIPE_NAMES,
    PIPE_QUANTITIES,
    route_heat,
    route_substation_network,
)

RATES = (
    "existing_direct",
    "new_direct",
    "existing_charge",
    "new_charge",
    "buffer_discharge",
    "ptes_discharge",
    "pellet",
    "demand",
    "delivered",
    "unmet",
    "buffer_loss",
    "ptes_loss",
    "existing_curtailed",
    "new_curtailed",
)

OBSERVATIONS = tuple(
    f"{field}_{quantity}"
    for field in ("existing", "new")
    for quantity in (
        "mass_flow_kg_per_s",
        "direct_mass_flow_kg_per_s",
        "charge_mass_flow_kg_per_s",
        "direct_outlet_temperature_k",
        "charge_outlet_temperature_k",
    )
)


NETWORK_OBSERVATIONS = tuple(
    f"network_{q}"
    for q in (
        "supply_temperature_k",
        "return_temperature_k",
        "mass_flow_kg_per_s",
        "delivered_power_w",
        "demand_power_w",
        "unmet_power_w",
        "capacity_power_w",
        "supply_setpoint_temperature_k",
        "boiler_request_power_w",
        "boiler_heat_power_w",
        "supply_deficit_temperature_k",
    )
)


class RoutedStorage(TwoCircuitStorage):
    """Freeze control observations per attempted interval, commit both stores.

    Mixed buffers use exact constant-power/loss evolution. Stratified buffers
    share the PTES interval-mean outlet solve and private trial lifecycle.
    Admission observes committed inlet layers; interval energy caps prevent
    overdraw/overfill. Rejected PathSim attempts change neither store.
    """

    def __init__(self, plant, scenario, controls, forcing):
        self.plant, self.scenario, self.controls = plant, scenario, controls
        self.boiler_names = (
            ("boiler", "boiler_2")
            if plant.components["boiler"].model == "pellet_boiler_dynamic"
            else ()
        )
        self.boiler_channels = tuple(
            f"{name}_{quantity}"
            for name in self.boiler_names
            for quantity in (*asdict(BoilerState()), "heat_power_w")
        )
        self.pipe_names = [n for n in PIPE_NAMES if n in plant.components]
        self.rate_names = RATES + tuple(f"{n}_loss" for n in self.pipe_names)
        if self.pipe_names:
            self.rate_names += ("new_collector",)
        self.observation_names = OBSERVATIONS + tuple(
            f"{n}_{q}" for n in self.pipe_names for q in PIPE_QUANTITIES
        )
        self.has_substation = (
            plant.components["consumers"].model == "aggregate_heat_substation"
        )
        if self.has_substation:
            self.observation_names += NETWORK_OBSERVATIONS
        self.observation_names += self.boiler_channels
        self.forcing = forcing
        component = plant.components["buffer"]
        self.stratified_buffer = component.model == "stratified_water_1d"
        self.buffer_storage = None
        if self.stratified_buffer:
            self.buffer_storage = TwoCircuitStorage(
                component.parameters,
                plant.media[component.medium],
                scenario.initial_state["buffer"]["temperatures_k"],
                scenario.inputs["buffer"]["ambient_temperature_k"],
                self.buffer_boundary,
                coupling_temperature_tolerance_k=(
                    scenario.solver.coupling_temperature_tolerance_k
                ),
                coupling_enthalpy_tolerance_w=(
                    scenario.solver.coupling_enthalpy_tolerance_w
                ),
            )
        # Retain shared capacity/fluid metadata and the legacy mixed solution.
        # Stratified evolution belongs exclusively to buffer_storage.
        self.buffer_model = MixedWaterTank(
            volume_m3=component.parameters["volume_m3"],
            ua_w_per_k=component.parameters["ua_w_per_k"],
            **plant.media[plant.components["buffer"].medium].model_dump(),
        )
        super().__init__(
            plant.components["ptes"].parameters,
            plant.media[plant.components["ptes"].medium],
            scenario.initial_state["ptes"]["temperatures_k"],
            scenario.inputs["ptes"].get("ambient_temperature_k")
            or forcing(0)[0],
            self.boundary,
            coupling_temperature_tolerance_k=(
                scenario.solver.coupling_temperature_tolerance_k
            ),
            coupling_enthalpy_tolerance_w=(
                scenario.solver.coupling_enthalpy_tolerance_w
            ),
            ambient_temperature=(lambda time: self.forcing(time)[0])
            if scenario.inputs["ptes"].get("ambient_temperature_source")
            == "weather"
            else None,
            ground_initial_temperature_k=scenario.initial_state["ptes"].get(
                "ground_temperature_k"
            ),
            ground_initial_temperatures_k=scenario.initial_state["ptes"].get(
                "ground_temperatures_k"
            ),
            far_ground_temperature_k=scenario.inputs["ptes"].get(
                "far_ground_temperature_k"
            ),
        )
        self.channels += ["buffer_temperature_k"] + [
            f"routing_{name}_energy_j" for name in self.rate_names
        ]
        self.channels += list(self.observation_names)
        self.buffer_channels = (
            [f"buffer_{c}" for c in self.buffer_storage.channels]
            if self.stratified_buffer
            else []
        )
        self.channels += self.buffer_channels

    def reset(self):
        super().reset()
        if self.stratified_buffer:
            self.buffer_storage.reset()
            self.buffer_temperature = float(
                np.average(
                    self.buffer_storage.committed.temperatures + 273.15,
                    weights=self.buffer_storage.node_volumes,
                )
            )
        else:
            self.buffer_temperature = self.scenario.initial_state["buffer"][
                "temperature_k"
            ]
        self.routing_energies = np.zeros(len(self.rate_names))
        self.pending_routing = None
        self.pending_boilers = None
        self.ptes_charge_blocked = False
        self.ptes_charge_attempted = False
        self.running = {}
        self.boiler_states = tuple(BoilerState() for _ in self.boiler_names)
        self.observations = np.zeros(len(self.observation_names))
        for name in self.pipe_names:
            for quantity in ("inlet_temperature_k", "outlet_temperature_k"):
                self.observations[
                    self.observation_names.index(f"{name}_{quantity}")
                ] = self.scenario.initial_state["ptes"]["temperatures_k"][-1]

        if self.has_substation:
            for quantity in (
                "supply_temperature_k",
                "return_temperature_k",
                "supply_setpoint_temperature_k",
            ):
                self.observations[
                    self.observation_names.index(f"network_{quantity}")
                ] = self.forcing(0)[3]

    def snapshot(self):
        return dict(
            super().snapshot(),
            running=dict(self.running),
            boilers=[asdict(state) for state in self.boiler_states],
            solar_observations=self.observations.tolist(),
            buffer_state=(
                self.buffer_storage.snapshot()
                if self.stratified_buffer
                else self.buffer_temperature
            ),
        )

    def buffer(self, dt):
        super().buffer(dt)
        if self.stratified_buffer:
            self.buffer_storage.buffer(dt)
        self.interval_dt = dt
        self.pending_routing = None
        self.pending_boilers = None
        self.ptes_charge_blocked = False

    def step(self, t, dt):
        self.ptes_charge_attempted = False
        try:
            return super().step(t, dt)
        except CircuitCouplingError:
            if not self.ptes_charge_attempted:
                raise
            # Shared headers can move the collector return across a minimum
            # flow/admission threshold, leaving no root on the switching
            # branch. Retry once with PTES solar charging closed throughout
            # the residual solve; direct supply and store discharge remain
            # available. The combined field also closes buffer charging.
            self.ptes_charge_blocked = True
            return super().step(t, dt)

    def interval_outlets(self):
        outlets = super().interval_outlets()
        if self.stratified_buffer:
            outlets += self.buffer_storage.interval_outlets()
        return outlets

    def evaluate_interval(self, outlets, dt):
        """Close both stores together from their committed states."""
        if not self.stratified_buffer:
            return super().evaluate_interval(outlets, dt)
        self.buffer_outlets = outlets[2:]
        residual, trial = super().evaluate_interval(outlets[:2], dt)
        buffer_residual, buffer_trial = self.buffer_storage.evaluate_interval(
            outlets[2:], dt
        )
        model, result, inputs, powers, streams, poa = buffer_trial
        storage = self.buffer_storage
        storage.trial_model, storage.candidate = model, result
        storage.interval_inputs = inputs
        storage.interval_data = powers, streams, poa, tuple(outlets[2:])
        final = float(
            np.average(
                result.state.temperatures + 273.15,
                weights=storage.node_volumes,
            )
        )
        rates = self.pending_routing[1]
        rates["buffer_loss"] = result.Q_loss
        self.pending_routing = final, rates
        return np.concatenate((residual, buffer_residual)), trial

    def coupling_capacity_rates(self, trial):
        rates = super().coupling_capacity_rates(trial)
        if self.stratified_buffer:
            streams = self.buffer_storage.interval_data[1]
            rates = np.concatenate(
                (
                    rates,
                    np.array([s[0] for s in streams])
                    * self.buffer_storage.water.specific_heat_j_per_kg_k,
                )
            )
        return rates

    def buffer_boundary(self, time, top, outlets):
        rates = self.pending_routing[1]
        cp = self.buffer_model.specific_heat_j_per_kg_k
        charge = rates["existing_charge"]
        inlet = rates["existing_charge_outlet_temperature_k"]
        mass = charge / (cp * (inlet - outlets[0])) if charge else 0.0
        returned = rates["buffer_return_temperature_k"]
        discharge = rates["buffer_discharge"]
        discharge_mass = (
            discharge / (cp * (outlets[1] - returned)) if discharge else 0.0
        )
        return (
            (charge, 0.0, discharge, discharge, 0.0),
            ((mass, inlet), (discharge_mass, returned)),
            0.0,
        )

    def boundary(self, time, top, outlets):
        ambient, poa, demand, supply, returned = self.forcing(time)
        c = self.controls.routing
        capacity = self.buffer_model.capacity_j_per_k
        dt = self.interval_dt
        buffer_ports = (
            (
                self.buffer_outlets[1],
                self.buffer_outlets[0],
                self.buffer_storage.charge_in_temperature(
                    self.buffer_storage.committed
                ),
            )
            if self.stratified_buffer
            else (self.buffer_temperature,)
        )
        if self.has_substation:
            rates, streams = route_substation_network(
                self.plant,
                self.controls,
                (
                    *outlets,
                    self.charge_in_temperature(self.committed),
                    *buffer_ports,
                ),
                ambient,
                poa,
                demand,
                supply,
                buffer_capacity_per_second=capacity / dt,
                pellet_supply=self.pellet_supply
                if self.boiler_names
                else None,
                buffer_charge_limit=capacity
                * max(0, c.maximum_temperature_k - self.buffer_temperature)
                / dt,
                running=self.running,
                ptes_charge_enabled=not self.ptes_charge_blocked,
            )
            self.ptes_charge_attempted |= streams[0][0] > 0
        else:
            rates, streams, remaining = route_heat(
                self.plant,
                c,
                (
                    *outlets,
                    self.charge_in_temperature(self.committed),
                    *buffer_ports,
                ),
                ambient,
                poa,
                demand,
                supply,
                returned,
                buffer_charge_limit=capacity
                * max(0, c.maximum_temperature_k - self.buffer_temperature)
                / dt,
                buffer_discharge_limit=capacity
                * max(
                    0,
                    self.buffer_temperature - returned - c.discharge_margin_k,
                )
                / dt,
                running=self.running,
                ptes_charge_enabled=not self.ptes_charge_blocked,
            )
            self.ptes_charge_attempted = (
                self.ptes_charge_attempted or streams[0][0] > 0
            )
            owner = next(
                c
                for c in self.controls.controllers.values()
                if c.actuator == "boiler"
            )
            # Boiler is network-only, and cannot heat either store.
            pellet = (
                min(
                    remaining,
                    self.plant.components["boiler"].parameters[
                        "nominal_heat_power_w"
                    ],
                )
                if (owner.enabled and owner.maximum_temperature_k >= supply)
                else 0.0
            )
            if self.boiler_names:
                pellet = self.pellet_supply(
                    remaining if owner.maximum_temperature_k >= supply else 0.0
                )
            rates.update(
                pellet=pellet,
                delivered=demand - remaining + pellet,
                unmet=remaining - pellet,
            )
        if self.boiler_names:
            for name, state, power in zip(
                self.boiler_names,
                self.pending_boilers[0],
                self.pending_boilers[1],
                strict=True,
            ):
                rates.update(
                    {f"{name}_{q}": v for q, v in asdict(state).items()}
                )
                rates[f"{name}_heat_power_w"] = power
        net = rates["existing_charge"] - rates["buffer_discharge"]
        tank = self.buffer_model
        surrounding = self.scenario.inputs["buffer"]["ambient_temperature_k"]
        final = (
            self.buffer_temperature
            if self.stratified_buffer
            else tank.constant_power_temperature(
                dt, self.buffer_temperature, net, surrounding
            )
        )
        rates["buffer_loss"] = (
            net - capacity * (final - self.buffer_temperature) / dt
        )
        self.pending_routing = final, rates
        # Parent adapter's local conservation contract refers only to PTES.
        return (
            (
                rates["new_charge"],
                0.0,
                rates["ptes_discharge"],
                rates["ptes_discharge"],
                0.0,
            ),
            streams,
            poa,
        )

    def pellet_supply(self, request):
        owner = next(
            c
            for c in self.controls.controllers.values()
            if c.actuator == "boiler"
        )
        parameters = [
            self.plant.components[n].parameters for n in self.boiler_names
        ]
        commands = pellet_cascade_command(
            parameters, self.boiler_states, request, owner
        )
        follower = boiler_interval(
            parameters[1], self.boiler_states[1], commands[1], self.interval_dt
        )
        # Allocate against actual interval-mean follower heat: reserving its
        # commanded duty during startup would abruptly reduce network supply
        # at the staging threshold, leaving the substation balance rootless.
        lead_command = commands[0]
        if lead_command > 0:
            lead_command = min(
                parameters[0]["nominal_heat_power_w"], request - follower[1]
            )
        candidates = (
            boiler_interval(
                parameters[0],
                self.boiler_states[0],
                lead_command,
                self.interval_dt,
            ),
            follower,
        )
        states, powers = zip(*candidates, strict=True)
        self.pending_boilers = states, powers
        return sum(powers)

    def routing_values(self):
        final, rates = self.pending_routing
        rates = dict(rates, ptes_loss=self.candidate.Q_loss)
        dt = self.candidate.state.time - self.committed.time
        return final, self.routing_energies + dt * np.array(
            [rates[k] for k in self.rate_names]
        )

    def update(self, t):
        result = super().update(t)
        values = (
            self.routing_values()
            if self.candidate is not None and t >= self.candidate.state.time
            else (self.buffer_temperature, self.routing_energies)
        )
        offset = self.channels.index("buffer_temperature_k")
        self.outputs[offset : offset + 1 + len(self.rate_names)] = [
            values[0],
            *values[1],
        ]
        observations = (
            [self.pending_routing[1][name] for name in self.observation_names]
            if self.candidate is not None and t >= self.candidate.state.time
            else self.observations
        )
        self.outputs[
            offset + 1 + len(self.rate_names) : offset
            + 1
            + len(self.rate_names)
            + len(self.observation_names)
        ] = observations
        if self.stratified_buffer:
            self.buffer_storage.update(t)
            start = len(self.channels) - len(self.buffer_channels)
            self.outputs[start : start + len(self.buffer_channels)] = (
                self.buffer_storage.outputs.to_array()
            )
        return result

    def sample(self, t, dt):
        if self.candidate is not None:
            if self.boiler_names:
                self.boiler_states = self.pending_boilers[0]
            self.buffer_temperature, self.routing_energies = (
                self.routing_values()
            )
            rates = self.pending_routing[1]
            self.running = {
                f"{field}_{mode}": rates[f"{field}_{mode}"] > 0
                for field in ("existing", "new")
                for mode in ("direct", "charge")
            }
            self.observations = np.array(
                [rates[n] for n in self.observation_names]
            )
        if self.stratified_buffer:
            self.buffer_storage.sample(t, dt)
        super().sample(t, dt)
        self.pending_routing = None

    def revert(self):
        super().revert()
        if self.stratified_buffer:
            self.buffer_storage.revert()
        self.pending_routing = None
        self.pending_boilers = None
        self.ptes_charge_blocked = False
