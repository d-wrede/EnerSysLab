"""Synthetic buffered dispatch and accepted-state conservation checks."""

import pytest
import yaml

from enersyslab.buffer_cascade import (
    BufferCascadeControl,
    BufferCascadeState,
    BufferObservation,
    buffer_cascade_interval,
)
from enersyslab.models import MixedWaterTank
from enersyslab.pellet import BoilerState

P = dict(
    nominal_heat_power_w=250000.0,
    minimum_heat_power_w=75000.0,
    start_duration_s=600.0,
    start_energy_j=18e6,
    minimum_load_efficiency=0.8,
    nominal_efficiency=0.9,
)


def run(
    demand=40000.0,
    temperature=335.15,
    reserve=0.0,
    modes=(2, 0),
    charge=100000.0,
    control=None,
    state=None,
    available=(True, True),
    dt=300.0,
):
    states = tuple(
        BoilerState(mode=m, start_remaining_s=600.0 if m == 1 else 0.0)
        for m in modes
    )
    state = state or BufferCascadeState(
        False, (1500.0, 1500.0), (600.0, 600.0)
    )
    return buffer_cascade_interval(
        (P, P),
        states,
        state,
        demand,
        BufferObservation(333.15, temperature, charge, 300000.0, reserve),
        available,
        control or BufferCascadeControl(),
        dt,
    )


def test_small_load_charges_surplus():
    c = run()
    assert (c.boiler_power_w, c.boiler_to_network_w, c.boiler_to_buffer_w) == (
        75000,
        40000,
        35000,
    )
    assert c.unabsorbed_w == c.unmet_w == 0


def test_reserve_avoids_start_and_cold_requests_start():
    c = run(temperature=345.15, reserve=100e6, modes=(0, 0))
    assert c.commands_w == (0, 0)
    assert c.buffer_to_network_w == 40000
    c = run(modes=(0, 0))
    assert c.commands_w[0] == 75000
    assert c.boiler_states[0].starts == 1
    assert c.unmet_w == 40000


@pytest.mark.parametrize(
    "demand, expected", [(100000, (100000, 0)), (255000, (180000, 75000))]
)
def test_modulation_and_load_sharing(demand, expected):
    c = run(demand=demand, modes=(2, 2))
    assert c.commands_w == expected
    assert c.unmet_w == 0


def test_follower_start_keeps_lead_at_nominal():
    c = run(demand=400000, modes=(2, 1))
    assert c.commands_w == (250000, 75000)
    assert c.boiler_power_w == 250000
    assert c.unmet_w == 150000
    assert c.boiler_states[1].mode == 1


@pytest.mark.parametrize(
    "temperature, charge", [(353.15, 100000), (335.15, 0)]
)
def test_safety_overrides_minimum_runtime(temperature, charge):
    state = BufferCascadeState(True, (300.0, 0.0), (0.0, 600.0))
    c = run(temperature=temperature, charge=charge, state=state)
    assert c.commands_w == (0, 0)
    assert c.safety_stopped == (0,)
    assert c.unabsorbed_w == 0


def test_load_drop_and_solar():
    state = BufferCascadeState(True, (300.0, 0.0), (0.0, 600.0))
    c = run(demand=0, state=state)
    assert c.boiler_to_buffer_w == 75000
    assert c.boiler_to_network_w == 0
    assert run(demand=0).commands_w == (0, 0)
    assert run(demand=0, modes=(0, 0)).boiler_states[0].starts == 0


def test_lockout_unavailability_and_disable():
    c = run(modes=(0, 0), state=BufferCascadeState.initial(2))
    assert c.commands_w == (0, 0)
    assert run(available=(False, False)).commands_w == (0, 0)
    assert run(control=BufferCascadeControl(enabled=False)).commands_w == (
        0,
        0,
    )


def test_rejected_candidates_and_restart():
    state = BufferCascadeState.initial(2)
    c = run(state=state, modes=(0, 0))
    assert c == run(state=state, modes=(0, 0))
    assert state.off_age_s == (0, 0)
    restored = BufferCascadeState(**vars(c.state))
    assert run(state=restored, modes=(0, 0)) == run(
        state=c.state, modes=(0, 0)
    )


def test_yaml_and_validation():
    c = BufferCascadeControl.model_validate(
        yaml.safe_load("model: buffer_cascade\nminimum_run_s: 1300.0\n")
    )
    assert c.minimum_run_s == 1300
    with pytest.raises(ValueError):
        BufferCascadeControl(buffer_off_delta_k=2)
    with pytest.raises(ValueError):
        run(dt=float("nan"))


def test_mixed_tank_multiple_cycles():
    tank = MixedWaterTank(5.0, 1000.0, 4180.0, 0.0)
    temperature = 335.15
    initial = temperature
    state = BufferCascadeState(False, (1500.0, 0.0), (0.0, 600.0))
    boilers = (BoilerState(mode=2), BoilerState())
    net_energy = 0.0
    for step in range(160):
        demand = 40000.0 if step % 40 < 30 else 0.0
        dt = 300.0
        b = BufferObservation(
            333.15,
            temperature,
            max(0.0, min(343.15, 348.15) - temperature)
            * tank.capacity_j_per_k
            / dt,
            100000.0,
            max(0.0, temperature - 333.15) * tank.capacity_j_per_k,
        )
        c = buffer_cascade_interval(
            (P, P),
            boilers,
            state,
            demand,
            b,
            (True, True),
            BufferCascadeControl(),
            dt,
        )
        net = c.boiler_to_buffer_w - c.buffer_to_network_w
        temperature = tank.constant_power_temperature(
            dt, temperature, net, 293.15
        )
        net_energy += net * dt
        assert c.boiler_power_w == pytest.approx(
            c.boiler_to_network_w + c.boiler_to_buffer_w + c.unabsorbed_w
        )
        assert demand == pytest.approx(
            c.boiler_to_network_w + c.buffer_to_network_w + c.unmet_w
        )
        assert temperature <= 343.15 + 1e-10
        state, boilers = c.state, c.boiler_states
    assert (temperature - initial) * tank.capacity_j_per_k == pytest.approx(
        net_energy
    )
    assert sum(b.starts for b in boilers) > 1


@pytest.mark.parametrize("dt", [75.0, 300.0])
def test_start_delay_survives_repeated_candidates(dt):
    boilers = (BoilerState(),)
    state = BufferCascadeState(False, (0.0,), (600.0,))
    control = BufferCascadeControl()
    for _ in range(int(600 / dt)):
        args = (
            (P,),
            boilers,
            state,
            40000.0,
            BufferObservation(333.15, 330.0, 100000.0, 0.0, 0.0),
            (True,),
            control,
            dt,
        )
        c = buffer_cascade_interval(*args)
        assert c == buffer_cascade_interval(*args)
        assert c.boiler_power_w == 0
        state, boilers = c.state, c.boiler_states
    assert boilers[0].starts == 1
    assert boilers[0].start_loss_energy_j == pytest.approx(18e6)
    assert state.on_age_s == (0.0,)
    c = buffer_cascade_interval(
        (P,),
        boilers,
        state,
        40000.0,
        BufferObservation(333.15, 330.0, 100000.0, 0.0, 0.0),
        (True,),
        control,
        dt,
    )
    assert c.boiler_power_w == 75000
    assert c.state.on_age_s == (dt,)


def test_partial_start_cannot_exceed_instantaneous_absorption():
    c = run(demand=255000.0, modes=(2, 1), charge=0.0, dt=900.0)
    assert sum(c.commands_w) <= 255000
    assert c.unabsorbed_w == 0


def test_arbitrary_boiler_count_and_per_unit_limits():
    parameters = tuple(
        dict(P, nominal_heat_power_w=150000.0) for _ in range(3)
    )
    c = buffer_cascade_interval(
        parameters,
        (BoilerState(mode=2),) * 3,
        BufferCascadeState(False, (1500.0,) * 3, (0.0,) * 3),
        400000.0,
        BufferObservation(333.15, 335.15, 100000.0, 0.0, 0.0),
        (True,) * 3,
        BufferCascadeControl(),
        300.0,
    )
    assert c.commands_w == (150000.0, 150000.0, 100000.0)
    assert c.unmet_w == 0


def test_insufficient_source_temperature_cannot_deliver_network_heat():
    c = run(control=BufferCascadeControl(charge_temperature_k=330.0))
    assert c.boiler_to_network_w == 0
    assert c.boiler_to_buffer_w == 0
    assert c.unmet_w == 40000


def test_complete_checkpoint_and_discarded_trial():
    import json
    from dataclasses import asdict

    parameters = (P,)
    boilers = (BoilerState(),)
    state = BufferCascadeState(False, (0.0,), (600.0,))
    observation = BufferObservation(333.15, 330.0, 100000.0, 0.0, 0.0)
    control = BufferCascadeControl()
    args = (parameters, boilers, state, 40000.0, observation, (True,), control)
    rejected = buffer_cascade_interval(*args, 300.0)
    accepted = buffer_cascade_interval(*args, 75.0)
    assert boilers[0].starts == 0
    assert rejected.boiler_states[0].start_remaining_s == 300.0
    assert accepted.boiler_states[0].start_remaining_s == 525.0
    payload = json.loads(
        json.dumps(
            {
                "controller": asdict(accepted.state),
                "boilers": [asdict(b) for b in accepted.boiler_states],
            }
        )
    )
    saved = payload["controller"]
    restored = BufferCascadeState(
        saved["charging"], tuple(saved["on_age_s"]), tuple(saved["off_age_s"])
    )
    restored_boilers = tuple(BoilerState(**b) for b in payload["boilers"])
    original = buffer_cascade_interval(
        parameters,
        accepted.boiler_states,
        accepted.state,
        40000.0,
        observation,
        (True,),
        control,
        300.0,
    )
    restarted = buffer_cascade_interval(
        parameters,
        restored_boilers,
        restored,
        40000.0,
        observation,
        (True,),
        control,
        300.0,
    )
    assert original == restarted


def active_control():
    return BufferCascadeControl(
        active_buffer_charging=True,
        buffer_on_delta_k=5,
        buffer_off_delta_k=15,
        charge_temperature_k=353.15,
    )


def test_active_charge_never_starts_for_zero_residual():
    c = run(demand=0, modes=(0, 0), control=active_control())
    assert c.commands_w == (0, 0)
    assert c.boiler_to_buffer_w == 0


@pytest.mark.parametrize("demand", [40000, 200000, 400000])
def test_active_charge_uses_spare_capacity_without_extra_stage(demand):
    c = run(demand=demand, modes=(2, 0), control=active_control())
    assert c.boiler_to_buffer_w == min(100000, max(0, 250000 - demand))
    assert c.boiler_states[1].starts == (1 if demand > 250000 else 0)
    assert c.boiler_to_buffer_w * c.buffer_to_network_w == 0
    assert c.boiler_power_w == c.boiler_to_network_w + c.boiler_to_buffer_w


def test_active_cycle_continues_after_load_disappears():
    state = BufferCascadeState(True, (1500, 0), (0, 600))
    c = run(demand=0, state=state, control=active_control())
    assert c.boiler_to_buffer_w == 100000
    assert c.commands_w[1] == 0
    c = run(
        demand=0, temperature=348.15, state=state, control=active_control()
    )
    assert c.commands_w == (0, 0)
    assert not c.state.charging


def test_start_reserve_bridges_startup_horizon():
    control = active_control()
    c = run(temperature=343.15, reserve=40e6, modes=(0, 0), control=control)
    assert c.commands_w == (0, 0)
    c = run(temperature=343.15, reserve=30e6, modes=(0, 0), control=control)
    assert c.boiler_states[0].starts == 1
    assert c.buffer_to_network_w == 40000
    assert c.unmet_w == 0


def test_charge_progress_sensor_is_independent_of_delivery_sensor():
    c = buffer_cascade_interval(
        (P,),
        (BoilerState(mode=2),),
        BufferCascadeState(True, (1500,), (0,)),
        0,
        BufferObservation(333.15, 343.15, 100000, 100000, 100e6, 348.15),
        (True,),
        active_control(),
        300,
    )
    assert not c.state.charging
    assert c.commands_w == (0,)


def load_control():
    return active_control().model_copy(
        update={"load_dependent_dispatch": True}
    )


def test_load_dispatch_never_starts_without_residual():
    c = run(demand=0, modes=(0, 0), control=load_control())
    assert c.commands_w == (0, 0)


def test_low_load_uses_minimum_instead_of_fast_charging():
    c = run(demand=40000, control=load_control())
    assert c.commands_w == (75000, 0)
    assert c.boiler_to_buffer_w == 35000


@pytest.mark.parametrize("temperature", [338.15, 343.15, 348.15])
def test_continuous_modulation_has_signed_feedback(temperature):
    state = BufferCascadeState(False, (1500, 0), (0, 600), 1, 100000)
    c = run(
        demand=100000,
        temperature=temperature,
        reserve=1e9,
        state=state,
        control=load_control(),
    )
    assert c.commands_w[0] == max(
        75000, 100000 + 15000 * (343.15 - temperature)
    )
    assert c.boiler_states[0].mode == 2
    assert c.boiler_to_buffer_w * c.buffer_to_network_w == 0


def test_mode_debounce_and_candidate_isolation():
    state = BufferCascadeState(False, (1500, 0), (0, 600))
    first = run(demand=100000, state=state, control=load_control())
    assert first.state.operating_mode == 0
    assert first == run(demand=100000, state=state, control=load_control())
    second = run(demand=100000, state=first.state, control=load_control())
    assert second.state.operating_mode == 1
    assert second.mode_reason == "sustained_high_load"
    assert state.smoothed_residual_w is None


def test_high_load_step_bypasses_mode_filter():
    state = BufferCascadeState(False, (1500, 0), (0, 600), 0, 40000)
    c = run(demand=400000, state=state, control=load_control())
    assert c.state.operating_mode == 0
    assert c.boiler_states[1].starts == 1
    assert c.commands_w[0] == 250000


def test_follower_uses_reserve_before_start():
    state = BufferCascadeState(False, (1500, 0), (0, 600), 1, 300000)
    c = run(
        demand=300000,
        reserve=1e9,
        temperature=343.15,
        state=state,
        control=load_control(),
    )
    assert c.commands_w == (250000, 0)
    assert c.buffer_to_network_w == 50000


def test_constant_modulatable_load_does_not_cycle():
    tank = MixedWaterTank(5, 1000, 4180, 0)
    temperature = 343.15
    state = BufferCascadeState(False, (1500,), (0,), 1, 100000)
    boilers = (BoilerState(mode=2),)
    for _ in range(288):
        c = buffer_cascade_interval(
            (P,),
            boilers,
            state,
            100000,
            BufferObservation(
                333.15,
                temperature,
                100000,
                100000,
                (temperature - 333.15) * tank.capacity_j_per_k,
            ),
            (True,),
            load_control(),
            300,
        )
        temperature += (
            (c.boiler_to_buffer_w - c.buffer_to_network_w)
            * 300
            / tank.capacity_j_per_k
        )
        assert c.boiler_states[0].mode == 2
        assert c.unmet_w == 0
        state, boilers = c.state, c.boiler_states
    assert temperature == pytest.approx(343.15)
    assert boilers[0].starts == 0


@pytest.mark.parametrize(
    "loads",
    [(40000,), (70000, 80000, 70000, 90000), (0, 100000, 40000, 300000)],
)
def test_load_dispatch_physical_mixed_buffer(loads):
    tank = MixedWaterTank(5, 1000, 4180, 0)
    temperature = 343.15
    state = BufferCascadeState(False, (0, 0), (600, 600))
    boilers = (BoilerState(), BoilerState())
    for step in range(576):
        demand = loads[(step // 12) % len(loads)]
        reserve = max(0, temperature - 333.15) * tank.capacity_j_per_k
        c = buffer_cascade_interval(
            (P, P),
            boilers,
            state,
            demand,
            BufferObservation(
                333.15,
                temperature,
                max(0, 348.15 - temperature) * tank.capacity_j_per_k / 300,
                300000,
                reserve,
            ),
            (True, True),
            load_control(),
            300,
        )
        temperature += (
            (c.boiler_to_buffer_w - c.buffer_to_network_w)
            * 300
            / tank.capacity_j_per_k
        )
        assert c.unabsorbed_w == pytest.approx(0, abs=1e-8)
        assert c.boiler_to_buffer_w * c.buffer_to_network_w == 0
        assert 333.15 - 1e-8 <= temperature <= 348.15 + 1e-8
        assert demand == pytest.approx(
            c.boiler_to_network_w + c.buffer_to_network_w + c.unmet_w
        )
        state, boilers = c.state, c.boiler_states
    if loads == (40000,):
        assert boilers[0].starts > 1
        assert boilers[1].starts == 0


def test_running_follower_is_not_stopped_by_temporary_reserve():
    state = BufferCascadeState(False, (1500, 1500), (0, 0), 1, 300000)
    c = run(
        demand=300000,
        reserve=1e9,
        temperature=343.15,
        modes=(2, 2),
        state=state,
        control=load_control(),
    )
    assert c.commands_w == (225000, 75000)
    assert c.boiler_states[1].mode == 2
