"""Physical acceptance checks on native, accepted weather-run observations.

These checks verify the reduced water circuit, not pressure hydraulics or site
calibration. Conservation of storage/interface integrals is checked separately.
"""

import numpy as np


def physical_checks(plant, times, steps, observations, temperatures, duration):
    """Return residuals and limits; nonfinite evidence always fails."""
    checks = {}

    def check(name, residual, tolerance, unit):
        values = np.asarray(residual)
        maximum = float(np.max(np.abs(values)))
        checks[name] = {
            "maximum_absolute_residual": maximum
            if np.isfinite(maximum)
            else None,
            "tolerance": tolerance,
            "unit": unit,
            "passed": bool(
                np.all(np.isfinite(values)) and maximum <= tolerance
            ),
        }

    first = observations if isinstance(observations, dict) else observations[0]

    def column(name, channel):
        if isinstance(observations, dict):
            return np.asarray(observations[name][channel])
        return np.array([row[name][channel] for row in observations])

    times, steps = np.asarray(times), np.asarray(steps)
    check("native_initial_time", [times[0], steps[0]], 1e-9, "s")
    check("completed_duration", times[-1] - duration, 1e-7, "s")
    check("native_step_sizes", np.diff(times) - steps[1:], 1e-7, "s")
    check("positive_steps", np.minimum(steps[1:], 0), 0, "s")
    checks["positive_steps"]["passed"] &= bool(np.all(steps[1:] > 0))
    temperatures = np.asarray(temperatures)
    check(
        "liquid_water_range",
        np.maximum(
            np.maximum(273.15 - temperatures, temperatures - 373.15), 0
        ),
        1e-7,
        "K",
    )
    for name in first:
        component = plant.components[name]
        cp = plant.media[component.medium].specific_heat_j_per_kg_k
        flow = column(name, "mass_flow_kg_per_s")
        inlet = column(name, "inlet_temperature_k")
        outlet = column(name, "outlet_temperature_k")
        power = column(name, "heat_power_w")
        check(f"{name}.nonnegative_flow", np.minimum(flow, 0), 1e-12, "kg/s")
        if "bypass_mass_flow_kg_per_s" in first[name]:
            storage = column(name, "storage_mass_flow_kg_per_s")
            bypass = column(name, "bypass_mass_flow_kg_per_s")
            check(f"{name}.mass", flow - storage - bypass, 1e-10, "kg/s")
            check(
                f"{name}.branches_nonnegative",
                np.minimum(np.stack([storage, bypass]), 0),
                1e-12,
                "kg/s",
            )
        if "storage_supply_temperature_k" in first[name]:
            hot = column(name, "storage_supply_temperature_k")
            check(
                f"{name}.mixing_energy",
                cp * (flow * outlet - storage * hot - bypass * inlet),
                1e-5,
                "W",
            )
            check(
                f"{name}.no_boiler_storage_charging",
                np.minimum(storage * cp * (hot - inlet), 0),
                1e-5,
                "W",
            )
        else:
            check(
                f"{name}.energy",
                flow * cp * (outlet - inlet) - power,
                1e-5,
                "W",
            )
        if component.model == "prescribed_mass_flow":
            maximum = component.parameters["mass_flow_kg_per_s"]
            check(
                f"{name}.flow_limit",
                np.maximum(flow - maximum, 0),
                1e-10,
                "kg/s",
            )
        if component.model == "biomass_boiler_simple":
            rating = component.parameters["nominal_heat_power_w"]
            check(
                f"{name}.rating",
                np.maximum(np.maximum(-power, power - rating), 0),
                1e-7,
                "W",
            )
        if component.kind == "thermal_load":
            demand = column(name, "demand_power_w")
            if "bypass_mass_flow_kg_per_s" in first[name]:
                required = column(name, "supply_setpoint_temperature_k")
                reference = (
                    column(name, "return_reference_temperature_k")
                    if "return_reference_temperature_k" in first[name]
                    else component.parameters["return_temperature_k"]
                )
                check(
                    f"{name}.supply_limit",
                    np.maximum(inlet - required, 0),
                    1e-7,
                    "K",
                )
                check(
                    f"{name}.return_limit",
                    np.maximum(reference - outlet, 0),
                    1e-7,
                    "K",
                )
            check(
                f"{name}.demand",
                np.maximum(np.maximum(power, -power - demand), 0),
                1e-5,
                "W",
            )
        if component.model == "aggregate_heat_substation":
            from enersyslab.substation import substation

            station = substation(component)
            expected = np.array(
                [
                    station.evaluate(t, m, cp, d)[1]
                    for t, m, d in zip(
                        inlet,
                        flow,
                        column(name, "demand_power_w"),
                        strict=True,
                    )
                ]
            )
            check(f"{name}.finite_ua_transfer", -power - expected, 1e-5, "W")
        if component.kind == "solar_thermal":
            check(f"{name}.nonnegative_yield", np.minimum(power, 0), 1e-7, "W")
            if "receiving_temperature_k" in first[name]:
                receiving = column(name, "receiving_temperature_k")
                check(
                    f"{name}.charge_temperature",
                    np.where(flow > 0, np.maximum(receiving - outlet, 0), 0),
                    1e-7,
                    "K",
                )
    for connection in plant.connections:
        source = connection.source.split(".")[0]
        target = connection.target.split(".")[0]
        # Storage connections use the independent integrated port/interface
        # gates; house bypass is checked at its mixing node above.
        if source not in first or target not in first:
            continue
        check(
            f"{source}->{target}.temperature",
            column(source, "outlet_temperature_k")
            - column(target, "inlet_temperature_k"),
            1e-8,
            "K",
        )
        check(
            f"{source}->{target}.mass",
            column(source, "mass_flow_kg_per_s")
            - column(target, "mass_flow_kg_per_s"),
            1e-10,
            "kg/s",
        )
    return {
        "passed": all(c["passed"] for c in checks.values()),
        "checks": checks,
    }
