"""Pure control and power reduction for solar/storage valve assemblies.

One or two fields serve ideal network and storage exchangers. Heat sent to
network and storage is divided from collector power, never counted twice.
"""

from scipy.optimize import brentq

from enersyslab.component_roles import role_component, role_name
from enersyslab.models import collector_outlet
from enersyslab.pipes import thermal_pipe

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


PIPE_NAMES = ("solar_supply_pipe", "solar_return_pipe")
PIPE_QUANTITIES = (
    "inlet_temperature_k",
    "outlet_temperature_k",
    "mass_flow_kg_per_s",
    "loss_power_w",
)


def _routing_loops(plant):
    if "collectors" in plant.components:
        return (
            (
                "ptes.charge_out",
                "solar_pump.inlet",
                "solar_pump.outlet",
                "solar_return_pipe.inlet",
                "solar_return_pipe.outlet",
                "collectors.inlet",
                "collectors.outlet",
                "solar_supply_pipe.inlet",
                "solar_supply_pipe.outlet",
                "ptes.charge_in",
            ),
            (
                "buffer.charge_out",
                "existing_pump.inlet",
                "existing_pump.outlet",
                "buffer.charge_in",
            ),
            *LOOPS[2:],
        )
    if "solar_supply_pipe" not in plant.components:
        return LOOPS
    return (
        (
            "ptes.charge_out",
            "solar_pump.inlet",
            "solar_pump.outlet",
            "solar_return_pipe.inlet",
            "solar_return_pipe.outlet",
            "new_collectors.inlet",
            "new_collectors.outlet",
            "solar_supply_pipe.inlet",
            "solar_supply_pipe.outlet",
            "ptes.charge_in",
        ),
        *LOOPS[1:],
    )


def routing_loops(plant):
    loops = _routing_loops(plant)
    if plant.components["boiler"].model == "pellet_boiler_dynamic":
        loops = tuple(
            tuple(
                port
                for item in loop
                for port in (
                    (item, "boiler_2.inlet", "boiler_2.outlet")
                    if item == "boiler.outlet"
                    else (item,)
                )
            )
            for loop in loops
        )
    return tuple(
        tuple(
            role_name(plant, endpoint.split(".")[0])
            + "."
            + endpoint.split(".")[1]
            for endpoint in loop
        )
        for loop in loops
    )


def piped_operating_point(
    plant,
    control,
    poa,
    ambient,
    returned,
    required,
    cp,
    flow,
    limits,
    forced_flow=None,
    maximum_delivery_temperature_k=None,
):
    """Full-field branch point; admission observes delivered temperature."""
    numerics = getattr(plant, "numerics", None)
    work = getattr(plant, "numerical_work", {})
    work["solar_calls"] = work.get("solar_calls", 0) + 1
    supply = thermal_pipe(**plant.components[PIPE_NAMES[0]].parameters)
    back = thermal_pipe(**plant.components[PIPE_NAMES[1]].parameters)
    name = (
        "collectors" if "collectors" in plant.components else "new_collectors"
    )
    parameters = plant.components[name].parameters

    def evaluate(mass, *, unbounded=False):
        work["solar_evaluations"] = work.get("solar_evaluations", 0) + 1
        inlet, back_loss = back.evaluate(returned, mass, cp)
        outlet, _ = collector_outlet(parameters, poa, inlet, ambient, mass, cp)
        maximum = control.maximum_temperature_k
        if maximum_delivery_temperature_k is not None and (
            maximum_delivery_temperature_k < maximum
            or maximum_delivery_temperature_k < supply.ambient_temperature_k
        ):
            from math import exp

            maximum = min(
                maximum,
                supply.ambient_temperature_k
                + (
                    maximum_delivery_temperature_k
                    - supply.ambient_temperature_k
                )
                * exp(
                    supply.length_m
                    * supply.linear_loss_w_per_m_k
                    / (mass * cp)
                ),
            )
        # Ideal thermal power modulation; the difference from the unbounded
        # collector point is accounted for in the final routing diagnostics.
        if not unbounded:
            outlet = min(maximum, outlet)
        delivered, supply_loss = supply.evaluate(outlet, mass, cp)
        net = mass * cp * (delivered - returned)
        return (
            mass,
            delivered,
            net,
            (outlet, delivered, returned, inlet, supply_loss, back_loss),
        )

    upper = forced_flow or (
        limits.maximum_mass_flow_kg_per_s if limits else flow
    )
    lower = (
        upper
        if forced_flow or not limits
        else limits.minimum_mass_flow_kg_per_s
    )
    point = evaluate(upper)
    # A capped collector and a lossy supply pipe impose a *minimum* flow
    # for admission. Restrict the bracket analytically before solving the
    # decreasing, unbounded heating branch. Otherwise both endpoints can fail
    # even though an interior flow is feasible.
    if (
        maximum_delivery_temperature_k is not None
        and required > maximum_delivery_temperature_k
    ):
        return 0.0, returned, 0.0, (returned,) * 4 + (0.0, 0.0)
    ua = supply.length_m * supply.linear_loss_w_per_m_k
    air = supply.ambient_temperature_k
    if (
        getattr(control, "charge_target_limit_temperature_k", None) is not None
        and point[1] < required
        and ua > 0
        and required > air
    ):
        from math import log, nextafter

        maximum = control.maximum_temperature_k
        if required >= maximum:
            return 0.0, returned, 0.0, (returned,) * 4 + (0.0, 0.0)
        target = min(required + 1e-9, (required + maximum) / 2)
        minimum_delivery_flow = ua / (
            cp * log((maximum - air) / (target - air))
        )
        if minimum_delivery_flow > upper:
            return 0.0, returned, 0.0, (returned,) * 4 + (0.0, 0.0)
        lower = max(lower, nextafter(minimum_delivery_flow, upper))
    if (
        point[1] < required
        and lower < upper
        and evaluate(lower)[1] >= required
    ):
        feasible = evaluate(lower)
        # Only solve temperature on this frozen collector/pipe branch. The
        # routing/admission predicate is deliberately outside Brent's root.
        # With nonnegative inlet-to-air lift, the quadratic heating root is
        # continuous through zero useful power. Subambient quadratic inputs
        # retain the conservative feasibility bisection below.
        continuous = (
            "eta_0" not in parameters
            or min(
                back.evaluate(returned, mass, cp)[0] for mass in (lower, upper)
            )
            >= ambient
        )
        if continuous:
            target = required + 1e-10  # round toward the feasible side, K
            # A request equal to an inlet limit creates a flat clipped
            # temperature. Solve its unbounded heating branch to locate the
            # largest feasible flow rather than returning the first plateau.
            unbounded_root = (
                getattr(control, "charge_target_limit_temperature_k", None)
                is not None
                and feasible[1] <= target
            )
            root_feasible = (
                evaluate(lower, unbounded=True) if unbounded_root else feasible
            )
            if root_feasible[1] > target:
                root = brentq(
                    lambda mass: (
                        evaluate(mass, unbounded=unbounded_root)[1] - target
                    ),
                    lower,
                    upper,
                    xtol=(
                        numerics.solar_mass_flow_tolerance_kg_per_s
                        if numerics
                        else 1e-13
                    ),
                    full_output=True,
                )
                root, info = root
                work["solar_root_calls"] = work.get("solar_root_calls", 0) + 1
                work["solar_root_iterations"] = (
                    work.get("solar_root_iterations", 0) + info.iterations
                )
                work["solar_root_function_evaluations"] = (
                    work.get("solar_root_function_evaluations", 0)
                    + info.function_calls
                )
                candidate = evaluate(root)
                work["solar_max_root_temperature_residual_k"] = max(
                    work.get("solar_max_root_temperature_residual_k", 0),
                    abs(candidate[1] - target),
                )
                if candidate[1] >= required and candidate[2] > 0:
                    return candidate
            elif feasible[2] > 0:
                return feasible
        work["solar_fallbacks"] = work.get("solar_fallbacks", 0) + 1
        for _ in range(40):
            middle = (lower + upper) / 2
            candidate = evaluate(middle)
            if candidate[1] >= required:
                lower, feasible = middle, candidate
            else:
                upper = middle
            if (upper - lower) * cp * abs(
                feasible[1] - returned
            ) <= 1e-5 and abs(feasible[1] - required) <= 1e-8:
                break
        point = feasible
    if point[1] < required or point[2] <= 0:
        return 0.0, returned, 0.0, (returned,) * 4 + (0.0, 0.0)
    return point


def route_piped_field(
    plant,
    control,
    poa,
    ambient,
    returned,
    receiver,
    receiving,
    supply,
    demand,
    cp,
    running,
    *,
    charge_enabled=True,
):
    """One shared pipe pair and collector; ideal parallel receiver exchangers.

    Return streams mix before the return pipe. All admitted water traverses
    both pipes, with one common collector and delivered outlet temperature.
    """
    from math import exp

    flow = plant.components["solar_pump"].parameters["mass_flow_kg_per_s"]
    limits = control.field_flows.get("new")
    direct_required = supply + control.direct_margin_k
    charge_required = control.charge_target(
        receiving, running.get("new_charge", False)
    )
    if not running.get("new_direct", False):
        direct_required += control.startup_difference_k

    storage_maximum = (
        control.maximum_storage_temperature_k or control.maximum_temperature_k
    )

    storage_available = receiving < storage_maximum or (
        control.charge_target_limit_temperature_k is not None
        and receiving <= storage_maximum
    )

    def point(return_temperature, required, forced=None, *, charging=False):
        return piped_operating_point(
            plant,
            control,
            poa,
            ambient,
            return_temperature,
            required,
            cp,
            flow,
            limits,
            forced_flow=forced,
            maximum_delivery_temperature_k=(
                control.maximum_charge_temperature_k if charging else None
            ),
        )

    direct_point = point(returned, direct_required)
    mass, outlet, net, observations = direct_point
    direct = charge = 0.0
    mixed_return = receiver
    shared = False
    if (
        getattr(plant, "prefer_direct_solar", False)
        and poa > 0
        and demand > 0
        and charge_enabled
        and storage_available
    ):
        required = max(direct_required, charge_required)
        maximum = limits.maximum_mass_flow_kg_per_s if limits else flow
        minimum = limits.minimum_mass_flow_kg_per_s if limits else flow
        candidate = None
        fraction = 0.0
        work = getattr(plant, "numerical_work", {})

        # First use maximum common flow. Admission follows the continuous
        # enthalpy solve, not the colder pure-network operating point.
        def split(share):
            mixed = share * returned + (1 - share) * receiver
            result = point(mixed, 1.0, maximum, charging=True)
            duty = share * maximum * cp * (result[1] - returned)
            return result, duty

        if split(1.0)[1] > demand:
            fraction, info = brentq(
                lambda share: split(share)[1] - demand,
                0.0,
                1.0,
                xtol=1e-14,
                full_output=True,
            )
            trial, _ = split(fraction)
            work["solar_split_root_calls"] = (
                work.get("solar_split_root_calls", 0) + 1
            )
            work["solar_split_root_iterations"] = (
                work.get("solar_split_root_iterations", 0) + info.iterations
            )
            work["solar_split_root_function_evaluations"] = (
                work.get("solar_split_root_function_evaluations", 0)
                + info.function_calls
            )
            if trial[0] and trial[1] >= required:
                candidate = trial
        if candidate is None:
            # At the admission temperature the network branch flow is
            # analytical. Solve only the remaining common flow, with its
            # actual mixed return. No nested mass-flow or storage solver.
            target = required + 1e-10
            network_flow = demand / (cp * (target - returned))
            lower = max(minimum, network_flow)

            def at_flow(common_flow):
                share = network_flow / common_flow
                mixed = share * returned + (1 - share) * receiver
                return point(mixed, 1.0, common_flow, charging=True)

            if lower < maximum:
                low_point, high_point = at_flow(lower), at_flow(maximum)
                if low_point[0] and low_point[1] >= target > high_point[1]:
                    common_flow, info = brentq(
                        lambda value: at_flow(value)[1] - target,
                        lower,
                        maximum,
                        xtol=1e-13,
                        full_output=True,
                    )
                    candidate = at_flow(common_flow)
                    fraction = network_flow / common_flow
                    work["solar_split_root_calls"] = (
                        work.get("solar_split_root_calls", 0) + 1
                    )
                    work["solar_split_root_iterations"] = (
                        work.get("solar_split_root_iterations", 0)
                        + info.iterations
                    )
                    work["solar_split_root_function_evaluations"] = (
                        work.get("solar_split_root_function_evaluations", 0)
                        + info.function_calls
                    )
        if (
            candidate is not None
            and candidate[0]
            and candidate[1] >= required
            and candidate[1] > receiver
        ):
            mass, outlet, net, observations = candidate
            direct = min(demand, fraction * mass * cp * (outlet - returned))
            charge = max(0.0, net - direct)
            mixed_return = fraction * returned + (1 - fraction) * receiver
            shared = charge > 0
    if not shared and demand > 0 and mass:
        mixed_return = returned
        # First try splitting the full stream between network and storage.
        if charge_enabled and outlet >= charge_required and storage_available:
            lower, upper = 0.0, 1.0
            for _ in range(45):
                fraction = (lower + upper) / 2
                mixed = fraction * returned + (1 - fraction) * receiver
                candidate = point(
                    mixed,
                    max(direct_required, charge_required),
                    mass,
                    charging=True,
                )
                candidate_direct = (
                    fraction * mass * cp * (candidate[1] - returned)
                )
                if candidate[0] and candidate_direct >= demand:
                    upper = fraction
                else:
                    lower = fraction
                # The predicate includes admission, so it can jump at a
                # control threshold. Bound enthalpy uncertainty rather than
                # treating this feasibility search as a continuous root.
                if (upper - lower) * mass * cp * max(
                    abs(control.maximum_temperature_k - returned),
                    abs(receiver - returned),
                ) <= 1e-5:
                    break
            fraction = upper
            mixed = fraction * returned + (1 - fraction) * receiver
            candidate = point(
                mixed,
                max(direct_required, charge_required),
                mass,
                charging=True,
            )
            if candidate[0] and candidate[1] > receiver:
                mixed_return = mixed
                mass, outlet, net, observations = candidate
                direct = min(
                    demand, fraction * mass * cp * (outlet - returned)
                )
                charge = max(0.0, net - direct)
        if not charge:
            # Demand-limited direct operation reduces flow before curtailing
            # collector power, retaining the delivered admission temperature.
            mass = min(
                direct_point[0], demand / (cp * (direct_required - returned))
            )
            minimum = limits.minimum_mass_flow_kg_per_s if limits else 0.0
            candidate = (
                point(returned, direct_required, mass)
                if mass >= minimum
                else (0,)
            )
            if candidate[0]:
                mass, outlet, net, observations = candidate
                mixed_return = returned
                direct = min(demand, net)
                outlet = returned + direct / (mass * cp)
                # Invert the supply pipe for the modulated collector outlet.
                pipe = thermal_pipe(
                    **plant.components[PIPE_NAMES[0]].parameters
                )
                hot = pipe.ambient_temperature_k + (
                    outlet - pipe.ambient_temperature_k
                ) * exp(
                    pipe.length_m * pipe.linear_loss_w_per_m_k / (mass * cp)
                )
                observations = (
                    hot,
                    outlet,
                    returned,
                    observations[3],
                    mass * cp * (hot - outlet),
                    observations[5],
                )
            else:
                mass = 0.0
    if not direct and not charge and charge_enabled:
        mass, outlet, net, observations = point(
            receiver, charge_required, charging=True
        )
        mixed_return = receiver
        if mass and storage_available:
            charge = net
        else:
            mass = 0.0
    if not direct and not charge:
        mass = 0.0
    if not mass:
        observations = (mixed_return,) * 4 + (0.0, 0.0)
        outlet = mixed_return
    rates = dict(
        new_direct=direct,
        new_charge=charge,
        new_mass_flow_kg_per_s=mass,
        new_direct_mass_flow_kg_per_s=(
            direct / (cp * (outlet - returned)) if direct else 0.0
        ),
        new_charge_mass_flow_kg_per_s=(
            charge / (cp * (outlet - receiver)) if charge else 0.0
        ),
        new_direct_outlet_temperature_k=outlet,
        new_charge_outlet_temperature_k=outlet,
        new_outlet_temperature_k=outlet,
    )
    for i, name in enumerate(PIPE_NAMES):
        a, b = (0, 1) if i == 0 else (2, 3)
        values = (observations[a], observations[b], mass, observations[4 + i])
        rates.update(
            {
                f"{name}_{q}": v
                for q, v in zip(PIPE_QUANTITIES, values, strict=True)
            }
        )
        rates[f"{name}_loss"] = observations[4 + i]
    collector = mass * cp * (observations[0] - observations[3])
    rates["new_collector"] = collector
    name = (
        "collectors" if "collectors" in plant.components else "new_collectors"
    )
    unbounded_outlet, potential = outlet, 0.0
    if mass:
        unbounded_outlet, potential = collector_outlet(
            plant.components[name].parameters,
            poa,
            observations[3],
            ambient,
            mass,
            cp,
        )
    # No-flow potential is not an exchanged or recoverable energy loss.
    curtailed = max(0.0, potential - collector) if mass else 0.0
    maximum_flow = limits.maximum_mass_flow_kg_per_s if limits else flow
    thermal_limit = control.maximum_temperature_k
    if (
        charge
        and control.maximum_charge_temperature_k is not None
        and (
            control.maximum_charge_temperature_k < thermal_limit
            or control.maximum_charge_temperature_k
            < plant.components[PIPE_NAMES[0]].parameters[
                "ambient_temperature_k"
            ]
        )
    ):
        pipe = thermal_pipe(**plant.components[PIPE_NAMES[0]].parameters)
        thermal_limit = min(
            thermal_limit,
            pipe.ambient_temperature_k
            + (
                control.maximum_charge_temperature_k
                - pipe.ambient_temperature_k
            )
            * exp(pipe.length_m * pipe.linear_loss_w_per_m_k / (mass * cp)),
        )
    thermal_curtailed = mass * cp * max(0.0, unbounded_outlet - thermal_limit)
    rates.update(
        new_curtailed=curtailed,
        new_charge_target_temperature_k=charge_required,
        new_charge_actual_temperature_k=outlet,
        new_collector_outlet_temperature_k=observations[0],
        new_charge_top_difference_k=outlet - receiving,
        new_unbounded_outlet_temperature_k=(
            unbounded_outlet if mass else outlet
        ),
        new_thermal_curtailment_power_w=thermal_curtailed,
        new_sink_curtailment_power_w=max(0.0, curtailed - thermal_curtailed),
        new_thermal_curtailment_active=float(thermal_curtailed > 1e-6),
        new_mass_flow_limited=float(mass > 0 and mass >= maximum_flow - 1e-10),
        new_operating_mode=float(bool(direct)) + 2.0 * bool(charge),
        new_storage_temperature_limited=float(not storage_available),
        new_no_heat_sink=float(
            not mass
            and (not charge_enabled or not storage_available)
            and demand <= 0
        ),
        new_temperature_unreachable=float(
            not mass
            and poa > 0
            and (demand > 0 or (charge_enabled and storage_available))
        ),
    )
    return rates


def validate_routing(plant, controls):
    """Reject configurations the reduced physical assembly cannot execute."""
    if controls.routing is None:
        raise ValueError("Solar routing requires routing controls")
    if "solar_supply_pipe" not in plant.components and (
        controls.routing.maximum_charge_temperature_k is not None
        or controls.routing.maximum_storage_temperature_k is not None
    ):
        raise ValueError(
            "Separate solar thermal limits require the piped field"
        )
    roles = dict(ROLES)
    if plant.components["buffer"].model == "stratified_water_1d":
        roles["buffer"] = "stratified_water_1d"
        if (
            plant.components["buffer"].parameters["loss_model"]
            == "transient_ground"
        ):
            raise ValueError("Routed buffer requires an ambient loss model")
    dynamic = plant.components["boiler"].model == "pellet_boiler_dynamic"
    if dynamic:
        roles.update(
            boiler="pellet_boiler_dynamic", boiler_2="pellet_boiler_dynamic"
        )
    combined = "collectors" in plant.components
    if combined:
        roles.pop("existing_collectors")
        roles.pop("new_collectors")
        roles["collectors"] = "simple_collector"
        if "new" not in controls.routing.field_flows:
            raise ValueError("Combined field requires common flow limits")
        if not all(n in plant.components for n in PIPE_NAMES):
            raise ValueError("Combined field requires the shared pipe pair")
    if any(n in plant.components for n in PIPE_NAMES):
        roles.update({n: "stationary_thermal_pipe" for n in PIPE_NAMES})
    if plant.components["consumers"].model == "aggregate_heat_substation":
        roles["consumers"] = "aggregate_heat_substation"
    roles = {role_name(plant, n): model for n, model in roles.items()}
    actual = {
        n: "simple_collector" if c.model == "quadratic_collector" else c.model
        for n, c in plant.components.items()
    }
    if actual != roles:
        raise ValueError("Solar assembly requires its declared roles")
    if combined and (
        role_component(plant, "existing_pump").parameters["mass_flow_kg_per_s"]
        >= plant.components["solar_pump"].parameters["mass_flow_kg_per_s"]
    ):
        raise ValueError("Buffer branch flow must be below total solar flow")
    if len({c.medium for c in plant.components.values()}) != 1:
        raise ValueError("Solar assembly requires one water medium")
    expected = {
        (loop[i], loop[i + 1])
        for loop in routing_loops(plant)
        for i in range(0, len(loop), 2)
    }
    if {(c.source, c.target) for c in plant.connections} != expected:
        raise ValueError("Unsupported solar storage branch topology")
    owners = {c.actuator: c for c in controls.controllers.values()}
    expected_owners = (
        {
            "collectors": "solar_proportional",
            "boiler": "boiler_supply",
        }
        if combined
        else {
            "existing_collectors": "solar_proportional",
            "new_collectors": "solar_proportional",
            "boiler": "boiler_supply",
        }
    )
    if dynamic:
        expected_owners["boiler"] = "pellet_cascade"
        owner = owners.get("boiler")
        if owner is None or getattr(owner, "follower", None) != "boiler_2":
            raise ValueError("Pellet cascade requires boiler_2 as follower")
    if (
        len(owners) != len(controls.controllers)
        or {k: c.model for k, c in owners.items()} != expected_owners
    ):
        raise ValueError(
            "Routing owns pumps; configure declared collectors and boiler"
        )
    if any(
        c.maximum_temperature_k != controls.routing.maximum_temperature_k
        for n, c in owners.items()
        if n != "boiler"
    ):
        raise ValueError("Collector and routing temperature limits must agree")
    for field, limits in controls.routing.field_flows.items():
        if combined and field != "new":
            raise ValueError("Combined field uses only the new flow setting")
        pump = "existing_pump" if field == "existing" else "solar_pump"
        nominal = role_component(plant, pump).parameters["mass_flow_kg_per_s"]
        if limits.maximum_mass_flow_kg_per_s > nominal:
            raise ValueError("Solar maximum flow exceeds plant pump capacity")


def field_operating_point(
    parameters, poa, ambient, inlet, required, maximum, cp, limits
):
    """Highest feasible flow, using the same thermal solve as heat transfer."""

    def evaluate(flow):
        outlet, _ = collector_outlet(parameters, poa, inlet, ambient, flow, cp)
        outlet = min(maximum, outlet)
        return flow, outlet, max(0.0, flow * cp * (outlet - inlet))

    upper = limits.maximum_mass_flow_kg_per_s
    lower = limits.minimum_mass_flow_kg_per_s
    point = evaluate(upper)
    if required > maximum or point[2] <= 0:
        return 0.0, inlet, 0.0
    if point[1] >= required:
        return point
    if evaluate(lower)[1] < required:
        return 0.0, inlet, 0.0
    # For the inlet-based linear collector, useful power is independent of
    # flow. Its exact enthalpy relation replaces the search entirely.
    if "eta_0" not in parameters:
        _, power = collector_outlet(parameters, poa, inlet, ambient, lower, cp)
        from math import nextafter

        mass = min(upper, power / (cp * (required - inlet)))
        candidate = evaluate(mass)
        if candidate[1] < required:
            candidate = evaluate(nextafter(mass, lower))
        if candidate[1] >= required:
            return candidate
    feasible = evaluate(lower)
    for _ in range(40):
        middle = (lower + upper) / 2
        candidate = evaluate(middle)
        if candidate[1] >= required:
            lower, feasible = middle, candidate
        else:
            upper = middle
        if (upper - lower) * cp * abs(feasible[1] - inlet) <= 1e-5 and abs(
            feasible[1] - required
        ) <= 1e-8:
            break
    return feasible


def route_combined_field(
    plant,
    control,
    temperatures,
    ambient,
    poa,
    demand,
    supply,
    returned,
    cp,
    running,
    buffer_charge_limit,
    ptes_charge_enabled=True,
):
    """One collector/pipe operating point with parallel storage exchangers.

    Branch design flows set the storage-flow split. Their returns mix before
    the common return pipe. Bypass an unavailable buffer rather than blocking
    PTES charging. Legacy energy names identify receivers, not extra fields.
    """
    bottom, _, top, buffer, *buffer_ports = temperatures
    buffer_cold, buffer_receiving = buffer_ports or (buffer, buffer)
    nominal = plant.components["solar_pump"].parameters["mass_flow_kg_per_s"]
    buffer_flow = role_component(plant, "existing_pump").parameters[
        "mass_flow_kg_per_s"
    ]
    fraction = min(1.0, buffer_flow / nominal)
    if (
        buffer_receiving >= control.maximum_temperature_k
        or buffer_charge_limit <= 0
    ):
        fraction = 0.0
    if not ptes_charge_enabled:
        # The common field has no independently controlled buffer-only
        # operating point. Close its shared storage branch for this trial.
        fraction = 0.0

    def evaluate(share):
        receiver = share * buffer_cold + (1 - share) * bottom
        receiving = max(top, buffer_receiving) if share else top
        rates = route_piped_field(
            plant,
            control,
            poa,
            ambient,
            returned,
            receiver,
            receiving,
            supply,
            demand,
            cp,
            running,
            charge_enabled=ptes_charge_enabled,
        )
        mass = rates["new_charge_mass_flow_kg_per_s"]
        outlet = rates["new_charge_outlet_temperature_k"]
        buffer_power = (
            share * mass * cp * (outlet - buffer_cold) if mass else 0.0
        )
        return rates, mass, buffer_power

    rates, mass, buffer_power = evaluate(fraction)
    # The interval cap belongs to the transactional mixed-tank model. Keep a
    # fixed active set for this trial, with a conservative buffer bypass if
    # its common-outlet allocation would exceed the available inventory.
    if fraction and (
        not rates["new_charge"] or buffer_power > buffer_charge_limit
    ):
        fraction = 0.0
        rates, mass, buffer_power = evaluate(fraction)
    rates["new_charge"] -= buffer_power
    rates["new_charge_mass_flow_kg_per_s"] = (1 - fraction) * mass
    rates.update(
        existing_direct=0.0,
        existing_charge=buffer_power,
        existing_curtailed=0.0,
        existing_mass_flow_kg_per_s=fraction * mass,
        existing_direct_mass_flow_kg_per_s=0.0,
        existing_charge_mass_flow_kg_per_s=fraction * mass,
        existing_direct_outlet_temperature_k=buffer,
        existing_charge_outlet_temperature_k=(
            rates["new_charge_outlet_temperature_k"] if mass else buffer
        ),
        existing_outlet_temperature_k=(
            rates["new_charge_outlet_temperature_k"] if mass else buffer
        ),
    )
    return rates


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
    ptes_discharge_limit=float("inf"),
    running=None,
    ptes_charge_enabled=True,
    network_capacity_rate_w_per_k=None,
):
    """Return W and PTES inlet streams from SI observations.

    Direct and charge modes share field area/flow fractions that sum to one.
    Each mode uses its own return temperature; a hot store cannot block direct
    operation. Fractions represent an ideal parallel field/exchanger split.
    Storage heat may preheat network return below its supply setpoint; pellet
    supplies the remaining network power downstream of both storage branches.
    """
    cp = next(iter(plant.media.values())).specific_heat_j_per_kg_k
    bottom, hot, top, buffer, *buffer_ports = temperatures
    buffer_cold, buffer_receiving = buffer_ports or (buffer, buffer)
    left = demand
    rates = {}
    running = running or {}
    combined = "collectors" in plant.components
    if combined:
        rates = route_combined_field(
            plant,
            control,
            temperatures,
            ambient,
            poa,
            demand,
            supply,
            returned,
            cp,
            running,
            buffer_charge_limit,
            ptes_charge_enabled,
        )
        left -= rates["new_direct"]
    for field, pump, receiver, receiving, ceiling in (
        (
            "existing",
            "existing_pump",
            buffer_cold,
            buffer_receiving,
            buffer_charge_limit,
        ),
        ("new", "solar_pump", bottom, top, float("inf")),
    ):
        if combined:
            break
        if field == "new" and PIPE_NAMES[0] in plant.components:
            field_rates = route_piped_field(
                plant,
                control,
                poa,
                ambient,
                returned,
                receiver,
                receiving,
                supply,
                left,
                cp,
                running,
                charge_enabled=ptes_charge_enabled,
            )
            rates.update(field_rates)
            left -= field_rates["new_direct"]
            continue
        p = plant.components[f"{field}_collectors"].parameters
        flow = role_component(plant, pump).parameters["mass_flow_kg_per_s"]
        direct_outlet, direct_potential = collector_outlet(
            p, poa, returned, ambient, flow, cp
        )
        direct_outlet = min(control.maximum_temperature_k, direct_outlet)
        direct_available = max(0.0, flow * cp * (direct_outlet - returned))
        limits = control.field_flows.get(field)
        direct_flow = flow
        if limits:
            required = supply + control.direct_margin_k
            if not running.get(f"{field}_direct", False):
                required += control.startup_difference_k
            direct_flow, direct_outlet, direct_available = (
                field_operating_point(
                    p,
                    poa,
                    ambient,
                    returned,
                    required,
                    control.maximum_temperature_k,
                    cp,
                    limits,
                )
            )
        direct = (
            min(left, direct_available)
            if (direct_outlet >= supply + control.direct_margin_k)
            else 0.0
        )
        left -= direct
        fraction = direct / direct_available if direct_available else 0.0
        # Only the unallocated field fraction can operate at storage return.
        charge_outlet, charge_potential = collector_outlet(
            p, poa, receiver, ambient, flow, cp
        )
        charge_outlet = min(control.maximum_temperature_k, charge_outlet)
        charge_available = max(0.0, flow * cp * (charge_outlet - receiver))
        charge_flow = flow
        if limits:
            required = control.charge_target(
                receiving, running.get(f"{field}_charge", False)
            )
            charge_flow, charge_outlet, charge_available = (
                field_operating_point(
                    p,
                    poa,
                    ambient,
                    receiver,
                    required,
                    control.maximum_temperature_k,
                    cp,
                    limits,
                )
            )
            if direct:
                # One pump per field: direct priority fixes its operating flow.
                # The remaining area may charge only at that same flow/area.
                charge_flow = direct_flow
                charge_outlet, _ = collector_outlet(
                    p, poa, receiver, ambient, charge_flow, cp
                )
                charge_outlet = min(
                    control.maximum_temperature_k, charge_outlet
                )
                charge_available = (
                    charge_flow * cp * (charge_outlet - receiver)
                    if charge_outlet >= required
                    else 0.0
                )
        charge = (
            min((1 - fraction) * charge_available, ceiling)
            if (
                charge_outlet >= control.charge_target(receiving, True)
                and receiving < control.maximum_temperature_k
                and (field != "new" or ptes_charge_enabled)
            )
            else 0.0
        )
        rates[f"{field}_direct"] = direct
        rates[f"{field}_charge"] = charge
        rates[f"{field}_mass_flow_kg_per_s"] = (
            direct_flow if direct else charge_flow if charge else 0.0
        )
        rates[f"{field}_direct_mass_flow_kg_per_s"] = (
            direct_flow if direct else 0.0
        )
        rates[f"{field}_charge_mass_flow_kg_per_s"] = (
            charge_flow if charge else 0.0
        )
        rates[f"{field}_direct_outlet_temperature_k"] = direct_outlet
        rates[f"{field}_charge_outlet_temperature_k"] = charge_outlet
        _, direct_potential = collector_outlet(
            p, poa, returned, ambient, direct_flow or flow, cp
        )
        _, charge_potential = collector_outlet(
            p, poa, receiver, ambient, charge_flow or flow, cp
        )
        potential = (
            fraction * direct_potential + (1 - fraction) * charge_potential
        )
        rates[f"{field}_curtailed"] = max(
            0.0,
            potential - direct - charge,
        )
        rates[f"{field}_outlet_temperature_k"] = (
            direct_outlet if direct else charge_outlet
        )
    # Remaining network flow is heated in series by buffer, PTES and pellet.
    # Limit each exchanger by this flow's available temperature lift. Merely
    # capping heat by demand could otherwise serve 60 C load from 50 C water.
    network_conductance = (
        left / (supply - returned)
        if network_capacity_rate_w_per_k is None
        else network_capacity_rate_w_per_k * left / demand
        if demand
        else 0.0
    )
    buffer_power = min(
        left,
        network_conductance * max(0, buffer - returned),
        buffer_discharge_limit,
        role_component(plant, "buffer_load_pump").parameters[
            "mass_flow_kg_per_s"
        ]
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
        ptes_discharge_limit,
        network_conductance * max(0, hot - ptes_return),
        role_component(plant, "load_pump").parameters["mass_flow_kg_per_s"]
        * cp
        * max(0, hot - ptes_return),
    )
    if hot < ptes_return + control.discharge_margin_k:
        ptes_power = 0.0
    left -= ptes_power
    rates.update(
        buffer_discharge=buffer_power,
        ptes_discharge=ptes_power,
        demand=demand,
        buffer_return_temperature_k=returned,
    )
    charge = rates["new_charge"]
    # Ideal exchangers conserve power; no cold-water upper injection.
    nominal = plant.components["solar_pump"].parameters["mass_flow_kg_per_s"]
    if "new" in control.field_flows and charge:
        nominal = rates["new_charge_mass_flow_kg_per_s"]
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


def route_substation_network(
    plant,
    controls,
    temperatures,
    ambient,
    poa,
    demand,
    supply,
    *,
    buffer_capacity_per_second,
    pellet_supply=None,
    return_reference_temperature_k=None,
    buffer_discharge_limit=float("inf"),
    ptes_discharge_limit=float("inf"),
    **options,
):
    """Close station enthalpy and the reduced supply network algebraically.

    The load pump selects bounded primary circulation at the supply setpoint.
    Stores and direct solar precede the temperature/rating-limited boiler.
    A scalar return-temperature solve couples finite exchanger duty to actual
    available heat. This is a stationary balance, not a time integrator.
    """
    from enersyslab.substation import circulation_command, substation

    numerics = getattr(plant, "numerics", None)
    tolerance = numerics.network_power_tolerance_w if numerics else 1e-6
    work = getattr(plant, "numerical_work", {})
    work["network_calls"] = work.get("network_calls", 0) + 1
    station = substation(plant.components["consumers"])
    cp = next(iter(plant.media.values())).specific_heat_j_per_kg_k
    flow = (
        role_component(plant, "load_pump").parameters["mass_flow_kg_per_s"]
        if demand > 0
        else 0.0
    )
    pump = role_component(plant, "load_pump").parameters
    command = None
    parameters = plant.components["consumers"].parameters
    empirical = (
        parameters.get("flow_strategy", "minimum_flow") != "minimum_flow"
    )
    if not empirical and return_reference_temperature_k is not None:
        raise ValueError(
            "Minimum-flow strategy does not consume return signal"
        )
    if pump.get("minimum_mass_flow_kg_per_s") is not None:
        if empirical:
            command = circulation_command(
                parameters,
                supply,
                cp,
                demand,
                pump["minimum_mass_flow_kg_per_s"],
                pump["maximum_mass_flow_kg_per_s"],
                outdoor=ambient,
                return_reference=return_reference_temperature_k,
            )
            flow = command.mass_flow_kg_per_s
        else:
            flow = station.operating_flow(
                supply,
                cp,
                demand,
                pump["minimum_mass_flow_kg_per_s"],
                pump["maximum_mass_flow_kg_per_s"],
            )
    elif empirical:
        raise ValueError(
            "Return strategy requires bounded variable circulation"
        )
    primary = flow * cp
    secondary = station.secondary_return_temperature_k
    target_return, target, _, _ = station.evaluate(supply, flow, cp, demand)
    owner = next(
        c for c in controls.controllers.values() if c.actuator == "boiler"
    )
    request = None
    available_pellet = None

    def evaluate(returned, valve_limit=float("inf")):
        nonlocal request, available_pellet
        work["network_evaluations"] = work.get("network_evaluations", 0) + 1
        rates, streams, left = route_heat(
            plant,
            controls.routing,
            temperatures,
            ambient,
            poa,
            target,
            max(supply, returned + 1e-9),
            returned,
            network_capacity_rate_w_per_k=primary,
            ptes_discharge_limit=min(ptes_discharge_limit, valve_limit),
            buffer_discharge_limit=min(
                buffer_discharge_limit,
                buffer_capacity_per_second
                * max(
                    0.0,
                    temperatures[3]
                    - returned
                    - controls.routing.discharge_margin_k,
                ),
            ),
            **options,
        )
        upstream = target - left
        if request is None:
            # First evaluation is the station operating point at setpoint.
            # Hold its request through the actual-power return solve, so a
            # cold boiler's lower supply cannot cancel its own startup.
            request = max(
                0.0,
                primary * (min(supply, owner.maximum_temperature_k) - returned)
                - upstream,
            )
            if pellet_supply is not None:
                available_pellet = pellet_supply(request)
            elif owner.enabled:
                available_pellet = min(
                    request,
                    plant.components["boiler"].parameters[
                        "nominal_heat_power_w"
                    ],
                )
            else:
                available_pellet = 0.0
        pellet = available_pellet
        delivered = upstream + pellet
        actual = returned + delivered / primary if primary else supply
        result = station.evaluate(actual, flow, cp, demand)
        rates.update(
            pellet=pellet,
            demand=demand,
            delivered=delivered,
            unmet=max(0.0, demand - delivered),
            network_supply_temperature_k=actual,
            network_return_temperature_k=returned,
            network_mass_flow_kg_per_s=flow,
            network_delivered_power_w=delivered,
            network_demand_power_w=demand,
            network_unmet_power_w=max(0.0, demand - delivered),
            network_capacity_power_w=result[3],
            network_supply_setpoint_temperature_k=supply,
            network_boiler_request_power_w=request,
            network_boiler_heat_power_w=pellet,
            network_supply_deficit_temperature_k=(
                max(0.0, supply - actual) if flow else 0.0
            ),
        )
        if (
            command is not None
            and parameters.get("flow_strategy", "minimum_flow")
            != "minimum_flow"
        ):
            rates.update(
                network_return_reference_temperature_k=command.return_reference_temperature_k,
                network_requested_mass_flow_kg_per_s=command.requested_mass_flow_kg_per_s,
                network_pump_limited=float(command.pump_limited),
                network_invalid_temperature_lift=float(
                    command.invalid_temperature_lift
                ),
            )
        return result[1] - delivered, rates, streams

    def finish(residual, rates, streams):
        work["network_max_residual_w"] = max(
            work.get("network_max_residual_w", 0), abs(residual)
        )
        return rates, streams

    if target == 0:
        _, rates, streams = evaluate(supply)
        return rates, streams
    low, high = secondary, target_return
    residual, rates, streams = evaluate(high)
    if abs(residual) <= tolerance:
        return finish(residual, rates, streams)
    if residual < 0:
        raise ValueError("Invalid upper substation return bracket")
    residual, rates, streams = evaluate(low)
    if abs(residual) <= tolerance:
        return finish(residual, rates, streams)
    if residual > 0:
        raise ValueError("Invalid lower substation return bracket")
    for _ in range(70):
        work["network_iterations"] = work.get("network_iterations", 0) + 1
        returned = (low + high) / 2
        if returned in (low, high):
            break
        residual, rates, streams = evaluate(returned)
        if abs(residual) <= tolerance:
            return finish(residual, rates, streams)
        if residual > 0:
            high = returned
        else:
            low = returned
    low_residual, low_rates, low_streams = evaluate(low)
    high_residual, high_rates, _ = evaluate(high)
    if (
        low_rates["ptes_discharge"] > 0
        and high_rates["ptes_discharge"] == 0
        and abs(
            temperatures[1]
            - low_streams[1][1]
            - controls.routing.discharge_margin_k
        )
        <= 1e-8
    ):
        # At the minimum temperature lift, full flow and bypass can straddle
        # the balance without a temperature root. Throttle the PTES valve at
        # that lift instead, recomputing every source and its inlet stream.
        lower_power, upper_power = 0.0, low_rates["ptes_discharge"]
        residual, _, _ = evaluate(low, lower_power)
        if residual >= 0:
            for _ in range(70):
                work["network_iterations"] = (
                    work.get("network_iterations", 0) + 1
                )
                power = (lower_power + upper_power) / 2
                residual, rates, streams = evaluate(low, power)
                if abs(residual) <= tolerance:
                    return finish(residual, rates, streams)
                if residual > 0:
                    lower_power = power
                else:
                    upper_power = power
    raise ValueError(
        "Substation/network return balance did not converge "
        f"(return bracket_k=[{low:.12g}, {high:.12g}], "
        f"residual bracket_w=[{low_residual:.6g}, {high_residual:.6g}])"
    )
