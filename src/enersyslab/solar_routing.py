"""Pure control and power reduction for the explicit two-field valve assembly.

Each field has a separate ideal heat exchanger to its receiver. Heat sent to
network and storage is divided from one collector power, never counted twice.
"""

from enersyslab.models import collector_power

ROLES = {
    "ptes": "stratified_water_1d",
    "buffer": "mixed_water_tank",
    "existing_collectors": "simple_collector",
    "new_collectors": "simple_collector",
    "existing_pump": "prescribed_mass_flow",
    "solar_pump": "prescribed_mass_flow",
    "buffer_load_pump": "prescribed_mass_flow",
    "load_pump": "prescribed_mass_flow",
    "boiler": "biomass_boiler_simple",
    "consumers": "synthetic_heating_demand",
}
# These loops describe the storage branches. The routing assembly also owns
# ideal network heat exchangers and bypass valves ahead of these branches.
LOOPS = (
    (
        "ptes.charge_out",
        "solar_pump.inlet",
        "solar_pump.outlet",
        "new_collectors.inlet",
        "new_collectors.outlet",
        "ptes.charge_in",
    ),
    (
        "buffer.charge_out",
        "existing_pump.inlet",
        "existing_pump.outlet",
        "existing_collectors.inlet",
        "existing_collectors.outlet",
        "buffer.charge_in",
    ),
    (
        "ptes.discharge_out",
        "load_pump.inlet",
        "load_pump.outlet",
        "boiler.inlet",
        "boiler.outlet",
        "consumers.inlet",
        "consumers.outlet",
        "ptes.discharge_in",
    ),
    (
        "buffer.discharge_out",
        "buffer_load_pump.inlet",
        "buffer_load_pump.outlet",
        "buffer.discharge_in",
    ),
)


def validate_routing(plant, controls):
    """Reject configurations the reduced physical assembly cannot execute."""
    if controls.routing is None:
        raise ValueError("Two-field plant requires routing controls")
    if {n: c.model for n, c in plant.components.items()} != ROLES:
        raise ValueError("Two-field assembly requires its declared roles")
    if len({c.medium for c in plant.components.values()}) != 1:
        raise ValueError("Two-field assembly requires one water medium")
    expected = {
        (loop[i], loop[i + 1])
        for loop in LOOPS
        for i in range(0, len(loop), 2)
    }
    if {(c.source, c.target) for c in plant.connections} != expected:
        raise ValueError("Unsupported two-field storage branch topology")
    owners = {c.actuator: c for c in controls.controllers.values()}
    if len(owners) != len(controls.controllers) or {
        k: c.model for k, c in owners.items()
    } != {
        "existing_collectors": "solar_proportional",
        "new_collectors": "solar_proportional",
        "boiler": "boiler_supply",
    }:
        raise ValueError(
            "Routing owns pumps; configure both fields and boiler"
        )
    if any(
        c.maximum_temperature_k != controls.routing.maximum_temperature_k
        for n, c in owners.items()
        if n != "boiler"
    ):
        raise ValueError("Collector and routing temperature limits must agree")


def route_heat(
    plant,
    control,
    temperatures,
    ambient,
    poa,
    demand,
    supply,
    returned,
    *,
    buffer_charge_limit=float("inf"),
    buffer_discharge_limit=float("inf"),
):
    """Return W and PTES inlet streams from SI observations.

    Direct and charge modes share field area/flow fractions that sum to one.
    Each mode uses its own return temperature; a hot store cannot block direct
    operation. Fractions represent an ideal parallel field/exchanger split.
    Storage heat may preheat network return below its supply setpoint; pellet
    supplies the remaining network power downstream of both storage branches.
    """
    cp = next(iter(plant.media.values())).specific_heat_j_per_kg_k
    bottom, hot, top, buffer = temperatures
    left = demand
    rates = {}
    for field, pump, receiver, receiving, ceiling in (
        ("existing", "existing_pump", buffer, buffer, buffer_charge_limit),
        ("new", "solar_pump", bottom, top, float("inf")),
    ):
        p = plant.components[f"{field}_collectors"].parameters
        flow = plant.components[pump].parameters["mass_flow_kg_per_s"]
        direct_potential = collector_power(p, poa, returned, ambient)
        direct_outlet = min(
            control.maximum_temperature_k,
            returned + direct_potential / (flow * cp),
        )
        direct_available = max(0.0, flow * cp * (direct_outlet - returned))
        direct = (
            min(left, direct_available)
            if (direct_outlet >= supply + control.direct_margin_k)
            else 0.0
        )
        left -= direct
        fraction = direct / direct_available if direct_available else 0.0
        # Only the unallocated field fraction can operate at storage return.
        charge_potential = collector_power(p, poa, receiver, ambient)
        charge_outlet = min(
            control.maximum_temperature_k,
            receiver + charge_potential / (flow * cp),
        )
        charge_available = max(0.0, flow * cp * (charge_outlet - receiver))
        charge = (
            min((1 - fraction) * charge_available, ceiling)
            if (
                charge_outlet >= receiving + control.charge_difference_k
                and receiving < control.maximum_temperature_k
            )
            else 0.0
        )
        rates[f"{field}_direct"] = direct
        rates[f"{field}_charge"] = charge
        potential = (
            fraction * direct_potential + (1 - fraction) * charge_potential
        )
        rates[f"{field}_curtailed"] = max(0.0, potential - direct - charge)
        rates[f"{field}_outlet_temperature_k"] = (
            direct_outlet if direct else charge_outlet
        )
    # Remaining network flow is heated in series by buffer, PTES and pellet.
    # Limit each exchanger by this flow's available temperature lift. Merely
    # capping heat by demand could otherwise serve 60 C load from 50 C water.
    network_conductance = left / (supply - returned)
    buffer_power = min(
        left,
        network_conductance * max(0, buffer - returned),
        buffer_discharge_limit,
        plant.components["buffer_load_pump"].parameters["mass_flow_kg_per_s"]
        * cp
        * max(0, buffer - returned),
    )
    if buffer < returned + control.discharge_margin_k:
        buffer_power = 0.0
    left -= buffer_power
    ptes_return = returned + (
        buffer_power / network_conductance if network_conductance else 0.0
    )
    ptes_power = min(
        left,
        network_conductance * max(0, hot - ptes_return),
        plant.components["load_pump"].parameters["mass_flow_kg_per_s"]
        * cp
        * max(0, hot - ptes_return),
    )
    if hot < ptes_return + control.discharge_margin_k:
        ptes_power = 0.0
    left -= ptes_power
    rates.update(
        buffer_discharge=buffer_power, ptes_discharge=ptes_power, demand=demand
    )
    charge = rates["new_charge"]
    # Ideal exchangers conserve power; no cold-water upper injection.
    nominal = plant.components["solar_pump"].parameters["mass_flow_kg_per_s"]
    inlet = max(
        top + control.charge_difference_k,
        bottom + charge / (cp * nominal),
        bottom + 1.0,
    )
    charge_flow = charge / (cp * (inlet - bottom)) if charge else 0.0
    discharge_flow = (
        ptes_power / (cp * (hot - ptes_return)) if ptes_power else 0.0
    )
    return rates, ((charge_flow, inlet), (discharge_flow, ptes_return)), left
