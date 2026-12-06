"""Transactional two-store assembly using the existing TES-1D adapter."""

import numpy as np

from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage
from enersyslab.models import MixedWaterTank
from enersyslab.solar_routing import route_heat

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


class RoutedStorage(TwoCircuitStorage):
    """Freeze control observations per attempted interval, commit both stores.

    Buffer uses exact mixed-tank constant-power/loss evolution. Its controller
    observes the committed initial temperature; interval energy caps prevent
    overdraw/overfill. PTES flows use solved interval-mean port temperatures.
    No buffer state or energy is changed by a rejected PathSim attempt.
    """

    def __init__(self, plant, scenario, controls, forcing):
        self.plant, self.scenario, self.controls = plant, scenario, controls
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
            f"routing_{name}_energy_j" for name in RATES
        ]

    def reset(self):
        super().reset()
        self.buffer_temperature = self.scenario.initial_state["buffer"][
            "temperature_k"
        ]
        self.routing_energies = np.zeros(len(RATES))
        self.pending_routing = None

    def buffer(self, dt):
        super().buffer(dt)
        self.interval_dt = dt
        self.pending_routing = None

    def boundary(self, time, top, outlets):
        ambient, poa, demand, supply, returned = self.forcing(time)
        c = self.controls.routing
        capacity = self.buffer_model.capacity_j_per_k
        dt = self.interval_dt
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
            * max(0, self.buffer_temperature - returned - c.discharge_margin_k)
            / dt,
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
        rates.update(
            pellet=pellet,
            delivered=demand - remaining + pellet,
            unmet=remaining - pellet,
        )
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

    def routing_values(self):
        final, rates = self.pending_routing
        rates = dict(rates, ptes_loss=self.candidate.Q_loss)
        dt = self.candidate.state.time - self.committed.time
        return final, self.routing_energies + dt * np.array(
            [rates[k] for k in RATES]
        )

    def update(self, t):
        result = super().update(t)
        values = (
            self.routing_values()
            if self.candidate is not None and t >= self.candidate.state.time
            else (self.buffer_temperature, self.routing_energies)
        )
        offset = len(self.channels) - 1 - len(RATES)
        for i, value in enumerate([values[0], *values[1]]):
            self.outputs[offset + i] = value
        return result

    def sample(self, t, dt):
        if self.candidate is not None:
            self.buffer_temperature, self.routing_energies = (
                self.routing_values()
            )
        super().sample(t, dt)
        self.pending_routing = None

    def revert(self):
        super().revert()
        self.pending_routing = None
