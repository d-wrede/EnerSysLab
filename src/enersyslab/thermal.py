"""Pure zero-capacity circuit reduction around one mixed storage tank."""

from enersyslab.controllers import boiler_command, solar_command
from enersyslab.models import (
    collector_power,
    delivered_heat,
    heated_outlet,
    heating_demand,
)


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
        if component.model not in supported:
            raise ValueError("Unsupported model in weather-driven circuit")
        roles.setdefault(component.model, []).append(name)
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
):
    """Return thermal powers and balanced tank inlet streams in SI units.

    Sequential temperature changes follow declared water connections. Storage
    closes the two paths; no pressure or hydraulic network is solved.
    """
    load = next(
        c
        for c in plant.components.values()
        if c.model == "synthetic_heating_demand"
    )
    demand, required = heating_demand(load.parameters, ambient)
    solar = boiler = delivered = 0.0
    streams = []
    if outlet_temperatures is None:
        outlet_temperatures = (temperature, temperature)
    for path, inlet in zip(paths, outlet_temperatures, strict=True):
        for name in path:
            component = plant.components[name]
            p = component.parameters
            cp = plant.media[component.medium].specific_heat_j_per_kg_k
            flow = flows[f"{name}.inlet"]
            power = 0.0
            if component.model == "simple_collector":
                control = controls[name]
                solar = collector_power(
                    p, poa, inlet, ambient
                ) * solar_command(
                    temperature,
                    control.maximum_temperature_k,
                    control.proportional_band_k,
                )
                power = solar
            elif component.model == "biomass_boiler_simple":
                control = controls[name]
                boiler = min(
                    p["nominal_heat_power_w"],
                    boiler_command(
                        inlet,
                        required,
                        control.maximum_temperature_k,
                        flow,
                        cp,
                    ),
                )
                power = boiler
            elif component.model == "synthetic_heating_demand":
                delivered = delivered_heat(
                    demand,
                    inlet,
                    required,
                    p["return_temperature_k"],
                    flow,
                    cp,
                )
                power = -delivered
            inlet = heated_outlet(inlet, power, flow, cp)
        streams.append((flow, inlet))
    return (
        solar,
        boiler,
        demand,
        delivered,
        max(0.0, demand - delivered),
    ), tuple(streams)
