"""Optional solver rejection, replay and conservative coupling regression."""

import pickle
from importlib.metadata import version

import numpy as np
import pytest

pytest.importorskip("thermal_energy_storage_model")

from enersyslab.adapters.tes_1d import (  # noqa: E402
    boundary_inputs,
    run_probe,
    synthetic_storage,
)


def test_real_rejection_restores_complete_state_and_replays_accepted_trace():
    assert version("pathsim") == "0.32.1"
    assert version("thermal-energy-storage-1d") == "2.1.0"
    simulation, storage, scope = run_probe()
    attempts = simulation.attempts
    rejected = [a for a in attempts if not a["accepted"]]
    accepted = [a for a in attempts if a["accepted"]]
    assert rejected
    for index, attempt in enumerate(attempts):
        assert attempt["adapter_calls"] == 1
        assert attempt["pathsim_start_s"] == attempt["before"]["time_s"]
        assert attempt["pathsim_after_s"] == attempt["after"]["time_s"]
        assert attempt["trial"]["time_s"] == pytest.approx(
            attempt["start_s"] + attempt["dt_s"], abs=1e-14
        )
        if attempt["accepted"]:
            assert attempt["after"]["time_s"] == attempt["trial"]["time_s"]
            continue
        # Includes time, layers, transient ground, headspace, energy integrals,
        # last outlet, and a byte fingerprint of all external model internals.
        assert attempt["after"] == attempt["before"]
        assert (
            attempt["trial"]["temperatures_k"]
            != (attempt["before"]["temperatures_k"])
        )
        retry = attempts[index + 1]
        assert retry["before"] == attempt["before"]
        assert retry["dt_s"] < attempt["dt_s"]

    times, data = scope.read()
    assert len(times) == len(accepted) + 1
    np.testing.assert_array_equal(
        times[1:], [a["after"]["time_s"] for a in accepted]
    )
    np.testing.assert_array_equal(
        scope.step_sizes[1:], [a["dt_s"] for a in accepted]
    )
    np.testing.assert_allclose(
        np.diff(times), scope.step_sizes[1:], atol=1e-14
    )
    assert times[-1] == simulation.time == storage.committed.time == 2.0
    assert storage.candidate is storage.trial_model is None
    assert storage.interval_inputs is None

    # A new external model, with no rejected attempts in its history.
    reference, state = synthetic_storage()
    initial_energy = reference.get_stored_energy(state)
    flow_energy = loss_energy = 0.0
    for column, attempt in enumerate(accepted, 1):
        dt = attempt["dt_s"]
        trial = attempt["trial"]
        inputs = boundary_inputs(
            trial["mass_flow_kg_per_s"], trial["inlet_temperature_k"]
        )
        previous = pickle.dumps(state)
        out = reference.step(state, dt, inputs)
        assert pickle.dumps(state) == previous  # step must not mutate input
        state = out.state
        assert state.time == times[column]
        np.testing.assert_allclose(
            data[:4, column], state.temperatures + 273.15, rtol=0, atol=1e-10
        )
        np.testing.assert_allclose(
            attempt["after"]["loss_state_k"],
            state.loss_state + 273.15,
            rtol=0,
            atol=1e-10,
        )
        assert data[4, column] == pytest.approx(
            out.port_temperatures[1] + 273.15, rel=0, abs=1e-10
        )
        energy = reference.get_stored_energy(state)
        assert data[5, column] == pytest.approx(energy, rel=0, abs=1e-6)
        flow_energy += (
            dt
            * inputs.ports[0].m_dot
            * 4180.0
            * (inputs.ports[0].T_in - out.port_temperatures[1])
        )
        loss_energy += dt * out.Q_loss
        assert data[6, column] == pytest.approx(flow_energy, rel=0, abs=1e-6)
        assert data[7, column] == pytest.approx(loss_energy, rel=0, abs=1e-6)
        residual = energy - initial_energy - flow_energy + loss_energy
        tolerance = 1e-6 + 1e-10 * max(
            abs(energy - initial_energy), abs(flow_energy), abs(loss_energy)
        )
        assert abs(residual) < tolerance


def test_external_substeps_and_optional_state_are_repeatable():
    model, _ = synthetic_storage()
    model.config.headspace = True
    # Construct geometry again because headspace changes lid loss area.
    model = type(model)(model.config)
    state = model.initialize(np.linspace(70.0, 40.0, 4))
    inputs = boundary_inputs(0.5, 353.15)
    dt = 2.0
    assert dt > model.max_stable_dt(0.5)
    assert model._required_substeps(state, dt, inputs.ports, []) > 1
    before = pickle.dumps(state)
    first = model.step(state, dt, inputs)
    second = model.step(state, dt, inputs)
    assert pickle.dumps(state) == before
    assert first.state.time == state.time + dt
    assert not np.shares_memory(first.state.temperatures, state.temperatures)
    assert not np.shares_memory(first.state.loss_state, state.loss_state)
    np.testing.assert_array_equal(
        first.state.temperatures, second.state.temperatures
    )
    np.testing.assert_array_equal(
        first.state.loss_state, second.state.loss_state
    )
    assert first.state.T_headspace == second.state.T_headspace
    assert first.state.T_headspace != state.T_headspace
    assert first.port_temperatures == second.port_temperatures
    assert first.Q_loss == second.Q_loss
