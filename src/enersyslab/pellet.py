"""Pure pellet boiler candidates; caller commits accepted steps only."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class BoilerState:
    mode: int = 0  # 0: off, 1: starting, 2: running
    start_remaining_s: float = 0.0
    starts: int = 0
    running_time_s: float = 0.0
    useful_energy_j: float = 0.0
    fuel_energy_j: float = 0.0
    start_loss_energy_j: float = 0.0
    combustion_loss_energy_j: float = 0.0


def boiler_interval(parameters, state, command_w, dt):
    """Integrate held command exactly, splitting startup completion internally.

    Startup fuel is consumed uniformly, including aborted starts.
    No water-side heat is released then. Running efficiency interpolates
    linearly between minimum and nominal load. No hidden thermal inventory.
    """
    if command_w <= 0:
        return replace(state, mode=0, start_remaining_s=0.0), 0.0
    p = parameters
    if state.mode == 0:
        state = replace(
            state,
            mode=1,
            start_remaining_s=p["start_duration_s"],
            starts=state.starts + 1,
        )
    starting = min(dt, state.start_remaining_s)
    running = dt - starting
    power = min(
        p["nominal_heat_power_w"], max(p["minimum_heat_power_w"], command_w)
    )
    fraction = (power - p["minimum_heat_power_w"]) / (
        p["nominal_heat_power_w"] - p["minimum_heat_power_w"]
    )
    efficiency = p["minimum_load_efficiency"] + fraction * (
        p["nominal_efficiency"] - p["minimum_load_efficiency"]
    )
    useful = power * running
    fuel = useful / efficiency
    startup = p["start_energy_j"] * starting / p["start_duration_s"]
    remaining = max(0.0, state.start_remaining_s - starting)
    return replace(
        state,
        mode=1 if remaining else 2,
        start_remaining_s=remaining,
        running_time_s=state.running_time_s + running,
        useful_energy_j=state.useful_energy_j + useful,
        fuel_energy_j=state.fuel_energy_j + fuel + startup,
        start_loss_energy_j=state.start_loss_energy_j + startup,
        combustion_loss_energy_j=state.combustion_loss_energy_j
        + fuel
        - useful,
    ), useful / dt
