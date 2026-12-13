"""Pure reusable pellet cascade and lossless substation circuit composition.

No numerical clock or committed state belongs here. All powers are interval
means in W, temperatures K and energies J. Physics and hysteresis are the
existing Solar-70 functions; the stationary circuit has no water inventory.
"""

from dataclasses import dataclass
from math import isfinite

from enersyslab.controllers import boiler_command, pellet_cascade_command
from enersyslab.pellet import BoilerState, boiler_interval


@dataclass(frozen=True)
class CascadeCandidate:
    states: tuple[BoilerState, BoilerState]
    commands_w: tuple[float, float]
    powers_w: tuple[float, float]

    @property
    def heat_power_w(self):
        return sum(self.powers_w)


def cascade_interval(parameters, states, request_w, control, dt_s):
    """Existing fixed-order strategy, including actual follower startup heat.

    Inputs explicitly identify design, committed states, demand and control.
    Caller assigns boiler identities and commits/discards the immutable result.
    """
    if not isfinite(dt_s) or dt_s <= 0:
        raise ValueError("Cascade interval must be finite and positive")
    if not isfinite(request_w) or request_w < 0:
        raise ValueError("Cascade request must be finite and nonnegative")
    commands = pellet_cascade_command(parameters, states, request_w, control)
    following = boiler_interval(parameters[1], states[1], commands[1], dt_s)
    lead = commands[0]
    if lead > 0:
        lead = min(
            parameters[0]["nominal_heat_power_w"], request_w - following[1]
        )
    first = boiler_interval(parameters[0], states[0], lead, dt_s)
    return CascadeCandidate(
        (first[0], following[0]), (lead, commands[1]), (first[1], following[1])
    )


@dataclass(frozen=True)
class NetworkObservation:
    mass_flow_kg_per_s: float
    supply_setpoint_temperature_k: float
    supply_temperature_k: float
    return_temperature_k: float
    demand_power_w: float
    delivered_power_w: float
    unmet_power_w: float
    capacity_power_w: float
    boiler_request_power_w: float
    boiler_heat_power_w: float
    supply_deficit_temperature_k: float


def supply_interval(
    station, pump, parameters, states, control, forcing, cp, dt_s
):
    """Compose existing variable-flow sizing, cascade and epsilon-NTU law.

    Hold the request obtained at the setpoint before evaluating actual startup
    heat. With no upstream storage or pipe loss, invert Q = G*(Ts-Tsecondary)
    directly. At full requested duty retain the specified supply operating
    point (demand throttling makes hotter solutions nonunique).
    """
    supply, demand = (
        forcing.required_supply_temperature_k,
        forcing.heat_demand_w,
    )
    flow = station.operating_flow(
        supply,
        cp,
        demand,
        pump["minimum_mass_flow_kg_per_s"],
        pump["maximum_mass_flow_kg_per_s"],
    )
    returned, target, _, _ = station.evaluate(supply, flow, cp, demand)
    request = boiler_command(
        returned, supply, control.maximum_temperature_k, flow, cp
    )
    candidate = cascade_interval(parameters, states, request, control, dt_s)
    heat = candidate.heat_power_w
    conductance = station.conductance(flow, cp)
    actual = supply
    if conductance and heat < target:
        actual = station.secondary_return_temperature_k + heat / conductance
    back, delivered, unmet, capacity = station.evaluate(
        actual, flow, cp, demand
    )
    observation = NetworkObservation(
        flow,
        supply,
        actual,
        back,
        demand,
        delivered,
        unmet,
        capacity,
        request,
        heat,
        max(0.0, supply - actual) if flow else 0.0,
    )
    return candidate, observation
