"""YAML topology, conservation and native transaction integration tests."""

import copy
import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from pathsim.blocks import ODE

from enersyslab.cli import main
from enersyslab.modular_config import Configuration, load_modular, read_yaml

ROOT = Path(__file__).parents[1] / "examples/modular_thermal"


def build(name="charging", data=None):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.modular_runtime import build_modular

    return build_modular(
        Configuration.model_validate(data)
        if data is not None
        else load_modular(ROOT / f"{name}.yaml")
    )


@pytest.mark.parametrize(
    "name",
    ["charging", "discharging", "simultaneous", "switching_c", "extended_c"],
)
def test_yaml_runs_conserve_each_interface_and_total_energy(name):
    runtime = build(name)
    result = runtime.run()
    assert result["accepted_intervals"] > 0
    assert abs(result["balance_residual_j"]) < 1e-5
    assert max(result["component_interface_absolute_j"].values()) < 1e-5
    assert result["interface_absolute_j"] < 1e-5
    assert result["mass_residual_kg"] == 0
    assert result["temperature_residual_k"] <= 1e-10
    np.testing.assert_allclose(np.diff(result["time_s"]), result["dt_s"][1:])
    assert len(result["time_s"]) == result["accepted_intervals"] + 1
    assert result["time_s"][0] == result["dt_s"][0] == 0
    assert result["time_s"][-1] == runtime.config.scenario.duration_s
    energy = result["component_energy_j"]
    if name == "discharging":
        assert energy["collector.heat"] == 0
        assert energy["load.heat"] == pytest.approx(-120000)
    if name in ("simultaneous", "extended_c"):
        assert energy["collector.heat"] > 0
        assert energy["load.heat"] < 0
    if name == "switching_c":
        boundaries = runtime.coordinator.boundaries
        assert all(b[2] == 0 for b in boundaries if 20 < b[0] <= 35)
        assert any(b[2] > 0 for b in boundaries if b[0] <= 20)
        assert any(b[2] < 0 for b in boundaries if b[0] > 35)
    # Compare independently accumulated TES port exchange with source/pipe/load
    # claims, as well as the external model's own inventory acceptance gate.
    assert sum(energy.values()) == pytest.approx(
        runtime.external.energy_j, abs=1e-5
    )


def test_yaml_variants_change_physics_controls_and_real_topology():
    basic = build()
    extended = build("extended_c")
    assert (
        len(extended.config.plant.components)
        == len(basic.config.plant.components) + 1
    )
    assert (
        len(extended.config.plant.connections)
        == len(basic.config.plant.connections) + 1
    )
    assert extended.config.controls.variant == "C"
    assert extended.config.controls.sample_period_s == 5
    result = extended.run()
    assert len(result["final_temperatures_k"]) == 4
    assert result["component_energy_j"]["extra_pipe.loss"] < 0
    assert result["component_energy_j"]["load.heat"] == pytest.approx(-180000)


def test_native_lte_rejections_restore_physics_commands_and_accepted_ledger():
    runtime = build("switching_c")
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1.0))
    first = runtime.run()
    rejected = [item for item in runtime.simulation.attempts if not item[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)
    assert first["external_advances"] > first["accepted_intervals"]
    assert runtime.run() == first


def test_discarded_trial_and_controller_tick_never_commit():
    runtime = build("switching_c")
    block, control = runtime.coordinator, runtime.control
    before = runtime.simulation.audit()
    block.buffer(1)
    block.step(0, 1)
    candidate = block.pending[0]
    control.buffer(1)
    control.tick(20)
    assert control.pending is not None
    assert runtime.simulation.audit() == before
    block.revert()
    control.revert()
    assert not candidate.active
    assert control.pending is None
    assert runtime.simulation.audit() == before
    assert runtime.run() == runtime.run()


def test_non_grid_forcing_epoch_is_owned_by_pathsim():
    data = load_modular(ROOT / "switching_c.yaml").model_dump()
    data["scenario"]["inputs"][1]["time_s"] = 23.0
    data["scenario"]["max_dt_s"] = 7.0
    runtime = build(data=data)
    result = runtime.run()
    assert 23 in result["time_s"]
    assert 23 in result["transitions_s"]
    assert all(
        b[2] == 0 for b in runtime.coordinator.boundaries if 23 < b[0] <= 35
    )


def test_explicit_single_is_opt_in_and_checked_against_actual_substeps():
    data = load_modular(ROOT / "charging.yaml").model_dump()
    data["plant"]["components"]["tes"]["parameters"]["solver"] = "explicit"
    data["plant"]["execution_groups"][1]["strategy"] = "explicit-single"
    runtime = build(data=data)
    assert runtime.run()["accepted_internal_substeps"] == 12
    data["plant"]["components"]["tes"]["parameters"]["volume_m3"] = 0.00001
    data["scenario"]["max_dt_s"] = 60.0
    with pytest.raises(ValueError, match="verified single step"):
        build(data=data).run()


@pytest.mark.parametrize(
    "fault, message",
    [
        ("medium", "medium"),
        ("return", "return paths"),
        ("port", "Unknown physical port"),
        ("orientation", "orientation"),
        ("interface_id", "IDs must be unique"),
        ("state_owner", "exactly once"),
        ("adapter", "requires model"),
        ("group_strategy", "Supported groups"),
        ("controller", "sole charge pump"),
        ("initial_state", "only to the TES"),
        ("layers", "match layers"),
        ("flow", "flow bounds"),
        ("explicit", "explicit TES"),
        ("epoch", "strictly increase"),
        ("unknown_parameter", "Extra inputs"),
    ],
)
def test_unsupported_contracts_fail_before_execution(fault, message):
    data = copy.deepcopy(load_modular(ROOT / "switching_c.yaml").model_dump())
    plant = data["plant"]
    if fault == "medium":
        plant["components"]["load"]["medium"] = "other"
    elif fault == "return":
        plant["connections"].pop()
    elif fault == "port":
        plant["connections"][0]["source"] = "cold.unknown"
    elif fault == "orientation":
        link = plant["connections"][0]
        link["source"], link["target"] = link["target"], link["source"]
    elif fault == "interface_id":
        plant["connections"][0]["id"] = plant["connections"][1]["id"]
    elif fault == "state_owner":
        plant["execution_groups"][0]["members"].append("tes")
    elif fault == "adapter":
        plant["components"]["tes"].update(
            model="thermal_junction", kind="junction", parameters={}
        )
    elif fault == "group_strategy":
        plant["execution_groups"][0]["strategy"] = "iterative"
    elif fault == "controller":
        data["controls"]["pump"] = "load"
    elif fault == "initial_state":
        data["scenario"]["initial_state"]["collector"] = {
            "temperatures_k": [303.15, 303.15]
        }
    elif fault == "layers":
        plant["components"]["tes"]["parameters"]["layers"] = 10
    elif fault == "flow":
        data["controls"]["solar"]["maximum_flow_kg_per_s"] = 10.0
    elif fault == "explicit":
        plant["execution_groups"][1]["strategy"] = "explicit-single"
    elif fault == "epoch":
        data["scenario"]["inputs"][1]["time_s"] = 0.0
    elif fault == "unknown_parameter":
        plant["components"]["collector"]["parameters"]["python_callback"] = (
            "eval"
        )
    with pytest.raises(ValueError, match=message):
        Configuration.model_validate(data)


def test_duplicate_yaml_ids_and_unknown_controller_fields_are_rejected(
    tmp_path,
):
    path = tmp_path / "duplicate.yaml"
    path.write_text("components:\n  pump: {}\n  pump: {}\n")
    with pytest.raises(ValueError, match="Duplicate YAML key"):
        read_yaml(path)
    from enersyslab.modular_config import Controls

    controls = yaml.safe_load((ROOT / "controls_c.yaml").read_text())
    controls["solar"]["callback"] = "anything"
    with pytest.raises(ValueError, match="Unknown solar"):
        Controls.model_validate(controls)


def test_cli_validates_and_exports_common_boundary_units(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    assert main(["validate-modular", str(ROOT / "extended_c.yaml")]) == 0
    assert (
        main(
            [
                "simulate-modular",
                str(ROOT / "charging.yaml"),
                "--output",
                str(tmp_path),
            ]
        )
        == 0
    )
    result = json.loads((tmp_path / "modular_result.json").read_text())
    assert result["upper_temperature_deg_c"][0] == pytest.approx(60)
    assert "balance_residual_kwh" in result
    assert result["component_energy"]["collector.heat"]["energy_kwh"] > 0
    assert result["component_energy"]["collector.heat"]["energy_kwh"] < 1

    snapshot = json.loads(
        (tmp_path / "modular_configuration.json").read_text()
    )
    assert Configuration.model_validate(snapshot) == load_modular(
        ROOT / "charging.yaml"
    )
