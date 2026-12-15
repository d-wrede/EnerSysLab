"""Shared storage construction, coupled ports and joint native acceptance."""

import json
from pathlib import Path

import numpy as np
import pytest
from pathsim.blocks import ODE

from enersyslab.modular_config import Configuration, load_modular, read_yaml

ROOT = Path(__file__).parents[1]
EXAMPLE = ROOT / "examples/modular_storage/coupled.yaml"


def build(data=None):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.modular_runtime import build_modular

    return build_modular(
        load_modular(EXAMPLE)
        if data is None
        else Configuration.model_validate(data)
    )


def test_two_storage_yaml_exchanges_close_separately_and_reset(tmp_path):
    runtime = build()
    interval = runtime.coordinator
    accepted = []
    original = interval.sample

    def capture(t, dt):
        if interval.pending is not None:
            trial = interval.pending[0]
            accepted.append(
                (t, trial.boundary, [c.exchange for c in trial.members])
            )
        original(t, dt)

    interval.sample = capture
    result = runtime.export(tmp_path)
    for t, boundary, exchanges in accepted:
        # Both signed mass and enthalpy cross the same identified connection.
        assert exchanges[0].mass_kg[1] == -exchanges[1].mass_kg[0]
        assert exchanges[0].enthalpy_j[1] == pytest.approx(
            -exchanges[1].enthalpy_j[0], abs=1e-5
        )
        assert boundary.members[0].net_mass_flow_kg_per_s == (
            boundary.members[1].net_mass_flow_kg_per_s
        )
        if t <= 30:
            assert all(sum(e.enthalpy_j) > 0 for e in exchanges)
        elif t <= 45:
            assert all(e.mass_kg == (0, 0) for e in exchanges)
        else:
            assert all(sum(e.enthalpy_j) < 0 for e in exchanges)
    assert result["accepted_intervals"] == 18
    assert abs(result["balance_residual_j"]) < 1e-4
    assert result["interface_absolute_j"] < 1e-4
    assert max(result["component_interface_absolute_j"].values()) < 1e-4
    assert all(
        abs(s["water_residual_j"]) < 1e-4 for s in result["storages"].values()
    )
    ground = result["storages"]["tes"]
    assert ground["ground_transfer_energy_j"] > 0
    assert ground["ground_stored_energy_j"] > 0
    assert ground["ground_far_energy_j"] > 0
    assert abs(ground["ground_residual_j"]) < 1e-5
    assert runtime.external.members[0].model.config.geometry.volume == 10
    volumes = runtime.external.members[0].model._V_nodes
    assert not np.allclose(volumes, volumes[0])
    np.testing.assert_allclose(np.diff(result["time_s"]), result["dt_s"][1:])
    snapshot = json.loads(
        (tmp_path / "modular_configuration.json").read_text()
    )
    assert Configuration.model_validate(snapshot) == runtime.config
    portable = json.loads((tmp_path / "modular_result.json").read_text())
    assert "ground_residual_kwh" in portable["storages"]["tes"]
    assert runtime.run() == result


def test_joint_storage_lte_rejection_and_failed_prepare_are_atomic():
    runtime = build()
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1.0))
    first = runtime.run()
    rejected = [item for item in runtime.simulation.attempts if not item[0]]
    assert rejected and all(before == after for _, before, after in rejected)
    assert runtime.run() == first
    runtime.simulation.reset()
    coordinator = runtime.coordinator
    before = runtime.simulation.audit()
    coordinator.buffer(5)
    coordinator.step(0, 5)
    candidate = coordinator.pending[0]
    assert runtime.simulation.audit() == before
    candidate.members[1].generation += 1
    with pytest.raises(ValueError, match="Foreign or stale"):
        runtime.external.commit(candidate)
    assert not any(c.active for c in candidate.members)
    assert runtime.simulation.audit() == before
    coordinator.revert()


def test_small_buffer_requires_real_internal_substeps():
    data = load_modular(EXAMPLE).model_dump()
    data["plant"]["components"]["buffer"]["parameters"]["volume_m3"] = 0.005
    data["scenario"].update(
        duration_s=5, inputs=data["scenario"]["inputs"][:1]
    )
    runtime = build(data)
    result = runtime.run()
    assert result["accepted_internal_substeps"] > 2
    assert abs(result["storages"]["buffer"]["water_residual_j"]) < 1e-5


@pytest.mark.parametrize(
    "fault",
    [
        "explicit_ground",
        "implicit_ground",
        "ground_shape",
        "ground_missing",
        "ground_far",
        "ground_dt",
        "state_owner",
        "swapped_members",
        "missing_connection",
        "interior_port",
        "weather_ambient",
    ],
)
def test_storage_contract_rejects_unsupported_cases(fault):
    data = load_modular(EXAMPLE).model_dump()
    p, s = data["plant"], data["scenario"]
    params = p["components"]["tes"]["parameters"]
    if fault == "explicit_ground":
        p["execution_groups"][1]["strategy"] = "explicit-single"
    elif fault == "implicit_ground":
        params["solver"] = "implicit"
    elif fault == "ground_shape":
        s["initial_state"]["tes"].update(
            ground_temperature_k=None, ground_temperatures_k=[[285]]
        )
    elif fault == "ground_missing":
        s["initial_state"]["tes"]["ground_temperature_k"] = None
    elif fault == "ground_far":
        s["storage_inputs"]["tes"]["far_ground_temperature_k"] = None
    elif fault == "ground_dt":
        s["max_dt_s"] = 1e6
    elif fault == "state_owner":
        s["initial_state"].pop("buffer")
    elif fault == "swapped_members":
        p["execution_groups"][1]["members"].reverse()
    elif fault == "missing_connection":
        p["connections"].pop()
    elif fault == "interior_port":
        params["charge_in_height_m"] /= 2
    elif fault == "weather_ambient":
        s["storage_inputs"]["tes"]["ambient_temperature_source"] = "weather"
    with pytest.raises(ValueError):
        Configuration.model_validate(data)


def test_ground_profile_reset_and_shared_production_construction():
    data = load_modular(EXAMPLE).model_dump()
    profile = [[280 + i + j for j in range(3)] for i in range(6)]
    data["scenario"]["initial_state"]["tes"].update(
        ground_temperature_k=None, ground_temperatures_k=profile
    )
    runtime = build(data)
    store = runtime.external.members[0]
    np.testing.assert_allclose(
        store.state.loss_state[1:, :-1] + 273.15, profile
    )
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage

    production = TwoCircuitStorage(
        store.design.parameters,
        runtime.assembly.water,
        store.design.initial_temperatures_k,
        store.design.ambient_temperature_k,
        lambda *args: None,
        ground_initial_temperatures_k=profile,
        far_ground_temperature_k=store.design.far_ground_temperature_k,
    )
    np.testing.assert_array_equal(
        production.committed.temperatures, store.state.temperatures
    )
    np.testing.assert_array_equal(
        production.committed.loss_state, store.state.loss_state
    )
    assert runtime.run() == runtime.run()


def test_solar70_storage_parameters_are_accepted_without_design_changes():
    data = load_modular(EXAMPLE).model_dump()
    plant = read_yaml(
        ROOT / "tests/fixtures/tempelhof_legacy/plant_tempelhof_solar_70.yaml"
    )
    for target, source in (("tes", "ptes"), ("buffer", "buffer")):
        parameters = plant["components"][source]["parameters"]
        data["plant"]["components"][target]["parameters"] = parameters
        layers = parameters["layers"]
        data["scenario"]["initial_state"][target]["temperatures_k"] = [
            320
        ] * layers
    runtime = build(data)
    result = runtime.run()
    assert result["passed"]
    assert runtime.external.members[0].design.volume_m3 == 10500
    assert runtime.external.members[1].design.volume_m3 == 15


@pytest.mark.parametrize("loss", ["constant_ambient", "surface_ambient"])
def test_large_ptes_short_explicit_comparison(loss):
    data = load_modular(EXAMPLE).model_dump()
    # Isolated comparison of the actual large geometry, with fixed losses.
    # The Solar-70 transient-ground design is tested separately and never
    # admitted to explicit-single coupling.
    p = data["plant"]["components"]["tes"]["parameters"]
    original = read_yaml(
        ROOT / "tests/fixtures/tempelhof_legacy/plant_tempelhof_solar_70.yaml"
    )
    p.update(original["components"]["ptes"]["parameters"])
    p.update(
        loss_model=loss,
        solver="explicit",
        ground=None,
        upper_side_boundary="ground",
    )
    if loss == "constant_ambient":
        p.update(ua_w_per_k=15, u_lid_w_per_m2_k=None)
    else:
        p.update(
            ua_w_per_k=None,
            u_lid_w_per_m2_k=0.15,
            u_side_w_per_m2_k=0.1,
            u_floor_w_per_m2_k=0.1,
        )
    state = data["scenario"]["initial_state"]["tes"]
    state.update(
        temperatures_k=np.linspace(333.15, 308.15, 10).tolist(),
        ground_temperature_k=None,
    )
    data["scenario"]["storage_inputs"]["tes"]["far_ground_temperature_k"] = (
        None
    )
    results = []
    for strategy in ("iterative", "explicit-single"):
        data["plant"]["execution_groups"][1]["strategy"] = strategy
        p["solver"] = "implicit" if strategy == "iterative" else "explicit"
        results.append(build(data).run())
    np.testing.assert_allclose(
        results[0]["final_temperatures_k"],
        results[1]["final_temperatures_k"],
        atol=1e-6,
        rtol=0,
    )
    assert results[1]["external_advances"] < results[0]["external_advances"]
    assert results[1]["accepted_internal_substeps"] == 36
    # Even though the large store remains eligible, the tiny member forbids
    # explicit-single for the complete acceptance group (no fallback).
    data["plant"]["components"]["buffer"]["parameters"]["volume_m3"] = 0.005
    with pytest.raises(ValueError, match="verified single step"):
        build(data).run()


def test_invalid_ground_candidate_cannot_partially_commit_group():
    runtime = build()
    runtime.simulation.reset()
    before = runtime.simulation.audit()
    block = runtime.coordinator
    block.buffer(5)
    block.step(0, 5)
    candidate = block.pending[0]
    candidate.members[0].result.state.loss_state[2, 0] += 1
    with pytest.raises(ValueError, match="ground conservation"):
        runtime.external.commit(candidate)
    assert runtime.simulation.audit() == before
    assert not any(c.active for c in candidate.members)
    block.revert()
