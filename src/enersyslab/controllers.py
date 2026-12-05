"""Memoryless local controllers, reusable without a simulation engine.

Commands are continuously evaluated from instantaneous SI observations.
No hysteresis, timers, minimum firing rate or production safety is represented.
"""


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
