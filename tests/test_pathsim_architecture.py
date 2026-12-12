"""C1 native lifecycle, physical graph, and conservative coupling evidence."""

import copy
import runpy
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from pathsim import Connection
from pathsim.blocks import ODE, Function
from pathsim.solvers import ESDIRK32, RKBS32

from enersyslab.experiments.native_pathsim import (
    AuditSimulation,
    dynamic_feedback,
    header_reference,
    hydraulic_graph,
)

EXAMPLES = Path(__file__).parents[1] / "examples/pathsim_native"


@pytest.mark.parametrize("solver", [RKBS32, ESDIRK32])
def test_native_dynamic_feedback_conservation_and_compact_reference(solver):
    traces = []
    for compact in (False, True):
        simulation, tank, control, scope, model = dynamic_feedback(
            compact=compact, Solver=solver
        )
        simulation.run(120, reset=True)
        times, data = scope.read()
        assert not simulation.graph.has_loops  # ODE breaks dynamic feedback.
        assert len(control.transitions) == 12
        assert len({state for _, state in control.transitions}) == 2
        assert {round(t) for t, _ in control.transitions} == set(
            range(10, 121, 10)
        )
        assert (
            abs(
                model.capacity_j_per_k * (data[0, -1] - data[0, 0])
                - data[1, -1]
            )
            < 1e-5
        )
        np.testing.assert_allclose(np.diff(times), scope.step_sizes[1:])
        for accepted, before, after in simulation.attempts:
            if not accepted:
                assert before == after
        simulation.run(120, reset=True)
        np.testing.assert_array_equal(times, scope.read()[0])
        np.testing.assert_array_equal(data, scope.read()[1])
        traces.append((times, data))
    # Native stage arithmetic can produce slightly different LTE step sizes.
    np.testing.assert_allclose(
        traces[0][1][:, -1], traces[1][1][:, -1], atol=1e-6
    )


@pytest.mark.parametrize("charge,discharge", [(3, 1), (1, 3), (2, 2), (0, 0)])
def test_native_memoryless_loop_matches_compact_physics(charge, discharge):
    simulation, tank, scope, model, hot, cold, c, d = hydraulic_graph(
        charge, discharge
    )
    simulation.reset()
    assert simulation.graph.has_loops
    reference = header_reference(charge, discharge, 333.15)
    if charge or discharge:
        assert hot.outputs[0] == pytest.approx(
            reference.hot.mixed_temperature_k, abs=1e-8
        )
        assert cold.outputs[0] == pytest.approx(
            reference.cold.mixed_temperature_k, abs=1e-8
        )
    else:
        assert hot.outputs[1] == cold.outputs[1] == 0
    before = tank.engine.state.copy()
    for _ in range(5):
        simulation._update(0)
    np.testing.assert_array_equal(tank.engine.state, before)
    for header in (hot, cold):
        assert abs(header.last.mass_residual_kg_per_s) < 1e-12
        assert abs(header.last.enthalpy_residual_w) < 1e-7
    assert reference.storage_power_w == pytest.approx(
        reference.charge_power_w - reference.discharge_power_w, abs=1e-7
    )


def test_native_mode_changes_reset_and_accepted_energy():
    simulation, tank, scope, model, hot, cold, c, d = hydraulic_graph()
    simulation.run(150, reset=True)
    times, data = scope.read()
    assert (
        abs(
            model.capacity_j_per_k * (data[0, -1] - data[0, 0])
            - data[1, -1]
            + data[2, -1]
        )
        < 1e-4
    )
    for tick in range(30, 151, 30):
        assert min(abs(times - tick)) < 1e-8
    simulation.run(150, reset=True)
    np.testing.assert_array_equal(times, scope.read()[0])
    np.testing.assert_array_equal(data, scope.read()[1])


@pytest.mark.parametrize("solver", [RKBS32, ESDIRK32])
def test_native_stage_lifecycle_order_and_rejected_state(solver):
    calls = []

    class TracedODE(ODE):
        def buffer(self, dt):
            calls.append("buffer")
            super().buffer(dt)

        def update(self, t):
            calls.append("update")
            super().update(t)

        def solve(self, t, dt):
            calls.append("solve")
            return super().solve(t, dt)

        def step(self, t, dt):
            calls.append("step")
            return super().step(t, dt)

        def revert(self):
            calls.append("revert")
            super().revert()

        def sample(self, t, dt):
            calls.append("sample")

    ode = TracedODE(lambda x, u, t: -x, 1.0)
    simulation = AuditSimulation(
        [ode],
        [],
        Solver=solver,
        dt=2,
        dt_max=2,
        tolerance_lte_abs=1e-6,
        tolerance_lte_rel=1e-6,
        log=False,
    )
    simulation.audit = lambda: copy.deepcopy(ode.engine.state)
    simulation.reset()
    calls.clear()
    outcome = simulation._timestep(2)
    assert not outcome[0]  # Actual native LTE rejection.
    assert calls[0] == "buffer"
    assert "step" in calls and "sample" not in calls
    assert calls[-2:] == ["revert", "update"]
    assert ("solve" in calls) == (solver is ESDIRK32)
    assert ode.engine.state == 1
    simulation.run(0.1, reset=True)
    assert "sample" in calls


def test_native_unconverged_algebraic_loop_is_a_hard_failure():
    block = Function(lambda value: value + 1)
    simulation = AuditSimulation(
        [block], [Connection(block, block)], iterations_max=8, log=False
    )
    with pytest.raises(RuntimeError, match="algebraic loop not converged"):
        simulation.reset()


def external_example():
    pytest.importorskip("thermal_energy_storage_model")
    return runpy.run_path(str(EXAMPLES / "c_external.py"))


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
def test_private_external_trials_commit_discard_and_multiple_instances(solver):
    lab = external_example()
    external = lab["ExternalTES"](lab["Design"](solver=solver))
    other = lab["ExternalTES"]()
    boundary = lab["HeldBoundary"](2, 350)
    before = external.fingerprint()
    a = external.trial(30, boundary)
    b = external.trial(30, boundary)
    assert external.fingerprint() == before
    np.testing.assert_array_equal(
        a.result.state.temperatures, b.result.state.temperatures
    )
    assert a.model is not b.model and a.model is not external.model
    assert not np.shares_memory(
        a.result.state.temperatures, external.state.temperatures
    )
    assert sum(a.exchange.mass_kg) == 0
    with pytest.raises(ValueError, match="Foreign"):
        other.commit(a)
    external.discard(a)
    assert external.fingerprint() == before
    with pytest.raises(ValueError, match="stale"):
        external.commit(a)
    external.commit(b)
    assert external.state.time == 30
    with pytest.raises(ValueError, match="stale"):
        external.commit(b)
    external.reset()
    assert external.fingerprint() == before


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
def test_external_candidate_rollback_under_real_pathsim_rejection(solver):
    lab = external_example()
    simulation, block, scope, assembly = lab["build"](
        "iterative", solver, dt=2, reject=True
    )
    simulation.run(2, reset=True)
    rejected = [a for a in simulation.attempts if not a[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)
    assert block.pending is None
    times, data = scope.read()
    assert block.external.state.time == pytest.approx(simulation.time)
    assert len(times) == len(block.accepted) + 1
    assert block.external.advances > len(block.accepted)
    assert block.interface_absolute_j < 1e-4
    simulation.run(2, reset=True)
    np.testing.assert_array_equal(times, scope.read()[0])
    np.testing.assert_array_equal(data, scope.read()[1])


def test_algebraic_updates_do_not_advance_external_state():
    lab = external_example()
    simulation, block, scope, assembly = lab["build"]()
    simulation.reset()
    before = block.external.fingerprint()
    for _ in range(10):
        simulation._update(0)
    assert block.external.advances == 0
    assert block.external.fingerprint() == before


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
def test_explicit_strategy_fails_closed_for_unsupported_conditions(solver):
    lab = external_example()
    external = lab["ExternalTES"](lab["Design"](solver=solver))
    before = external.fingerprint()
    with pytest.raises(ValueError, match="verified single step"):
        external.trial(300, lab["HeldBoundary"](40, 350), explicit_single=True)
    assert external.fingerprint() == before


@pytest.mark.parametrize("charge,discharge", [(3, 1), (1, 3), (2, 2), (0, 0)])
def test_explicit_single_matches_iterative_interval(charge, discharge):
    lab = external_example()
    results = []
    for strategy in ("explicit-single", "iterative"):
        simulation, block, scope, assembly = lab["build"](
            strategy, charge=charge, discharge=discharge
        )
        simulation.run(5, reset=True)
        assert block.interface_absolute_j < 1e-4
        results.append(block.external.state.temperatures.copy())
    np.testing.assert_allclose(*results, atol=1e-10, rtol=0)


def test_external_example_short_conservative_strategies():
    lab = external_example()
    for strategy, solver, dt in (
        ("explicit-single", "explicit", 1),
        ("iterative", "explicit", 30),
        ("iterative", "implicit", 30),
    ):
        result = lab["run"](strategy, solver, dt)
        assert abs(result["balance_residual_j"]) < 1e-4
        assert result["interface_absolute_j"] < 1e-4
        assert result["storage_copies"] == result["storage_advances"]


def test_controller_and_native_energy_rollback_on_actual_rejection():
    simulation, tank, control, scope, model = dynamic_feedback(reject=True)
    simulation.reset()
    initial = tank.engine.state.copy()
    assert not simulation._timestep(17)[0]
    np.testing.assert_array_equal(tank.engine.state, initial)
    assert control.on is True and not control.transitions
    assert control.pending is None
    assert simulation.time == 0


def test_modular_hydraulics_compact_reference_and_interface_integrals():
    results = []
    for compact in (False, True):
        simulation, tank, scope, model, hot, cold, c, d = hydraulic_graph(
            compact=compact
        )
        simulation.run(150, reset=True)
        times, data = scope.read()
        assert abs(data[5, -1]) <= data[6, -1] + 1e-10
        assert data[6, -1] < 1e-4
        results.append(data[:, -1])
    np.testing.assert_allclose(results[0][:5], results[1][:5], atol=1e-3)


def test_substeps_are_reported_and_means_differ_from_instantaneous_layers():
    lab = external_example()
    external = lab["ExternalTES"]()
    candidate = external.trial(30, lab["HeldBoundary"](35, 350))
    assert candidate.substeps > 1
    assert (
        abs(
            candidate.withdrawal_means_k[1]
            - candidate.endpoint_observations_k[1]
        )
        > 0.1
    )
    assert external.observe() == (333.15, 303.15)


def test_unknown_configuration_and_inconsistent_energy_fail_transactionally():
    lab = external_example()
    external = lab["ExternalTES"]()
    external.model.config.auto_substep = False
    before = external.fingerprint()
    with pytest.raises(ValueError, match="Unsupported mutated"):
        external.trial(1, lab["HeldBoundary"](2, 350), explicit_single=True)
    assert external.fingerprint() == before
    simulation, block, scope, assembly = lab["build"]()
    simulation.reset()
    before = block.external.fingerprint()

    def inconsistent(*args):
        result = assembly(*args)
        return replace(
            result, powers_w=(result.powers_w[0] + 10, result.powers_w[1])
        )

    block.assembly = inconsistent
    with pytest.raises(ValueError, match="interface conservation"):
        simulation._timestep(1)
    assert block.pending is None
    assert block.external.fingerprint() == before
    assert block.interface_absolute_j == 0

    # Equal/opposite errors must not disappear in a net storage balance.
    def cancelling(*args):
        return replace(assembly(*args), interface_residuals_w=(10, -10))

    block.assembly = cancelling
    with pytest.raises(ValueError, match="Circuit interface conservation"):
        simulation._timestep(1)
    assert block.external.fingerprint() == before


def test_two_independent_external_instances_share_only_pathsim_time():
    lab = external_example()
    from enersyslab.experiments.interval_pathsim import IntervalCoordinator

    first, second = lab["ExternalTES"](), lab["ExternalTES"]()
    blocks = [
        IntervalCoordinator(store, lab["CircuitAssembly"](c, d), "iterative")
        for store, c, d in ((first, 3, 1), (second, 1, 3))
    ]
    driver = ODE(lambda x, u, t: -x, 1.0)
    simulation = AuditSimulation(
        [*blocks, driver],
        [],
        Solver=RKBS32,
        dt=2,
        dt_max=2,
        tolerance_lte_abs=1e-6,
        tolerance_lte_rel=1e-6,
        log=False,
    )
    simulation.audit = lambda: (first.fingerprint(), second.fingerprint())
    simulation.run(2, reset=True)
    assert any(not a[0] for a in simulation.attempts)
    assert all(
        before == after
        for accepted, before, after in simulation.attempts
        if not accepted
    )
    assert first.state.time == second.state.time == simulation.time
    assert len(blocks[0].accepted) == len(blocks[1].accepted)
    assert not np.shares_memory(
        first.state.temperatures, second.state.temperatures
    )
    assert first.model is not second.model


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
def test_net_port_interval_matches_unchanged_production_newton(solver):
    lab = external_example()
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage
    from enersyslab.experiments.native_pathsim import WATER

    charge, discharge, dt = 40, 5, 30

    def boundary(t, top, outlets):
        hot = outlets[0] + 12
        cold = 303.15 + 0.5 * (outlets[1] - 303.15)
        supplied = charge * 4180 * 12
        delivered = discharge * 4180 * (outlets[1] - cold)
        return (
            (supplied, 0, delivered, delivered, 0),
            ((charge, hot), (discharge, cold)),
            0,
        )

    reference = TwoCircuitStorage(
        dict(
            volume_m3=1,
            height_m=2,
            layers=6,
            charge_in_height_m=2,
            charge_out_height_m=0,
            discharge_in_height_m=0,
            discharge_out_height_m=2,
            ua_w_per_k=0,
            effective_conductivity_w_per_m_k=0.6,
            advection_scheme="upwind",
            loss_model="constant_ambient",
        ),
        WATER,
        np.linspace(60, 30, 6) + 273.15,
        293.15,
        boundary,
    )
    reference.model.config.solver = solver
    reference.buffer(dt)
    reference.step(0, dt)
    simulation, block, scope, assembly = lab["build"](
        "iterative", solver, dt, charge=charge, discharge=discharge
    )
    simulation.reset()
    block.buffer(dt)
    block.step(0, dt)
    np.testing.assert_allclose(
        block.pending[0].result.state.temperatures,
        reference.candidate.state.temperatures,
        atol=1e-10,
        rtol=0,
    )


def test_external_trials_are_cached_across_native_implicit_stages():
    lab = external_example()
    simulation, block, scope, assembly = lab["build"](
        "iterative", "implicit", dt=1, Solver=ESDIRK32
    )
    simulation.run(2, reset=True)
    assert len(block.accepted) == 2
    assert block.external.state.time == 2
    assert block.interface_absolute_j < 1e-4
