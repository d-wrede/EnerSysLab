"""Pure buffered cascade candidates; SI inputs, caller-owned acceptance."""

from dataclasses import dataclass
from math import exp, isfinite
from typing import Literal

from pydantic import model_validator

from enersyslab.config import (
    Contract,
    DynamicBoilerParameters,
    NonNegative,
    Positive,
)
from enersyslab.pellet import BoilerState, boiler_interval


class BufferCascadeControl(Contract):
    """Standalone YAML-selectable strategy; plant binding belongs to C4f."""

    model: Literal["buffer_cascade"] = "buffer_cascade"
    enabled: bool = True
    active_buffer_charging: bool = False
    load_dependent_dispatch: bool = False
    low_load_threshold_w: NonNegative = 60000.0
    modulating_threshold_w: Positive = 85000.0
    residual_smoothing_s: Positive = 1800.0
    mode_debounce_s: NonNegative = 600.0
    buffer_target_temperature_k: Positive = 343.15
    buffer_kp_w_per_k: NonNegative = 15000.0
    buffer_on_delta_k: NonNegative = 3.0
    buffer_off_delta_k: Positive = 10.0
    charge_temperature_k: Positive = 348.15
    maximum_buffer_temperature_k: Positive = 353.15
    minimum_run_s: NonNegative = 1200.0
    minimum_off_s: NonNegative = 600.0
    stage_on_hysteresis_w: NonNegative = 0.0
    stage_off_hysteresis_w: NonNegative = 20000.0

    @model_validator(mode="after")
    def limits(self):
        if self.low_load_threshold_w >= self.modulating_threshold_w:
            raise ValueError("Load mode thresholds must be ordered")
        if self.buffer_on_delta_k >= self.buffer_off_delta_k:
            raise ValueError("Buffer hysteresis thresholds must be ordered")
        return self


@dataclass(frozen=True)
class BufferObservation:
    """Conservative interval capabilities supplied by the physical adapter.

    Charge/discharge limits include inventory, losses, flow and temperature
    constraints for the whole attempted interval. Reserve is usable heat above
    network setpoint, not total inventory. No simultaneous charge/discharge.
    """

    supply_setpoint_k: float
    temperature_k: float
    charge_limit_w: float
    discharge_limit_w: float
    usable_reserve_j: float
    charge_progress_temperature_k: float | None = None


@dataclass(frozen=True)
class BufferCascadeState:
    """Persist together with boiler states, in identical configured order.

    Initial zero off-age deliberately enforces the restart lockout. A known
    long-off installation may explicitly initialize larger off ages.
    """

    charging: bool
    on_age_s: tuple[float, ...]
    off_age_s: tuple[float, ...]

    operating_mode: int = 0  # 0: low load, 1: continuous modulation
    smoothed_residual_w: float | None = None
    mode_pending_s: float = 0.0

    @classmethod
    def initial(cls, count):
        return cls(False, (0.0,) * count, (0.0,) * count)


@dataclass(frozen=True)
class BufferCascadeCandidate:
    state: BufferCascadeState
    boiler_states: tuple[BoilerState, ...]
    commands_w: tuple[float, ...]
    boiler_power_w: float
    boiler_to_network_w: float
    boiler_to_buffer_w: float
    buffer_to_network_w: float
    unmet_w: float
    unabsorbed_w: float
    safety_stopped: tuple[int, ...]
    residual_w: float
    temperature_error_k: float
    correction_w: float
    requested_power_w: float
    boiler_reasons: tuple[str, ...]
    mode_reason: str


def buffer_cascade_interval(
    parameters,
    boiler_states,
    state,
    demand_w,
    buffer,
    available,
    control,
    dt_s,
):
    """Evaluate once per candidate without mutating any committed object.

    One analytical boiler advance per unit. Safety overrides minimum run time
    if stable output cannot be absorbed. Starting units retain permission until
    charging is satisfied, unless safety, availability or enable removes it.
    """
    count = len(parameters)
    if not count or any(
        len(values) != count
        for values in (
            boiler_states,
            state.on_age_s,
            state.off_age_s,
            available,
        )
    ):
        raise ValueError("Cascade vectors must have equal nonzero lengths")
    progress = (
        buffer.temperature_k
        if buffer.charge_progress_temperature_k is None
        else buffer.charge_progress_temperature_k
    )
    positive = (dt_s, buffer.supply_setpoint_k, buffer.temperature_k, progress)
    nonnegative = (
        demand_w,
        buffer.charge_limit_w,
        buffer.discharge_limit_w,
        buffer.usable_reserve_j,
        *state.on_age_s,
        *state.off_age_s,
    )
    if any(not isfinite(x) or x <= 0 for x in positive) or any(
        not isfinite(x) or x < 0 for x in nonnegative
    ):
        raise ValueError("Invalid cascade observation or duration")
    # Validate physical design at this standalone boundary; reuse its contract.
    designs = [DynamicBoilerParameters.model_validate(p) for p in parameters]
    charge_limit = buffer.charge_limit_w
    if buffer.temperature_k >= min(
        control.maximum_buffer_temperature_k, control.charge_temperature_k
    ):
        charge_limit = 0.0
    discharge_limit = (
        min(buffer.discharge_limit_w, buffer.usable_reserve_j / dt_s)
        if buffer.temperature_k > buffer.supply_setpoint_k
        else 0.0
    )
    charging = state.charging
    if progress <= (buffer.supply_setpoint_k + control.buffer_on_delta_k):
        charging = True
    if progress >= (buffer.supply_setpoint_k + control.buffer_off_delta_k):
        charging = False
    mode = state.operating_mode
    smoothed = (
        demand_w
        if state.smoothed_residual_w is None
        else (
            demand_w
            + (state.smoothed_residual_w - demand_w)
            * exp(-dt_s / control.residual_smoothing_s)
        )
    )
    pending = 0.0
    mode_reason = "held"
    if control.load_dependent_dispatch:
        switch = (mode == 0 and smoothed > control.modulating_threshold_w) or (
            mode == 1 and smoothed < control.low_load_threshold_w
        )
        pending = state.mode_pending_s + dt_s if switch else 0.0
        if switch and pending >= control.mode_debounce_s:
            mode = 1 - mode
            pending = 0.0
            mode_reason = (
                "sustained_high_load" if mode else "sustained_low_load"
            )
    startup_horizon = max(p.start_duration_s for p in designs) + dt_s
    reserve_low = buffer.usable_reserve_j < demand_w * startup_horizon
    request = (
        demand_w
        if charging or reserve_low
        else max(0.0, demand_w - discharge_limit)
    )
    if control.load_dependent_dispatch:
        running = any(old.mode for old in boiler_states)
        reserve_sufficient = (
            discharge_limit >= demand_w
            and buffer.usable_reserve_j >= demand_w * startup_horizon
        )
        if running:
            request = (
                demand_w
                if mode or charging
                else max(0.0, demand_w - discharge_limit)
            )
        else:
            request = 0.0 if reserve_sufficient and not charging else demand_w
    # Never initiate a charge cycle solely because there is no residual load.
    if demand_w == 0:
        request = 0.0
    network_sink = (
        demand_w
        if control.charge_temperature_k >= buffer.supply_setpoint_k
        else 0.0
    )
    capacity = network_sink + charge_limit
    selected = []
    nominal_sum = 0.0
    for i, (p, old) in enumerate(zip(designs, boiler_states, strict=True)):
        locked = old.mode != 0 and state.on_age_s[i] < control.minimum_run_s
        retained_start = old.mode == 1 and (charging or demand_w > 0)
        threshold = (
            (
                -control.stage_off_hysteresis_w
                if old.mode
                else control.stage_on_hysteresis_w
            )
            if nominal_sum
            else 0.0
        )
        retain_charge = (
            control.active_buffer_charging
            and not control.load_dependent_dispatch
            and charging
            and old.mode != 0
        )
        stage_request = request
        if control.load_dependent_dispatch and nominal_sum and not old.mode:
            deficit = max(0.0, demand_w - nominal_sum)
            if (
                discharge_limit >= deficit
                and buffer.usable_reserve_j >= deficit * startup_horizon
            ):
                stage_request = min(request, nominal_sum + threshold)
        wanted = (
            stage_request > nominal_sum + threshold
            or locked
            or retained_start
            or retain_charge
        )
        allowed = old.mode != 0 or state.off_age_s[i] >= control.minimum_off_s
        if wanted and allowed and available[i] and control.enabled:
            selected.append(i)
            nominal_sum += p.nominal_heat_power_w
    # Allocate from minima, allowing 255 kW to split 180/75 rather than
    # suppressing the follower for a deficit below its stable minimum.
    minima = sum(designs[i].minimum_heat_power_w for i in selected)
    stopped = []
    while selected and minima > capacity:
        i = selected.pop()
        minima -= designs[i].minimum_heat_power_w
        stopped.append(i)
    # Complete a charging cycle when stable output no longer fits. Without
    # this transition an unreachable exact upper threshold would keep the
    # charging latch set and restart the boiler after every off timer.
    if stopped and not selected:
        charging = False
    target_request = request
    if (
        control.active_buffer_charging
        and not control.load_dependent_dispatch
        and charging
        and selected
    ):
        target_request = demand_w + charge_limit
    error = control.buffer_target_temperature_k - progress
    correction = 0.0
    if control.load_dependent_dispatch:
        if mode:
            correction = control.buffer_kp_w_per_k * error
            target_request = demand_w + correction
        else:
            target_request = (
                max(minima, demand_w)
                if demand_w >= min(p.minimum_heat_power_w for p in designs)
                else minima
            )
    target = min(capacity, max(target_request, minima))
    commands = [0.0] * count
    fractions = {
        i: max(
            0.0,
            1.0
            - (
                boiler_states[i].start_remaining_s
                if boiler_states[i].mode
                else designs[i].start_duration_s
            )
            / dt_s,
        )
        for i in selected
    }
    remaining = max(
        0.0,
        target
        - sum(
            designs[i].minimum_heat_power_w * fractions[i] for i in selected
        ),
    )
    instantaneous_spare = capacity - minima
    for i in selected:
        p = designs[i]
        extra = min(
            remaining / fractions[i] if fractions[i] else 0.0,
            p.nominal_heat_power_w - p.minimum_heat_power_w,
            instantaneous_spare,
        )
        commands[i] = p.minimum_heat_power_w + extra
        remaining -= extra * fractions[i]
        instantaneous_spare -= extra
    states, powers = [], []
    on_age, off_age = [], []
    for i, (p, old) in enumerate(zip(parameters, boiler_states, strict=True)):
        new, power = boiler_interval(p, old, commands[i], dt_s)
        states.append(new)
        powers.append(power)
        on_age.append(
            (state.on_age_s[i] if old.mode else 0.0)
            + max(
                0.0,
                dt_s
                - (
                    old.start_remaining_s
                    if old.mode
                    else p["start_duration_s"]
                ),
            )
            if new.mode
            else 0.0
        )
        off_age.append(
            (state.off_age_s[i] if not old.mode else 0.0) + dt_s
            if not new.mode
            else 0.0
        )
    total = sum(powers)
    direct = min(network_sink, total)
    discharge = min(demand_w - direct, discharge_limit)
    charge = min(max(0.0, total - direct), charge_limit)
    return BufferCascadeCandidate(
        BufferCascadeState(
            charging, tuple(on_age), tuple(off_age), mode, smoothed, pending
        ),
        tuple(states),
        tuple(commands),
        total,
        direct,
        charge,
        discharge,
        demand_w - direct - discharge,
        total - direct - charge,
        tuple(stopped),
        demand_w,
        error,
        correction,
        target_request,
        tuple(
            "absorption_limit"
            if i in stopped
            else "disabled_or_unavailable"
            if not control.enabled or not available[i]
            else "low_buffer_start"
            if states[i].mode and not boiler_states[i].mode and charging
            else "residual_or_reserve_start"
            if states[i].mode and not boiler_states[i].mode
            else "no_residual_stop"
            if not states[i].mode and boiler_states[i].mode and demand_w == 0
            else "charge_complete_stop"
            if not states[i].mode
            and boiler_states[i].mode
            and not mode
            and not charging
            else "stage_reduction_stop"
            if not states[i].mode and boiler_states[i].mode
            else "startup"
            if states[i].mode == 1
            else "running"
            if states[i].mode
            else "minimum_off"
            if state.off_age_s[i] < control.minimum_off_s
            and not boiler_states[i].mode
            else "reserve_or_low_load_stop"
            for i in range(count)
        ),
        mode_reason,
    )
