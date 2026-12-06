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


def boiler_command(inlet_k, required_k, maximum_k, flow_kg_per_s, cp):
    """Requested thermal W to reach the capped local supply setpoint."""
    return max(
        0.0, (min(required_k, maximum_k) - inlet_k) * flow_kg_per_s * cp
    )
