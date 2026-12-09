"""Pure local control transitions, reusable without a simulation engine."""


def solar_pump_command(available_power_w, was_on, on_power_w, off_power_w):
    """Hysteresis transition; caller owns state and sampling in SI units.

    Equality switches on at the upper and off at the lower threshold.
    Available power includes the independent collector temperature taper.
    """
    if was_on:
        return available_power_w > off_power_w
    return available_power_w >= on_power_w


def solar_temperature_command(outlet_k, receiving_k, was_on, on_k, off_k):
    """Differential-temperature hysteresis with inputs in kelvin."""
    difference = outlet_k - receiving_k
    return difference > off_k if was_on else difference >= on_k


def solar_command(temperature_k, maximum_temperature_k, proportional_band_k):
    """Fraction of available yield admitted; linear upper-temperature taper."""
    return max(
        0.0,
        min(
            1.0, (maximum_temperature_k - temperature_k) / proportional_band_k
        ),
    )


def boiler_command(
    inlet_k, required_k, maximum_k, flow_kg_per_s, cp, *, enabled=True
):
    """Requested thermal W from supply setpoint, inlet and measured flow.

    Enable belongs to the supervisor; the physical heater applies its rating.
    This memoryless controller is independent of the house pump/mixing control.
    """
    if not enabled or flow_kg_per_s <= 0:
        return 0.0
    return max(
        0.0, (min(required_k, maximum_k) - inlet_k) * flow_kg_per_s * cp
    )


def house_supply_command(
    demand_w, required_k, return_k, storage_k, cp, minimum_flow, maximum_flow
):
    """Memoryless pump and ideal mixing-valve commands in SI units.

    Return is observed, or uses the design reference for pump sizing.
    The valve admits storage water only when it can heat the return.
    """
    flow = (
        min(
            maximum_flow,
            max(minimum_flow, demand_w / (cp * (required_k - return_k))),
        )
        if demand_w > 0 and required_k > return_k
        else 0.0
    )
    fraction = (
        min(1.0, max(0.0, (required_k - return_k) / (storage_k - return_k)))
        if storage_k > return_k and flow
        else 0.0
    )
    return flow, fraction


def pellet_cascade_command(parameters, states, demand_w, control):
    """Lead/follower thermal commands with minimum-load and staging hysteresis.

    No surplus heat is forced into network or stores. Below stable load the
    running unit stops; a higher configurable threshold permits restart.
    """
    lead, follower = parameters
    first, second = states
    minimum = lead["minimum_heat_power_w"]
    threshold = minimum + (
        control.restart_hysteresis_w if first.mode == 0 else 0
    )
    if demand_w < threshold or not control.enabled:
        return (0.0, 0.0)
    nominal = lead["nominal_heat_power_w"]
    staged = (
        demand_w > nominal - control.stage_off_hysteresis_w
        if second.mode
        else demand_w >= nominal + control.stage_on_hysteresis_w
    )
    if not staged or demand_w < minimum + follower["minimum_heat_power_w"]:
        return (min(demand_w, nominal), 0.0)
    following = min(
        follower["nominal_heat_power_w"],
        max(follower["minimum_heat_power_w"], demand_w - nominal),
    )
    return (min(nominal, demand_w - following), following)
