"""C2a grouped physics, joint acceptance and rejection regressions."""

import runpy
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from pathsim.solvers import ESDIRK32, RKBS32

from enersyslab.experiments.execution_groups import (
    AlgebraicGroup,
    HeaderCircuit,
    TemperatureLaw,
)
from enersyslab.experiments.native_pathsim import WATER, header_reference

ROOT = Path(__file__).parents[1]


def example():
    return runpy.run_path(str(ROOT / "examples/execution_groups/reference.py"))


def external():
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.experiments.external_interval import ExternalTES
    from enersyslab.experiments.interval_contract import HeldBoundary
    from enersyslab.experiments.interval_group import (
        GroupBoundary,
        IntervalGroup,
    )

    return ExternalTES, HeldBoundary, GroupBoundary, IntervalGroup


@pytest.mark.parametrize("flows", [(3, 1), (1, 3), (2, 2), (0, 0), (3, 0)])
def test_group_strategies_share_domain_equations_and_c1_reference(flows):
    circuit = HeaderCircuit(WATER)
    expected = header_reference(*flows, 333.15)
    target = [
        expected.hot.mixed_temperature_k or 300,
        expected.cold.mixed_temperature_k or 300,
    ]
    for strategy in ("direct", "root"):
        group = circuit.group(strategy)
        result = group.solve((*flows, 333.15, 333.15), [330, 310])
        np.testing.assert_allclose(result, target, atol=1e-10, rtol=0)
        physical = circuit.evaluate(result, (*flows, 333.15, 333.15))
        for header in (physical.hot, physical.cold):
            assert abs(header.mass_residual_kg_per_s) < 1e-12
            assert abs(header.enthalpy_residual_w) < 1e-7
        assert group.max_residual_k < 1e-10


def test_components_are_replaceable_and_bad_groups_fail_closed():
    circuit = HeaderCircuit(
        WATER, source=TemperatureLaw(0.9, 40), load=TemperatureLaw(0.3, 220)
    )
    results = [
        circuit.group(s).solve((3, 1, 340, 310), [330, 310])
        for s in ("direct", "root")
    ]
    np.testing.assert_allclose(*results, atol=1e-10, rtol=0)
    broken = AlgebraicGroup(lambda x, u: np.array([1.0]), lambda u: [300])
    with pytest.raises(ValueError, match="did not converge"):
        broken.solve((), [300])
    singular = HeaderCircuit(WATER, load=TemperatureLaw(1, 0))
    with pytest.raises(ValueError, match="Singular"):
        singular.group("direct").solve((1, 1, 330, 310), [330, 310])


def test_grouped_native_trajectories_energy_and_switches():
    results = [
        example()["run_hydraulic"](s) for s in ("native", "direct", "root")
    ]
    for result in results:
        assert abs(result["balance_residual_j"]) < 1e-4
        assert result["interface_absolute_j"] < 1e-4
        assert result["switches_s"] == results[0]["switches_s"]
        np.testing.assert_allclose(
            result["temperatures_k"][-1],
            results[0]["temperatures_k"][-1],
            atol=1e-9,
            rtol=0,
        )
        np.testing.assert_allclose(
            np.diff(result["times_s"]), result["dt_s"][1:]
        )
        np.testing.assert_allclose(
            np.interp(
                results[0]["times_s"],
                result["times_s"],
                result["temperatures_k"],
            ),
            results[0]["temperatures_k"],
            atol=1e-7,
            rtol=0,
        )
    assert results[1]["native_loop_iterations"] == 0
    assert (
        results[1]["algebraic_evaluations"]
        < results[0]["algebraic_evaluations"] / 10
    )


@pytest.mark.parametrize(
    "fault", ["discard", "reset", "mass", "energy", "port", "nan"]
)
def test_joint_barrier_never_partially_commits(fault):
    TES, Boundary, Boundaries, Group = external()
    stores = [TES(), TES()]
    group = Group(stores)
    candidate = group.trial(
        1, Boundaries((Boundary(2, 350), Boundary(1, 340)))
    )
    second = candidate.members[1]
    if fault == "discard":
        stores[1].discard(second)
    elif fault == "reset":
        stores[1].reset()
    elif fault == "mass":
        second.exchange = replace(second.exchange, mass_kg=(1, 1))
    elif fault == "energy":
        second.exchange = replace(second.exchange, enthalpy_j=(1, 1))
    elif fault == "port":
        a, b = second.exchange.enthalpy_j
        second.exchange = replace(
            second.exchange, enthalpy_j=(a + 100, b - 100)
        )
    else:
        second.result.state.temperatures[0] = np.nan
    before = tuple(s.fingerprint() for s in stores)
    with pytest.raises(ValueError):
        group.commit(candidate)
    assert before == tuple(s.fingerprint() for s in stores)
    assert stores[0].state.time == 0
    assert all(not c.active for c in candidate.members)


def test_joint_isolation_ownership_and_no_double_advancement():
    TES, Boundary, Boundaries, Group = external()
    stores = [TES(), TES()]
    group = Group(stores)
    with pytest.raises(ValueError, match="Distinct"):
        Group([stores[0], stores[0]])
    boundary = Boundaries((Boundary(2, 350), Boundary(1, 340)))
    a, b = [group.trial(1, boundary) for _ in range(2)]
    for i, store in enumerate(stores):
        assert a.members[i].model is not store.model
        assert a.members[i].model is not b.members[i].model
        assert not np.shares_memory(
            a.members[i].result.state.temperatures, store.state.temperatures
        )
    assert a.members[0].model is not a.members[1].model
    group.discard(a)
    group.commit(b)
    assert [s.state.time for s in stores] == [1, 1]
    with pytest.raises(ValueError, match="stale"):
        group.commit(b)
    old = group.trial(1, boundary)
    group.reset()
    before = tuple(s.fingerprint() for s in stores)
    with pytest.raises(ValueError, match="stale"):
        group.commit(old)
    assert before == tuple(s.fingerprint() for s in stores)


@pytest.mark.parametrize("Solver", [RKBS32, ESDIRK32])
def test_actual_rejections_replay_and_zero_advancement_on_update(Solver):
    external()
    simulation, block, scope, assembly = example()["build_coupled"](
        dt=2, reject=True, Solver=Solver
    )
    simulation.reset()
    before = simulation.audit()
    for _ in range(5):
        simulation._update(0)
    assert simulation.audit() == before
    assert all(m.advances == 0 for m in block.external.members)
    simulation.run(2, reset=True)
    rejected = [a for a in simulation.attempts if not a[0]]
    assert rejected and all(before == after for _, before, after in rejected)
    assert block.pending is None
    assert all(
        m.state.time == pytest.approx(simulation.time)
        for m in block.external.members
    )
    times, data = scope.read()
    simulation.run(2, reset=True)
    np.testing.assert_array_equal(times, scope.read()[0])
    np.testing.assert_array_equal(data, scope.read()[1])


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
def test_coupled_temporal_convergence_and_mode_reset(solver):
    external()
    lab = example()
    results = [lab["run_coupled"](dt, solver) for dt in (10, 5, 2.5)]
    layers = [np.array(r["final_layers_k"]) for r in results]
    assert np.max(abs(layers[1] - layers[2])) < np.max(
        abs(layers[0] - layers[2])
    )
    for result in results:
        assert max(map(abs, result["balance_residuals_j"])) < 1e-4
        assert max(result["circuit_interface_absolute_j"]) < 1e-4
        assert result["mass_residual_kg"] == 0
    sim, block, scope, assembly = lab["build_coupled"](solver=solver)
    sim.run(90, reset=True)
    times, data = scope.read()
    assert assembly.transfer == 1
    assert all(min(abs(times - tick)) < 1e-8 for tick in (30, 60, 90))
    sim.run(90, reset=True)
    np.testing.assert_array_equal(times, scope.read()[0])
    np.testing.assert_array_equal(data, scope.read()[1])


def test_coupled_errors_and_changed_branch_discard():
    external()
    sim, block, scope, assembly = example()["build_coupled"]()
    sim.reset()
    before = sim.audit()
    block.buffer(10)
    block.step(0, 10)
    candidate = block.pending[0]
    block.revert()
    assert before == sim.audit()
    assembly.transfer = 4
    block.buffer(10)
    block.step(0, 10)
    assert block.pending[0].boundary != candidate.boundary
    assert all(not c.active for c in candidate.members)
    block.revert()
    block.assembly = lambda *args: replace(
        assembly(*args), interface_residuals_w=(0, 10, -10, 0, 0, 0)
    )
    block.buffer(10)
    with pytest.raises(ValueError, match="Circuit interface"):
        block.step(0, 10)
    assert before == sim.audit()


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
@pytest.mark.parametrize("transfer", [0.0, 1.0, 4.0, 40.0])
def test_joint_response_matches_existing_production_newton(solver, transfer):
    external()
    reference = runpy.run_path(
        str(ROOT / "examples/execution_groups/production_reference.py")
    )["ProductionJointReference"](transfer, solver)
    expected = reference.trial_layers(30)
    sim, block, scope, assembly = example()["build_coupled"](30, solver)
    sim.reset()
    assembly.transfer = transfer
    block.buffer(30)
    block.step(0, 30)
    actual = np.array(
        [
            c.result.state.temperatures + 273.15
            for c in block.pending[0].members
        ]
    )
    np.testing.assert_allclose(actual, expected, atol=1e-9, rtol=0)


def test_thermal_feedback_changes_first_storage_when_second_is_perturbed():
    external()
    layers = []
    for perturbation in (0, 20):
        sim, block, _, assembly = example()["build_coupled"]()
        sim.reset()
        block.external.members[1].state.temperatures[:] += perturbation
        block.buffer(10)
        block.step(0, 10)
        layers.append(
            block.pending[0].members[0].result.state.temperatures.copy()
        )
    assert np.max(abs(layers[1] - layers[0])) > 0.1


def test_nonlinear_component_uses_same_physics_with_root_strategy():
    class NonlinearReturn:
        def evaluate(self, inlet):
            lift = inlet - 303.15
            return 303.15 + 0.5 * lift + 0.001 * lift**2

    circuit = HeaderCircuit(WATER, load=NonlinearReturn())
    group = circuit.group("root")
    inputs = (3, 1, 333.15, 310)
    result = group.solve(inputs, [330, 310])
    assert max(abs(circuit.residual(result, inputs))) < 1e-10


@pytest.mark.parametrize("strategy", ["direct", "root"])
def test_group_reset_replays_native_trace_and_work(strategy):
    from enersyslab.experiments.native_pathsim import hydraulic_graph

    group = HeaderCircuit(WATER).group(strategy)
    simulation, _, scope, *_ = hydraulic_graph(group=group)
    simulation.run(150, reset=True)
    times, data = scope.read()
    count = group.evaluations
    simulation.run(150, reset=True)
    np.testing.assert_array_equal(times, scope.read()[0])
    np.testing.assert_array_equal(data, scope.read()[1])
    assert group.evaluations == count


def test_unsupported_second_explicit_member_discards_first_private_trial():
    TES, Boundary, Boundaries, Group = external()
    stores = [TES(), TES()]
    group = Group(stores)
    trials = []
    original = stores[0].trial

    def capture(*args, **kwargs):
        candidate = original(*args, **kwargs)
        trials.append(candidate)
        return candidate

    stores[0].trial = capture
    before = tuple(s.fingerprint() for s in stores)
    with pytest.raises(ValueError, match="verified single step"):
        group.trial(
            30,
            Boundaries((Boundary(1, 350), Boundary(40, 350))),
            explicit_single=True,
        )
    assert trials and not trials[0].active
    assert before == tuple(s.fingerprint() for s in stores)


def test_replaced_components_remain_exchangeable_in_the_native_plant():
    from enersyslab.experiments.native_pathsim import hydraulic_graph

    final = []
    for strategy in ("native", "direct", "root"):
        circuit = HeaderCircuit(
            WATER,
            source=TemperatureLaw(1, 8),
            load=TemperatureLaw(0.4, 0.6 * 303.15),
        )
        group = None if strategy == "native" else circuit.group(strategy)
        sim, _, scope, model, *_ = hydraulic_graph(
            group=group, circuit=circuit
        )
        sim.run(150, reset=True)
        data = scope.read()[1]
        balance = model.capacity_j_per_k * (data[0, -1] - data[0, 0])
        assert abs(balance - data[1, -1] + data[2, -1]) < 1e-4
        assert data[6, -1] < 1e-4
        final.append(data[0, -1])
    np.testing.assert_allclose(final, final[0], atol=1e-9, rtol=0)
