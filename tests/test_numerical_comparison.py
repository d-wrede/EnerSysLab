"""Numerical comparisons, provenance and physical safeguards."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from enersyslab.modular_config import load_modular
from enersyslab.numerical_comparison import (
    compare_channels,
    compare_histories,
    override_settings,
    run_comparison,
)
from enersyslab.numerical_options import RoutedNumerics
from tests.test_modular_performance import configuration


def test_channel_comparison_handles_zero_missing_and_arbitrary_ids():
    report = compare_channels(
        {"custom_tank": {"energy_j": 0, "temperature_k": 300}, "missing": 4},
        {"custom_tank": {"energy_j": 3, "temperature_k": 301}, "new": 2},
    )
    assert report["channels"]["custom_tank.energy_j"] == {
        "difference": 3,
        "absolute": 3,
        "relative": None,
    }
    assert (
        report["channels"]["custom_tank.temperature_k"]["relative"] == 1 / 300
    )
    assert report["missing_in_candidate"] == ["missing"]
    assert report["missing_in_reference"] == ["new"]


def test_interval_means_are_not_interpolated_across_changed_steps():
    a = [
        dict(time_s=75, dt_s=75, temperature_k=300),
        dict(time_s=150, dt_s=75, temperature_k=301),
    ]
    b = [dict(time_s=150, dt_s=150, temperature_k=302)]
    report = compare_histories(a, b)
    assert report["comparable_intervals"] == 0
    assert not report["complete"]
    assert report["max_absolute"] == {}
    same = compare_histories(a, a)
    assert same["complete"]
    assert same["max_absolute"]["temperature_k"] == 0


@pytest.mark.parametrize("value", [-1, 0, float("nan"), float("inf")])
def test_numerical_requirements_validate_finite_positive_values(value):
    with pytest.raises(ValidationError):
        RoutedNumerics(network_power_tolerance_w=value)
    with pytest.raises(ValidationError):
        RoutedNumerics(solar_mass_flow_tolerance_kg_per_s=value)
    if value != 0:
        with pytest.raises(ValidationError):
            RoutedNumerics(interface_power_budget_w=value)


def test_override_isolated_validated_and_roundtrippable():
    base = configuration("explicit")
    key = ("scenario", "routed_numerics", "network_power_tolerance_w")
    candidate = override_settings(base, {key: 0.1})
    assert candidate.scenario.routed_numerics.network_power_tolerance_w == 0.1
    assert base.scenario.routed_numerics.network_power_tolerance_w == 1e-6
    assert type(base).model_validate(candidate.model_dump()) == candidate
    assert base.plant == candidate.plant
    with pytest.raises(ValidationError):
        override_settings(base, {key: -1})
    with pytest.raises(KeyError):
        override_settings(base, {("scenario", "unknown"): 2})


def test_study_retains_work_checks_and_unavailable_channels(tmp_path):
    base = configuration("explicit")
    output = tmp_path / "comparison.json"
    report = run_comparison(
        base,
        {
            "same": {},
            "moderate": {
                (
                    "scenario",
                    "routed_numerics",
                    "network_power_tolerance_w",
                ): 0.1,
            },
        },
        repetitions=2,
        output=output,
    )
    assert output.exists()
    assert report["identity"]["duration_s"] == 150
    assert report["differences"]["same"]["histories"]["thermal"]["complete"]
    assert (
        report["differences"]["same"]["summary"]["channels"][
            "thermal.energies_j.solar"
        ]["absolute"]
        == 0
    )
    run = report["runs"]["moderate"]
    assert len(run["simulation_s"]) == 2
    assert run["passed"]
    assert run["work"]["thermal"]["solver_calls"] == 2
    assert run["work"]["thermal"]["storage_advances"] == 4
    assert run["work"]["thermal"]["nested_solvers"]["network_calls"] > 0
    assert run["numerical_settings"]["approximate_interface_budget"] is False


def test_approximation_budget_cannot_accept_corrupted_storage(monkeypatch):
    from dataclasses import replace

    from enersyslab.modular_runtime import build_modular

    base = override_settings(
        configuration("explicit"),
        {
            ("scenario", "routed_numerics", "interface_power_budget_w"): 1e9,
        },
    )
    runtime = build_modular(base)
    buffer = runtime.assemblies["thermal"].view.coordinator.external.members[1]
    trial = buffer.trial

    def corrupt(*args, **kwargs):
        candidate = trial(*args, **kwargs)
        candidate.exchange = replace(candidate.exchange, mass_kg=(1, -1))
        return candidate

    monkeypatch.setattr(buffer, "trial", corrupt)
    with pytest.raises(ValueError, match="mass"):
        runtime.run()
    assert buffer.state.time == 0


def test_yaml_entry_resolves_numerics_without_changing_defaults():
    path = Path(__file__).parents[1] / "examples/modular_routing/scenario.yaml"
    config = load_modular(path)
    assert config.scenario.routed_numerics == RoutedNumerics()


def test_heterogeneous_plant_reports_actual_histories_and_missing_work():
    entry = Path(__file__).parents[1] / "examples/modular_plant/scenario.yaml"
    report = run_comparison(load_modular(entry), {"same": {}})
    reference = report["runs"]["reference"]
    assert reference["passed"]
    assert reference["work"]["supply"]["solver_calls"] is None
    assert reference["work"]["solar"]["jacobian_evaluations"] is None
    assert reference["work"]["solar"]["newton_updates"] is None
    assert not reference["observations"]["solar"]["available"]
    assert not reference["observations"]["supply"]["available"]
    histories = report["differences"]["same"]["histories"]
    assert histories["solar"]["complete"]
    assert histories["solar"]["max_absolute"]["upper_temperature_k"] == 0
    assert histories["supply"]["complete"]


def test_failed_reference_remains_a_reported_failure(monkeypatch):
    from enersyslab.experiments.interval_pathsim import IntervalCoordinator

    def fail(*args, **kwargs):
        raise ValueError("Injected convergence failure")

    monkeypatch.setattr(IntervalCoordinator, "step", fail)
    report = run_comparison(configuration(), {"same": {}})
    assert not report["runs"]["reference"]["passed"]
    assert report["runs"]["reference"]["checks"] == {"runtime": False}
    assert "convergence failure" in report["runs"]["reference"]["failure"]
    assert not report["differences"]["same"]["comparable"]


def test_interface_budget_preserves_atomic_rejection_and_resets_counters():
    from pathsim.blocks import ODE

    from enersyslab.modular_runtime import build_modular

    base = override_settings(
        configuration("explicit"),
        {
            ("scenario", "routed_numerics", "interface_power_budget_w"): 10,
            ("plant", "execution_groups", -1, "temperature_tolerance_k"): 1e-4,
        },
    )
    runtime = build_modular(base)
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1))
    result = runtime.run()
    attempts = [a for a in runtime.simulation.attempts if not a[0]]
    assert attempts
    assert all(before == after for _, before, after in attempts)
    assert result["passed"]
    block = runtime.assemblies["thermal"].view.coordinator
    calls = block.solver_calls
    again = runtime.run()
    assert again == result
    assert block.solver_calls == calls
    assert block.interface_power_budget_w == 10


def test_portable_yaml_and_manifest_preserve_explicit_error_budget(tmp_path):
    import json

    from enersyslab.modular_config import PlantScenario
    from enersyslab.modular_runtime import build_modular
    from enersyslab.units import convert_document

    config = override_settings(
        configuration("explicit"),
        {
            ("scenario", "routed_numerics", "network_power_tolerance_w"): 0.1,
            ("scenario", "routed_numerics", "interface_power_budget_w"): 10,
        },
    )
    portable = convert_document(config.scenario.model_dump(exclude_none=True))
    portable["schema_version"] = "0.2"
    assert portable["routed_numerics"]["network_power_tolerance_kw"] == 0.0001
    assert PlantScenario.model_validate(portable) == config.scenario
    invalid = dict(portable)
    invalid["routed_numerics"] = dict(network_power_tolerance_w=0.1)
    with pytest.raises(ValidationError):
        PlantScenario.model_validate(invalid)
    runtime = build_modular(config)
    runtime.export(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert (
        manifest["scenario"]["routed_numerics"] == portable["routed_numerics"]
    )
    assert runtime.numerical_settings()["routed_numerics_applies_to"] == [
        "thermal"
    ]


def test_relaxed_network_criterion_passes_its_matching_station_law_gate():
    from enersyslab.modular_runtime import build_modular
    from tests.test_modular_routing import configured

    base = override_settings(
        configured(cold=True, demand=260000, duration=1200),
        {
            ("scenario", "routed_numerics", "network_power_tolerance_w"): 0.1,
        },
    )
    runtime = build_modular(base)
    result = runtime.run()
    block = runtime.assemblies["thermal"].view.coordinator
    work = block.assembly.supervisor.work
    assert result["passed"]
    assert work["network_iterations"] > 0
    assert 1e-5 < work["network_max_residual_w"] <= 0.1
    assert all(
        abs(gate["residual_j"]) <= gate["tolerance_j"]
        for gate in result["assemblies"]["thermal"]["balances"].values()
    )


@pytest.mark.parametrize("budget", [0, 1])
@pytest.mark.parametrize("cancelling", [False, True])
def test_interface_budget_is_bounded_and_never_corrects_storage_energy(
    budget,
    cancelling,
):
    from enersyslab.analytic_buffer import AnalyticBuffer, BufferBoundary
    from enersyslab.experiments.interval_contract import AssemblyEvaluation
    from enersyslab.experiments.interval_pathsim import IntervalCoordinator
    from enersyslab.models import MixedWaterTank

    external = AnalyticBuffer(MixedWaterTank(15, 1000, 4180, 0), 323.15)

    def assembly(guess, withdrawal):
        # Inject a known approximate interface claim. The actual store still
        # receives exactly 1000 W and validates its own invariant unchanged.
        claims = (1001, -1) if cancelling else (1001,)
        errors = (-1, 1) if cancelling else (-1,)
        return AssemblyEvaluation(
            BufferBoundary(1000, 0, 293.15),
            tuple(guess),
            claims,
            errors,
            member_powers_w=(sum(claims),),
        )

    block = IntervalCoordinator(
        external,
        assembly,
        "iterative",
        nonlinear_solver="production",
    )
    block.interface_power_budget_w = budget
    before = external.fingerprint()
    initial = external.model.get_stored_energy(external.state)
    block.buffer(75)
    if budget == 0:
        gate = "Circuit" if cancelling else "Member"
        with pytest.raises(ValueError, match=f"{gate} interface conservation"):
            block.step(0, 75)
        assert external.fingerprint() == before
    else:
        block.step(0, 75)
        assert external.fingerprint() == before
        block.sample(75, 75)
        assert external.model.get_stored_energy(external.state) - initial == (
            pytest.approx(75000, abs=1e-5)
        )
        assert block.interface_signed_j == (0 if cancelling else -75)
        assert sum(block.circuit_interface_absolute_j) == (
            150 if cancelling else 75
        )


def test_switch_counts_use_initial_modes_and_keep_role_names_distinct():
    from types import SimpleNamespace

    from enersyslab.numerical_comparison import routed_observations

    # A configured boiler may have the same ID as a routing flag, and may
    # already be running. Neither condition is a state transition.
    block = SimpleNamespace(
        assembly=SimpleNamespace(
            layout=SimpleNamespace(boilers=["solar_charge"], stores=[]),
            controls=SimpleNamespace(
                routing=SimpleNamespace(maximum_temperature_k=363.15)
            ),
        ),
        interface_signed_j=0,
        circuit_interface_absolute_j=[],
    )
    part = SimpleNamespace(
        view=SimpleNamespace(
            coordinator=block,
            config=SimpleNamespace(
                scenario=SimpleNamespace(
                    initial_state={
                        "solar_charge": SimpleNamespace(mode=2),
                    }
                )
            ),
        )
    )
    row = dict(
        dt_s=75,
        routing_state={"solar_charge": False},
        boilers={"solar_charge": {"mode": 2}},
        network=dict(mass_flow_kg_per_s=0, supply_deficit_temperature_k=0),
    )
    observations = routed_observations(part, {"intervals": [row]})
    assert observations["switching_counts"] == {
        "routing.solar_charge": 0,
        "boilers.solar_charge": 0,
    }
