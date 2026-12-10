"""Independent numerical semantics and transactional prototype regressions."""

import copy
import pickle
import runpy
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("thermal_energy_storage_model")

from thermal_energy_storage_model import (  # noqa: E402
    ConstantAmbientLoss,
    StorageConfig,
    StorageInputs,
    ThermalStorage1D,
    UniformDiffusor,
)

prototype = runpy.run_path(
    str(Path(__file__).parents[1] / "scripts/investigate_tes_coupling.py")
)
METHODS = prototype["METHODS"]
Case = prototype["Case"]
JointExperiment = prototype["JointExperiment"]
audited_clone = prototype["audited_clone"]
instantaneous_headers = prototype["instantaneous_headers"]
run = prototype["run"]


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
@pytest.mark.parametrize("charge,discharge", [(8, 0), (0, 5), (8, 5), (8, 8)])
def test_exact_header_semantics_before_buoyancy(solver, charge, discharge):
    model = ThermalStorage1D(
        StorageConfig(
            volume=15,
            height=3,
            n_nodes=5,
            rho=1000,
            cp=4180,
            solver=solver,
            buoyancy=False,
            advection_scheme="upwind",
            loss_model=ConstantAmbientLoss(0, 20),
        )
    )
    state = model.initialize(np.linspace(80, 35, 5))
    inputs = StorageInputs.two_port(
        m_dot_charge=charge,
        T_charge_in=90,
        m_dot_discharge=discharge,
        T_discharge_in=30,
        height=3,
    )
    before = pickle.dumps(state)
    out = model.step(state, 75, inputs)
    assert pickle.dumps(state) == before
    basis = state if solver == "explicit" else out.state
    expected = (
        instantaneous_headers(
            [basis.T_bottom + 273.15, basis.T_top + 273.15],
            ((charge, 363.15), (discharge, 303.15)),
        )
        - 273.15
    )
    by_label = dict(
        zip(
            [p.label for p in inputs.ports], out.port_temperatures, strict=True
        )
    )
    if charge:
        assert by_label["charge_out"] == pytest.approx(expected[0], abs=1e-12)
        assert by_label["charge_in"] == state.T_top
    if discharge:
        assert by_label["discharge_out"] == pytest.approx(
            expected[1], abs=1e-12
        )
        assert by_label["discharge_in"] == state.T_bottom


def test_substep_outputs_are_energy_means_not_endpoint_observations():
    experiment = JointExperiment(Case("substeps", charge=40))
    storage = experiment
    inputs = StorageInputs.two_port(
        m_dot_charge=40,
        T_charge_in=90,
        m_dot_discharge=5,
        T_discharge_in=30,
        height=3,
    )
    model = copy.deepcopy(storage.model)
    state = storage.committed.copy()
    count = model._required_substeps(state, 300, inputs.ports, [])
    assert count > 1
    full = model.step(state, 300, inputs)
    model.config.auto_substep = False
    outputs = []
    for _ in range(count):
        out = model.step(state, 300 / count, inputs)
        outputs.append(out)
        state = out.state
    np.testing.assert_array_equal(full.state.temperatures, state.temperatures)
    np.testing.assert_allclose(
        full.port_temperatures,
        np.mean([o.port_temperatures for o in outputs], axis=0),
        rtol=0,
        atol=1e-12,
    )
    assert full.Q_loss == pytest.approx(np.mean([o.Q_loss for o in outputs]))
    assert abs(full.port_temperatures[1] - full.state.T_bottom) > 0.1


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("clone", ["deep", "audited"])
def test_private_trials_rollback_replay_and_reset(method, clone):
    experiment = JointExperiment(
        Case(
            "trial",
            ground=True,
            charge=40,
            reservoir=method == "energy-output",
        ),
        clone,
    )
    before = experiment.fingerprint()
    pair = experiment.attempt(300, method)
    layers = [t[1].state.temperatures.copy() for t in pair]
    ground = [t[1].state.loss_state.copy() for t in pair]
    assert experiment.fingerprint() == before
    experiment.revert()
    assert experiment.fingerprint() == before
    pair = experiment.attempt(300, method)
    for i, trial in enumerate(pair):
        np.testing.assert_array_equal(trial[1].state.temperatures, layers[i])
        np.testing.assert_array_equal(trial[1].state.loss_state, ground[i])
    experiment.commit_pair()
    assert experiment.committed.time == experiment.other.committed.time == 300
    experiment.reset()
    assert experiment.fingerprint() == before
    pair = experiment.attempt(300, method)
    for i, trial in enumerate(pair):
        np.testing.assert_array_equal(trial[1].state.temperatures, layers[i])


@pytest.mark.parametrize(
    "charge,discharge", [(8, 0), (0, 5), (0, 0), (8, 5), (8, 7.999), (8, 8)]
)
def test_single_explicit_header_solve_matches_joint_newton(charge, discharge):
    case = Case("single", charge=charge, discharge=discharge)
    header = run(case, "header", 75, duration=300)
    newton = run(case, "newton", 75, duration=300)
    assert header["completed"] and header["conservation_pass"]
    assert header["storage_advances"] == 8
    np.testing.assert_allclose(
        header["layers_deg_c"], newton["layers_deg_c"], rtol=0, atol=1e-9
    )


@pytest.mark.parametrize("method", ["committed", "pc2", "pc3"])
def test_equal_flows_can_hide_interface_error_in_identical_layers(method):
    case = Case("equal", discharge=8)
    coarse = run(case, method, 75, duration=300)
    reference = run(case, "newton", 75, duration=300)
    assert coarse["completed"]
    assert not coarse["conservation_pass"]
    assert np.max(coarse["interface_absolute_j"]) > 1e6
    assert max(map(abs, coarse["internal_residual_j"])) < 1e-3
    np.testing.assert_array_equal(
        coarse["layers_deg_c"], reference["layers_deg_c"]
    )
    # Also retain each interface error when system errors cancel.
    np.testing.assert_allclose(
        coarse["system_residual_j"],
        np.array(coarse["internal_residual_j"])
        + np.sum(coarse["interface_signed_j"], axis=1),
        atol=1e-6,
    )


@pytest.mark.parametrize(
    "case", [Case("sub", charge=40), Case("implicit", solver="implicit")]
)
def test_dynamic_outlets_defeat_instantaneous_headers(case):
    result = run(case, "header", 300, duration=600)
    assert result["completed"]
    assert not result["conservation_pass"]
    assert np.max(result["interface_absolute_j"]) > 1e3


def test_energy_outputs_are_feasible_only_for_reservoir_boundary_contract():
    case = Case("reservoir", reservoir=True, charge=40)
    result = run(case, "energy-output", 300, duration=600)
    reference = run(case, "newton", 300, duration=600)
    assert result["conservation_pass"]
    assert result["storage_advances"] == 4
    np.testing.assert_array_equal(
        result["layers_deg_c"], reference["layers_deg_c"]
    )
    with pytest.raises(ValueError, match="requires prescribed inlet"):
        JointExperiment(Case("feedback")).attempt(75, "energy-output")


@pytest.mark.parametrize("clone", ["deep", "audited"])
def test_admission_without_a_root_fails_transactionally(clone):
    experiment = JointExperiment(Case("admission", admission=True), clone)
    before = experiment.fingerprint()
    with pytest.raises(ValueError, match="did not converge"):
        experiment.attempt(75, "newton")
    experiment.revert()
    assert experiment.fingerprint() == before


def test_selective_clone_isolates_caches_configuration_and_loss_aliases():
    experiment = JointExperiment(Case("ground", ground=True))
    model = experiment.model
    trial = audited_clone(model)
    assert trial._V_nodes is model._V_nodes
    assert trial.config is not model.config
    assert trial.config.loss_model is trial._loss_model
    assert trial._loss_model is not model._loss_model
    assert not np.shares_memory(
        trial._loss_model.ground_areas, model._loss_model.ground_areas
    )
    trial._port_weight_cache[999] = [(0, 1)]
    trial.config.cp = 1
    trial._loss_model.initial_temperatures[:] = 99
    assert 999 not in model._port_weight_cache
    assert model.config.cp == 4180
    assert np.all(model._loss_model.initial_temperatures != 99)
    model._diffusor = UniformDiffusor(1)
    with pytest.raises(ValueError, match="Unaudited"):
        audited_clone(model)


def test_implicit_outlets_precede_convective_adjustment():
    model = ThermalStorage1D(
        StorageConfig(
            volume=15,
            height=3,
            n_nodes=5,
            rho=1000,
            cp=4180,
            solver="implicit",
            buoyancy=True,
            loss_model=ConstantAmbientLoss(0, 20),
        )
    )
    state = model.initialize(np.full(5, 50.0))
    inputs = StorageInputs.two_port(
        m_dot_discharge=20,
        T_discharge_in=90,
        height=3,
    )
    mixed = model.step(state, 300, inputs)
    model.config.buoyancy = False
    unmixed = model.step(state, 300, inputs)
    assert mixed.port_temperatures == unmixed.port_temperatures
    assert abs(mixed.port_temperatures[-1] - mixed.state.T_top) > 0.1


def test_disabled_substeps_warn_and_do_not_make_coarse_euler_accurate():
    model = ThermalStorage1D(
        StorageConfig(
            volume=15,
            height=3,
            n_nodes=5,
            rho=1000,
            cp=4180,
            advection_scheme="upwind",
            auto_substep=False,
            loss_model=ConstantAmbientLoss(0, 20),
        )
    )
    state = model.initialize(np.linspace(80, 35, 5))
    inputs = StorageInputs.two_port(
        m_dot_charge=40,
        T_charge_in=90,
        height=3,
    )
    with pytest.warns(RuntimeWarning, match="stability limit"):
        raw = model.step(state, 300, inputs)
    model.config.auto_substep = True
    stable = model.step(state, 300, inputs)
    assert max(abs(raw.state.temperatures - stable.state.temperatures)) > 1
    assert raw.port_temperatures[1] == state.T_bottom


def test_equal_flow_source_without_a_sink_has_no_consistent_solution():
    experiment = JointExperiment(Case("singular", discharge=8))

    def no_sink(index, outlets):
        bottom, top = outlets[2 * index : 2 * index + 2]
        return ((8 * 4180, 0, 0, 0, 0), ((8, bottom + 1), (8, top)), 0)

    experiment.boundary_at = no_sink
    before = experiment.fingerprint()
    with pytest.raises(ValueError, match="did not converge"):
        experiment.attempt(37.5, "newton")
    assert experiment.fingerprint() == before


@pytest.mark.parametrize(
    "ground,solver",
    [(False, "explicit"), (True, "explicit"), (True, "implicit")],
)
def test_audited_clone_matches_full_copy_in_all_recorded_physics(
    ground, solver
):
    case = Case("clone", charge=40, ground=ground, solver=solver)
    deep = run(case, "newton", 300, duration=600, clone="deep")
    audited = run(case, "newton", 300, duration=600, clone="audited")
    for key in (
        "layers_deg_c",
        "interface_signed_j",
        "interface_absolute_j",
        "internal_residual_j",
        "system_residual_j",
        "loss_energy_j",
        "ground_max_residual_j",
        "storage_advances",
    ):
        assert deep[key] == audited[key]
