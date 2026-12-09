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

    Buffer uses exact mixed-tank constant-power/loss evolution. Its controller
    observes the committed initial temperature; interval energy caps prevent
    overdraw/overfill. PTES flows use solved interval-mean port temperatures.
    No buffer state or energy is changed by a rejected PathSim attempt.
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
        self.buffer_model = MixedWaterTank(
            **plant.components["buffer"].parameters,
            **plant.media[plant.components["buffer"].medium].model_dump(),
        )
        super().__init__(
            plant.components["ptes"].parameters,
            plant.media[plant.components["ptes"].medium],
            scenario.initial_state["ptes"]["temperatures_k"],
            scenario.inputs["ptes"].get("ambient_temperature_k")
            or forcing(0)[0],
            self.boundary,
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

    def reset(self):
        super().reset()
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
        )

    def buffer(self, dt):
        super().buffer(dt)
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

    def boundary(self, time, top, outlets):
        ambient, poa, demand, supply, returned = self.forcing(time)
        c = self.controls.routing
        capacity = self.buffer_model.capacity_j_per_k
        dt = self.interval_dt
        if self.has_substation:
            rates, streams = route_substation_network(
                self.plant,
                self.controls,
                (
                    *outlets,
                    self.charge_in_temperature(self.committed),
                    self.buffer_temperature,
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
                    self.buffer_temperature,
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
        final = tank.constant_power_temperature(
            dt, self.buffer_temperature, net, surrounding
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
            offset + 1 + len(self.rate_names) : len(self.channels)
        ] = observations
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
        super().sample(t, dt)
        self.pending_routing = None

    def revert(self):
        super().revert()
        self.pending_routing = None
        self.pending_boilers = None
        self.ptes_charge_blocked = False
