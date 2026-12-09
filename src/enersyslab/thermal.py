"""Pure zero-capacity circuit reduction around mixed or stratified storage."""

from enersyslab.controllers import (
    boiler_command,
    house_supply_command,
    solar_command,
)
from enersyslab.models import (
    boiler_heat_power,
    collector_outlet,
    delivered_heat,
    heated_outlet,
    heating_demand,
)
from enersyslab.solar import potential_collector_outlet
from enersyslab.substation import substation


def circuit_paths(plant):
    """Resolve tank paths to matching inlets; reject bypass cycles."""
    roles = {}
    supported = {
        "mixed_water_tank",
        "stratified_water_1d",
        "simple_collector",
        "biomass_boiler_simple",
        "synthetic_heating_demand",
        "prescribed_mass_flow",
    }
    for name, component in plant.components.items():
        if component.model not in supported | {
            "quadratic_collector",
            "aggregate_heat_substation",
        }:
            raise ValueError("Unsupported model in weather-driven circuit")
        roles.setdefault(
            "simple_collector"
            if component.model == "quadratic_collector"
            else "synthetic_heating_demand"
            if component.model == "aggregate_heat_substation"
            else component.model,
            [],
        ).append(name)
    tanks = roles.get("mixed_water_tank", []) + roles.get(
        "stratified_water_1d", []
    )
    if len(tanks) != 1:
        raise ValueError("Weather runtime requires exactly one storage")
    for model in supported - {
        "prescribed_mass_flow",
        "mixed_water_tank",
        "stratified_water_1d",
    }:
        if len(roles.get(model, [])) != 1:
            raise ValueError(f"Weather runtime requires exactly one {model}")
    if len({c.medium for c in plant.components.values()}) != 1:
        raise ValueError("Weather runtime requires one common water medium")
    tank = tanks[0]
    successors = {c.source: c.target for c in plant.connections}
    paths, seen = [], set()
    for outlet, inlet in (
        ("charge_out", "charge_in"),
        ("discharge_out", "discharge_in"),
    ):
        endpoint = successors[f"{tank}.{outlet}"]
        path = []
        while endpoint != f"{tank}.{inlet}":
            name, port = endpoint.split(".")
            if name == tank or name in seen or port != "inlet":
                raise ValueError("Circuits must return to matching tank inlet")
            seen.add(name)
            path.append(name)
            endpoint = successors[f"{name}.outlet"]
        paths.append(path)
    if seen != plant.components.keys() - {tank}:
        raise ValueError("Circuit bypasses storage")
    return tank, paths, roles


def circuit_powers(
    plant,
    paths,
    controls,
    flows,
    temperature,
    ambient,
    poa,
    *,
    outlet_temperatures=None,
    solar_pump_on=True,
    charge_in_temperature_k=None,
    enforce_charge_temperature=True,
    observations=None,
    demand_boundary=None,
):
    """Return thermal powers and balanced tank inlet streams in SI units.

    Sequential temperature changes follow declared water connections. Storage
    closes the two paths; no pressure or hydraulic network is solved.
    """
    load = next(
        c
        for c in plant.components.values()
        if c.model in {"synthetic_heating_demand", "aggregate_heat_substation"}
    )
    demand, required = heating_demand(load.parameters, ambient)
    reference = load.parameters["return_temperature_k"]
    if demand_boundary is not None:
        demand = demand_boundary.demand_power_w
        required = demand_boundary.supply_temperature_k
        reference = demand_boundary.return_temperature_k
    if load.model == "aggregate_heat_substation":
        reference = substation(load).secondary_return_temperature_k
    solar = boiler = delivered = 0.0
    streams = []
    if outlet_temperatures is None:
        outlet_temperatures = (temperature, temperature)
    for path, inlet in zip(paths, outlet_temperatures, strict=True):
        house = controls.get(path[0])
        if (
            path is paths[1]
            and house is not None
            and house.model == "house_supply"
        ):
            boiler, delivered, stream = house_circuit(
                plant,
                path,
                controls,
                house,
                demand,
                required,
                inlet,
                observations,
                reference,
            )
            streams.append(stream)
            continue
        active = solar_pump_on if path is paths[0] else True
        if path is paths[0] and charge_in_temperature_k is not None:
            name = next(
                n for n in path if plant.components[n].kind == "solar_thermal"
            )
            collector = plant.components[name]
            control = controls[name]
            cp = plant.media[collector.medium].specific_heat_j_per_kg_k
            potential, _ = potential_collector_outlet(
                collector.parameters,
                poa,
                inlet,
                ambient,
                flows[f"{name}.inlet"],
                cp,
                solar_command(
                    temperature,
                    control.maximum_temperature_k,
                    control.proportional_band_k,
                ),
            )
            # Pure physical admission guard: never mutate sampled controller
            # memory during RK stages or external coupling trials.
            if enforce_charge_temperature:
                active = active and potential > charge_in_temperature_k
        for name in path:
            component = plant.components[name]
            p = component.parameters
            cp = plant.media[component.medium].specific_heat_j_per_kg_k
            flow = flows[f"{name}.inlet"] if active else 0.0
            power = 0.0
            observed = {"inlet_temperature_k": inlet}
            if component.kind == "solar_thermal":
                control = controls[name]
                command = solar_command(
                    temperature,
                    control.maximum_temperature_k,
                    control.proportional_band_k,
                )
                _, solar = collector_outlet(
                    p, poa, inlet, ambient, flow, cp, command
                )
                observed["solar_command"] = command
                if charge_in_temperature_k is not None:
                    observed.update(
                        potential_outlet_temperature_k=potential,
                        receiving_temperature_k=charge_in_temperature_k,
                    )
                solar = solar if active else 0.0
                power = solar
            elif component.model == "biomass_boiler_simple":
                control = controls[name]
                enabled = control.enabled and demand > 0 and flow > 0
                requested = boiler_command(
                    inlet,
                    required,
                    control.maximum_temperature_k,
                    flow,
                    cp,
                    enabled=enabled,
                )
                boiler = boiler_heat_power(p, requested, flow)
                power = boiler
                observed.update(
                    supply_setpoint_temperature_k=min(
                        required, control.maximum_temperature_k
                    ),
                    boiler_enable_command=float(enabled),
                    heat_power_command=requested,
                )
            elif component.kind == "thermal_load":
                delivered = consumer_heat(
                    component, demand, inlet, required, reference, flow, cp
                )
                power = -delivered
                observed.update(
                    supply_setpoint_temperature_k=required,
                    supply_actual_temperature_k=inlet,
                    demand_power_w=demand,
                    delivered_power_w=delivered,
                    unmet_power_w=max(0.0, demand - delivered),
                    return_reference_temperature_k=reference,
                )
            elif component.model == "prescribed_mass_flow":
                observed["mass_flow_command"] = flow
            if flow:
                inlet = heated_outlet(inlet, power, flow, cp)
            observed.update(
                outlet_temperature_k=inlet,
                heat_power_w=power,
                mass_flow_kg_per_s=flow,
            )
            if observations is not None:
                observations[name] = observed
        streams.append((flow, inlet))
    return (
        solar,
        boiler,
        demand,
        delivered,
        max(0.0, demand - delivered),
    ), tuple(streams)


def house_circuit(
    plant,
    path,
    controls,
    control,
    demand,
    required,
    hot,
    observations,
    reference=None,
):
    """Ideal recirculating house assembly with storage injection and bypass.

    Solve its zero-capacity return algebraically, including flow/rating limits.
    Only the injection flow crosses storage ports; the rest recirculates.
    """
    pump, heater, consumer = path
    cp = plant.media[plant.components[pump].medium].specific_heat_j_per_kg_k
    if reference is None:
        reference = plant.components[consumer].parameters[
            "return_temperature_k"
        ]
    flow, fraction = house_supply_command(
        demand,
        required,
        reference,
        hot,
        cp,
        control.minimum_mass_flow_kg_per_s,
        control.maximum_mass_flow_kg_per_s,
    )
    boiler = delivered = 0.0
    supply = returned = mixed = reference
    boiler_control = controls[heater]
    parameters = plant.components[heater].parameters
    enabled = boiler_control.enabled and demand > 0 and flow > 0
    maximum = boiler_control.maximum_temperature_k
    if flow:
        capacity = parameters["nominal_heat_power_w"] if enabled else 0.0
        mixed = min(hot, required) if fraction else reference
        boiler = boiler_heat_power(
            parameters,
            boiler_command(
                mixed, required, maximum, flow, cp, enabled=enabled
            ),
            flow,
        )
        supply = mixed + boiler / (flow * cp)
        delivered = consumer_heat(
            plant.components[consumer],
            demand,
            supply,
            required,
            reference,
            flow,
            cp,
        )
        returned = supply - delivered / (flow * cp)
        if hot <= returned:
            # With no usable storage heat, boiler power equals load extraction.
            # Linear emitter derating gives an exact closed-loop solution.
            conductance = (
                substation(plant.components[consumer]).conductance(flow, cp)
                if plant.components[consumer].model
                == "aggregate_heat_substation"
                else min(demand / (required - reference), flow * cp)
            )
            supply = max(
                reference,
                min(
                    required,
                    maximum,
                    reference + min(demand, capacity) / conductance,
                ),
            )
            delivered = min(
                demand, capacity, conductance * (supply - reference)
            )
            boiler = delivered
            returned = supply - delivered / (flow * cp)
            fraction = 0.0
        else:
            _, fraction = house_supply_command(
                demand,
                required,
                returned,
                hot,
                cp,
                control.minimum_mass_flow_kg_per_s,
                control.maximum_mass_flow_kg_per_s,
            )
        mixed = fraction * hot + (1 - fraction) * returned
    storage_flow = flow * fraction
    if observations is not None:
        common = dict(
            mass_flow_kg_per_s=flow,
            storage_mass_flow_kg_per_s=storage_flow,
            bypass_mass_flow_kg_per_s=flow - storage_flow,
            mixing_valve_command=fraction,
            storage_bypass_command=float(fraction == 0),
            return_temperature_k=returned,
        )
        observations[pump] = dict(
            common,
            inlet_temperature_k=returned,
            outlet_temperature_k=mixed,
            storage_supply_temperature_k=hot,
            mass_flow_command=flow,
            heat_power_w=0.0,
        )
        observations[heater] = dict(
            common,
            inlet_temperature_k=mixed,
            outlet_temperature_k=supply,
            supply_setpoint_temperature_k=min(required, maximum),
            boiler_enable_command=float(enabled),
            heat_power_command=boiler_command(
                mixed, required, maximum, flow, cp, enabled=enabled
            ),
            heat_power_w=boiler,
        )
        observations[consumer] = dict(
            common,
            inlet_temperature_k=supply,
            outlet_temperature_k=returned,
            return_reference_temperature_k=reference,
            supply_setpoint_temperature_k=required,
            supply_actual_temperature_k=supply,
            demand_power_w=demand,
            delivered_power_w=delivered,
            unmet_power_w=max(0.0, demand - delivered),
            heat_power_w=-delivered,
        )
    return boiler, delivered, (storage_flow, returned)


def consumer_heat(component, demand, supply, required, reference, flow, cp):
    """Select extraction through the common network ports."""
    if component.model == "aggregate_heat_substation":
        return substation(component).evaluate(supply, flow, cp, demand)[1]
    return delivered_heat(demand, supply, required, reference, flow, cp)
