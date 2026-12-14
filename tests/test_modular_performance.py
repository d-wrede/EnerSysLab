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


@pytest.mark.parametrize("irradiance", [0, 800])
@pytest.mark.parametrize("strategy", ["explicit", "iterative"])
def test_bounded_work_transient_soil_and_same_physics(strategy, irradiance):
    from enersyslab.numerical_comparison import (
        override_settings,
        work_counters,
    )

    config = override_settings(
        configuration(strategy),
        {
            (
                "scenario",
                "inputs",
                "thermal",
                0,
                "irradiance_w_per_m2",
            ): irradiance,
        },
    )
    runtime = build_modular(config)
    result = runtime.run()["assemblies"]["thermal"]
    block = runtime.assemblies["thermal"].view.coordinator
    assert block.external.members[0].advances == result["accepted_intervals"]
    assert result["storages"]["ptes"]["ground_transfer_energy_j"] > 0
    assert result["interface_absolute_j"] < 1e-3
    work = work_counters(runtime)["thermal"]
    intervals = result["accepted_intervals"]
    assert work["solver_calls"] == intervals
    assert work["residual_evaluations"] <= 3 * intervals
    assert work["convergence_checks"] <= 2 * intervals
    # These upwind fixtures already converge by direct substitution.
    assert work["newton_updates"] == work["jacobian_evaluations"] == 0
    assert work["storage_copies"] == intervals
    assert work["storage_advances"] == 2 * intervals
    assert work["internal_substeps"] == intervals
    assert work["routing_evaluations"] <= 3 * intervals
    inner = work["nested_solvers"]
    assert inner["network_evaluations"] <= 4 * intervals
    assert inner["solar_calls"] <= 100 * intervals
    assert inner["solar_evaluations"] <= 100 * intervals
    for counter in (
        "failed_attempts",
        "convergence_failures",
        "active_set_retries",
    ):
        assert work[counter] == 0
    reference_config = override_settings(
        config,
        {
            ("plant", "execution_groups", -1, "strategy"): "iterative",
        },
    )
    reference = build_modular(reference_config).run()["assemblies"]["thermal"]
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


@pytest.mark.parametrize(
    ("profile", "step"),
    [("detailed", 75), ("engineering", 300), ("screening", 900)],
)
def test_profiles_resolve_steps_preserve_physics_and_roundtrip(profile, step):
    original = configuration("explicit")
    data = original.model_dump()
    data["scenario"].pop("max_dt_s")
    data["scenario"].update(numerical_profile=profile, duration_s=1800)
    config = ModularConfiguration.model_validate(data)
    assert config.scenario.max_dt_s == step
    assert config.plant == original.plant
    assert config.controls == original.controls
    assert ModularConfiguration.model_validate(config.model_dump()) == config
    runtime = build_modular(config)
    result = runtime.run()
    assert result["passed"]
    assert result["accepted_intervals"] == 1800 / step
    assert result["numerical_settings"]["max_dt_s"] == step
    assert (
        result["numerical_settings"]["approximate_interface_budget"] is False
    )
    block = runtime.assemblies["thermal"].view.coordinator
    assert all(r["dt_s"] == step for r in block.rows)
    assert block.external.members[0].advances == len(block.rows)


def test_profile_override_and_early_stability_validation():
    data = configuration("explicit").model_dump()
    data["scenario"].update(numerical_profile="screening", max_dt_s=125)
    config = ModularConfiguration.model_validate(data)
    assert config.scenario.max_dt_s == 125
    data["scenario"]["max_dt_s"] = 1e9
    with pytest.raises(ValueError, match="stable explicit TES"):
        ModularConfiguration.model_validate(data)
    data["scenario"]["max_dt_s"] = 75
    data["scenario"]["numerical_profile"] = "fastest"
    with pytest.raises(ValueError, match="numerical_profile"):
        ModularConfiguration.model_validate(data)


def test_profile_manifest_revalidates_and_records_effective_override(tmp_path):
    import json

    data = configuration("explicit").model_dump()
    data["scenario"].update(numerical_profile="screening", max_dt_s=100)
    runtime = build_modular(ModularConfiguration.model_validate(data))
    runtime.export(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["numerical_settings"]["max_dt_s"] == 100
    assert manifest["numerical_settings"]["profile"] == "screening"
    assert manifest["numerical_settings"]["conservation_relative"] == 1e-8
    saved = json.loads((tmp_path / "modular_configuration.json").read_text())
    assert ModularConfiguration.model_validate(saved) == runtime.config


def test_profile_keeps_stratified_buffer_and_iterative_strategy():
    original = configuration(mixed=False)
    data = original.model_dump()
    data["scenario"].pop("max_dt_s")
    data["scenario"]["numerical_profile"] = "screening"
    config = ModularConfiguration.model_validate(data)
    assert config.plant == original.plant
    assert config.plant.components["buffer"].model == "stratified_water_1d"
    assert config.plant.execution_groups[-1].strategy == "iterative"


def test_short_profile_comparison_uses_configured_plant(tmp_path, capsys):
    import json
    import runpy
    from types import SimpleNamespace

    import yaml

    config = configuration("explicit")
    for name in ("plant", "controls"):
        (tmp_path / f"{name}.yaml").write_text(
            yaml.safe_dump(getattr(config, name).model_dump())
        )
    entry = tmp_path / "scenario.yaml"
    entry.write_text(
        yaml.safe_dump(
            dict(
                modular_version="plant-1",
                plant="plant.yaml",
                controls="controls.yaml",
                scenario=config.scenario.model_dump(),
            )
        )
    )
    script = runpy.run_path(
        str(Path(__file__).parents[1] / "scripts/benchmark_modular_seasons.py")
    )
    script["compare_profiles"](
        SimpleNamespace(
            modular_scenario=entry,
            duration_s=150,
            output=tmp_path / "comparison",
            reference_profile="detailed",
            candidate_profile="screening",
        )
    )
    result = json.loads(
        (tmp_path / "comparison/profile_comparison.json").read_text()
    )
    assert result["differences"]["thermal"]["demand"]["absolute_j"] == 0
    for profile in ("detailed", "screening"):
        saved = json.loads(
            (
                tmp_path
                / "comparison"
                / profile
                / "modular_configuration.json"
            ).read_text()
        )
        assert ModularConfiguration.model_validate(saved).plant == config.plant
    capsys.readouterr()


@pytest.mark.parametrize("duration", [150, 1050])
def test_coarse_profile_respects_short_run_end_and_remainder(duration):
    data = configuration("explicit").model_dump()
    data["scenario"].pop("max_dt_s")
    data["scenario"].update(numerical_profile="screening", duration_s=duration)
    runtime = build_modular(ModularConfiguration.model_validate(data))
    result = runtime.run()["assemblies"]["thermal"]
    assert result["duration_s"] == duration
    assert sum(r["dt_s"] for r in result["intervals"]) == duration
    assert result["energies_j"]["demand"] == pytest.approx(30000 * duration)
    assert result["intervals"][-1]["dt_s"] == 150


@pytest.mark.parametrize("strategy", ["iterative", "explicit"])
def test_valid_candidate_reused_through_step_and_acceptance(
    strategy, monkeypatch
):
    from enersyslab.numerical_comparison import work_counters

    runtime = build_modular(configuration(strategy))
    block = runtime.assemblies["thermal"].view.coordinator
    block.buffer(75)
    before = block.fingerprint()
    block.step(0, 75)
    pending = block.pending
    work = work_counters(runtime)
    assert block.fingerprint() == before

    def redundant_trial(*args, **kwargs):
        pytest.fail("A valid candidate must not be integrated again")

    monkeypatch.setattr(block.external, "trial", redundant_trial)
    block.step(0, 75)
    assert block.pending is pending
    runtime.simulation.blocks[0].sample(75, 75)
    assert work_counters(runtime) == work
    assert len(block.rows) == 1
    assert block.fingerprint() != before
