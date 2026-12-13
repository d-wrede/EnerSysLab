"""Conservative simplified storage coupling and native acceptance lifecycle."""

from pathlib import Path

import numpy as np
import pytest
from pathsim.blocks import ODE

from enersyslab.analytic_buffer import AnalyticBuffer, BufferBoundary
from enersyslab.models import MixedWaterTank
from enersyslab.modular_config import (
    ModularConfiguration,
    load_modular,
)
from enersyslab.modular_runtime import build_modular

ENTRY = Path(__file__).parents[1] / "examples/modular_routing/scenario.yaml"


def configuration(strategy="iterative", mixed=True):
    data = load_modular(ENTRY).model_dump()
    group = data["plant"]["execution_groups"][-1]
    group.update(strategy=strategy, nonlinear_solver="production")
    scenario = data["scenario"]
    scenario["duration_s"] = 150
    scenario["inputs"]["thermal"] = scenario["inputs"]["thermal"][:1]
    scenario["inputs"]["thermal"][0].update(
        irradiance_w_per_m2=800, heat_demand_w=30000
    )
    if mixed:
        buffer = data["plant"]["components"]["buffer"]
        buffer["model"] = "mixed_water_tank"
        buffer["parameters"] = {"volume_m3": 15, "ua_w_per_k": 15}
        scenario["initial_state"]["buffer"] = {"temperature_k": 323.15}
    return ModularConfiguration.model_validate(data)


@pytest.mark.parametrize("ua", [0, 15, 1e-8])
@pytest.mark.parametrize("power", [-100000, 0, 200000])
def test_analytical_heat_and_loss_are_independently_conservative(ua, power):
    tank = MixedWaterTank(15, 1000, 4180, ua)
    buffer = AnalyticBuffer(tank, 323.15)
    boundary = BufferBoundary(max(power, 0), max(-power, 0), 293.15)
    before = buffer.fingerprint()
    candidate = buffer.trial(75, boundary)
    assert buffer.fingerprint() == before
    expected = tank.constant_power_temperature(75, 323.15, power, 293.15)
    assert candidate.endpoint_observations_k == pytest.approx((expected,) * 2)
    initial_energy = buffer.model.get_stored_energy(buffer.state)
    buffer.commit(candidate)
    delta = buffer.model.get_stored_energy(buffer.state) - initial_energy
    assert delta + buffer.loss_j == pytest.approx(power * 75, abs=1e-5)
    with pytest.raises(ValueError, match="stale"):
        buffer.commit(candidate)
    buffer.reset()
    assert buffer.observe() == (323.15, 323.15)


@pytest.mark.parametrize("mixed", [False, True])
def test_production_and_hybr_agree_with_original_energy_gates(mixed):
    config = configuration(mixed=mixed)
    direct = build_modular(config).run()["assemblies"]["thermal"]
    data = config.model_dump()
    data["plant"]["execution_groups"][-1]["nonlinear_solver"] = "hybr"
    reference = build_modular(ModularConfiguration.model_validate(data)).run()[
        "assemblies"
    ]["thermal"]
    for key, energy in direct["energies_j"].items():
        assert energy == pytest.approx(reference["energies_j"][key], abs=1e-3)
    assert direct["evaluations"] < reference["evaluations"]
    assert direct["routing_evaluations"] < 2 * direct["evaluations"] + 2


def test_explicit_transient_soil_once_per_interval_and_same_physics():
    runtime = build_modular(configuration("explicit"))
    result = runtime.run()["assemblies"]["thermal"]
    block = runtime.assemblies["thermal"].view.coordinator
    assert block.external.members[0].advances == result["accepted_intervals"]
    assert result["storages"]["ptes"]["ground_transfer_energy_j"] > 0
    assert result["interface_absolute_j"] < 1e-3
    reference = build_modular(configuration()).run()["assemblies"]["thermal"]
    for key, energy in result["energies_j"].items():
        assert energy == pytest.approx(reference["energies_j"][key], abs=1e-3)
    again = runtime.run()["assemblies"]["thermal"]
    assert result == again


def test_explicit_never_hides_different_internal_withdrawal_means(monkeypatch):
    runtime = build_modular(configuration("explicit"))
    block = runtime.assemblies["thermal"].view.coordinator
    member = block.external.members[0]
    trial = member.trial

    def changed(*args, **kwargs):
        candidate = trial(*args, **kwargs)
        candidate.withdrawal_means_k = tuple(
            t + 0.1 for t in candidate.withdrawal_means_k
        )
        return candidate

    monkeypatch.setattr(member, "trial", changed)
    before = block.fingerprint()
    block.buffer(75)
    with pytest.raises(ValueError, match="Explicit interface"):
        block.step(0, 75)
    assert block.fingerprint() == before


def test_mixed_buffer_failure_cannot_partially_commit_soil_or_boilers(
    monkeypatch,
):
    runtime = build_modular(configuration("explicit"))
    block = runtime.assemblies["thermal"].view.coordinator
    before = block.fingerprint()
    block.buffer(75)
    block.step(0, 75)

    def fail(_):
        raise ValueError("buffer validation failed")

    monkeypatch.setattr(block.external.members[1], "prepare_commit", fail)
    barrier = runtime.simulation.blocks[0]
    with pytest.raises(ValueError, match="buffer validation"):
        barrier.sample(75, 75)
    assert block.pending is None
    assert block.fingerprint() == before


def test_native_rejections_keep_complete_mixed_and_soil_state():
    runtime = build_modular(configuration("explicit"))
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1))
    result = runtime.run()
    rejected = [a for a in runtime.simulation.attempts if not a[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)
    assert result["passed"]


def test_yaml_mixed_export_and_restart(tmp_path):
    import yaml

    runtime = build_modular(configuration("explicit"))
    runtime.export(tmp_path)
    saved = yaml.safe_load((tmp_path / "restart_state.yaml").read_text())
    assert "temperature_deg_c" in saved["initial_state"]["buffer"]
    # Exercise the public YAML entry and scalar restart validation.
    data = runtime.config.model_dump()
    entry = dict(
        modular_version="plant-1",
        plant="plant.yaml",
        controls="controls.yaml",
        scenario=data["scenario"],
    )
    for name in ("plant", "controls"):
        (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(data[name]))
    (tmp_path / "scenario.yaml").write_text(yaml.safe_dump(entry))
    restarted = load_modular(
        tmp_path / "scenario.yaml", initial_state_from=tmp_path
    )
    assert restarted.scenario.initial_state["buffer"].temperature_k == (
        pytest.approx(
            runtime.assemblies["thermal"]
            .view.coordinator.external.members[1]
            .observe()[0]
        )
    )
    assert build_modular(restarted).run()["passed"]
    assert np.isfinite(saved["initial_state"]["buffer"]["temperature_deg_c"])


@pytest.mark.parametrize("corruption", ["time", "mass", "enthalpy", "loss"])
def test_analytic_candidate_validation_is_independent(corruption):
    from dataclasses import replace

    buffer = AnalyticBuffer(MixedWaterTank(15, 1000, 4180, 15), 323.15)
    candidate = buffer.trial(75, BufferBoundary(100000, 30000, 293.15))
    before = buffer.fingerprint()
    if corruption == "time":
        candidate.result.state = replace(
            candidate.result.state, time=float("nan")
        )
    elif corruption == "mass":
        candidate.exchange = replace(candidate.exchange, mass_kg=(1, -1))
    elif corruption == "enthalpy":
        # Zero net tampering must still fail each independent exchanger gate.
        a, b = candidate.exchange.enthalpy_j
        candidate.exchange = replace(
            candidate.exchange, enthalpy_j=(a + 1000, b - 1000)
        )
    else:
        candidate.exchange = replace(candidate.exchange, loss_j=0)
    with pytest.raises(ValueError):
        buffer.prepare_commit(candidate)
    assert buffer.fingerprint() == before
