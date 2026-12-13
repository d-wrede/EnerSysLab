"""Independent storage paths, held weather and transactional ground ledgers."""

import runpy
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from enersyslab.experiments.interval_contract import HeldBoundary
from enersyslab.experiments.native_pathsim import WATER
from enersyslab.experiments.storage_interfaces import (
    IndependentStorageAssembly,
    StorageEnvironment,
    StorageStreams,
)
from enersyslab.junctions import ThermalJunction
from enersyslab.weather import WeatherHour, WeatherProvider

ROOT = Path(__file__).parents[1]


def reference():
    pytest.importorskip("thermal_energy_storage_model")
    return runpy.run_path(
        str(ROOT / "examples/modular_storage/independent.py")
    )


def test_independent_paths_and_weather_native_reference():
    api = reference()
    simulation, block = api["build"]()
    members = block.external.members
    initial = [m.model.get_stored_energy(m.state) for m in members]
    simulation.run(50)
    assert len(block.history) == 10
    assert [row["net_flows"] for row in block.history[::2]] == [
        (0.3, 0),
        (0, 0.2),
        (0.3, -0.1),
        (-0.19999999999999998, 0.2),
        (0, 0),
    ]
    energies = [row["member_port_j"] for row in block.history]
    assert energies[0][0] > 0 and energies[0][1] == 0
    assert energies[2][0] == 0 and energies[2][1] > 0
    assert energies[4][0] > 0 and energies[4][1] < 0
    assert energies[6][0] < 0 and energies[6][1] > 0
    assert energies[8] == [0, 0]
    for row in block.history:
        for port, circuits in zip(
            row["member_port_j"], row["circuit_energy_j"], strict=True
        ):
            assert port == pytest.approx(sum(circuits), abs=1e-5)
    assert block.history[8]["circuit_energy_j"][0][0] > 0
    assert sum(block.history[8]["circuit_energy_j"][0]) == 0
    # The small buffer requires internal substeps and has genuine outlet means.
    assert sum(row[2] for row in block.accepted) > 20
    assert any(
        max(abs(np.asarray(r["endpoint_k"]) - r["withdrawal_k"])) > 1e-4
        for r in block.history
    )
    for i, member in enumerate(members):
        delta = member.model.get_stored_energy(member.state) - initial[i]
        assert abs(delta - member.energy_j + member.loss_j) < 1e-5
        assert member.energy_j == pytest.approx(sum(e[i] for e in energies))
    assert block.interface_absolute_j < 1e-5
    assert max(block.circuit_interface_absolute_j) < 1e-5
    ptes = members[0]
    air, transfer, stored, far, *_ = ptes.model.config.loss_model.observations(
        ptes.state.loss_state, ptes.loss_j
    )
    assert abs(ptes.loss_j - air - stored - far) < 1e-5
    assert transfer > 0 and stored > 0 and far > 0
    assert block.history[0]["ambient_k"][0] < block.history[-1]["ambient_k"][0]
    for row in block.history:
        assert row["ambient_k"] == tuple(
            env.at(row["time_s"] - row["dt_s"]) for env in block.environments
        )
    assert ptes.model.config.loss_model.T_far == 10
    # Held inputs do not mutate the configured loss object's original air.
    assert ptes.model.config.loss_model.T_ambient_lid == 20
    first = block.history.copy()
    simulation.run(50, reset=True)
    assert block.history == first


def test_weather_uses_existing_interpolation_offset_and_coverage():
    weather = WeatherProvider(
        (
            WeatherHour(0, 3600, 1800, 270, 0, 0),
            WeatherHour(3600, 7200, 5400, 290, 0, 0),
        )
    )
    env = StorageEnvironment(weather=weather, weather_offset_s=1800)
    assert env.at(0) == 270
    assert env.at(1800) == 280
    assert env.at(3600) == 290
    with pytest.raises(ValueError, match="coverage"):
        env.at(5400)
    assert StorageEnvironment(285).at(5400) == 285


def test_discarded_weather_candidate_replays_and_new_attempt_can_change_air():
    from_api = reference()
    member = from_api["models"]()[0]
    before = member.fingerprint()
    cold = HeldBoundary(0.1, 350, 270)
    candidate = member.trial(5, cold)
    assert member.fingerprint() == before
    member.discard(candidate)
    assert member.fingerprint() == before
    replay = member.trial(5, cold)
    np.testing.assert_array_equal(
        candidate.result.state.temperatures, replay.result.state.temperatures
    )
    np.testing.assert_array_equal(
        candidate.result.state.loss_state, replay.result.state.loss_state
    )
    assert candidate.exchange == replay.exchange
    warm = member.trial(5, replace(cold, ambient_temperature_k=310))
    assert warm.exchange.loss_j < replay.exchange.loss_j
    assert member.fingerprint() == before
    member.commit(replay)
    with pytest.raises(ValueError, match="stale"):
        member.commit(warm)
    assert member.state.time == 5


def test_native_lte_rejections_hold_all_committed_states():
    simulation, block = reference()["build"](reject=True)
    simulation.run(10)
    rejected = [item for item in simulation.attempts if not item[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)
    assert block.external.members[0].state.time == 10


@pytest.mark.parametrize("strategy", ["iterative", "explicit-single"])
def test_physical_enthalpies_and_equal_flow_bypass(strategy):
    reference()
    from enersyslab.experiments.external_interval import Design, ExternalTES
    from enersyslab.experiments.interval_group import IntervalGroup
    from enersyslab.experiments.interval_pathsim import IntervalCoordinator

    streams = (
        StorageStreams(0.2, 350, 0.1, 290),
        StorageStreams(2, 360, 2, 280),
    )
    group = IntervalGroup([ExternalTES(Design()), ExternalTES(Design())])
    assembly = IndependentStorageAssembly(
        (ThermalJunction("water", WATER),) * 2, streams, (280, 300)
    )
    block = IntervalCoordinator(group, assembly, strategy)
    block.buffer(0.1)
    block.step(0, 0.1)
    candidate = block.pending[0]
    first, second = candidate.members
    assert second.exchange.mass_kg == (0, 0)
    assert second.exchange.enthalpy_j == (0, 0)
    cp = WATER.specific_heat_j_per_kg_k
    assert first.exchange.enthalpy_j == pytest.approx(
        (0.01 * cp * 350, -0.01 * cp * first.withdrawal_means_k[1])
    )
    bypass = streams[1].evaluate(
        assembly.junctions[1], second.withdrawal_means_k
    )
    assert bypass.charge_power_w == bypass.discharge_power_w == 2 * cp * 80
    block.sample(0.1, 0.1)
    assert block.interface_absolute_j < 1e-5
    assert candidate.boundary.ambient_temperature_k == (280, 300)


def test_member_gate_prevents_opposing_storage_errors_from_cancelling():
    api = reference()
    simulation, block = api["build"]()
    before = simulation.audit()
    block.buffer(5)
    correct = block.assembly

    def broken(interface, withdrawal):
        evaluation = correct(interface, withdrawal)
        a, b = evaluation.member_powers_w
        return replace(evaluation, member_powers_w=(a + 10, b - 10))

    block.assembly = broken
    with pytest.raises(ValueError, match="Member interface"):
        block.step(0, 5)
    assert simulation.audit() == before
    assert block.pending is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("charge_mass_flow_kg_per_s", -1),
        ("discharge_mass_flow_kg_per_s", np.nan),
        ("charge_inlet_temperature_k", 0),
    ],
)
def test_invalid_streams_fail_before_advancement(field, value):
    with pytest.raises(ValueError):
        replace(StorageStreams(0, 350, 0, 290), **{field: value})


@pytest.mark.parametrize("ambient", [0, -1, np.inf, np.nan])
def test_invalid_held_air_rejected(ambient):
    with pytest.raises(ValueError):
        HeldBoundary(0, 300, ambient)


def test_ground_strategy_limits_also_apply_to_python_assemblies():
    api = reference()
    from enersyslab.experiments.external_interval import ExternalTES

    member = api["models"]()[0]
    with pytest.raises(ValueError, match="requires explicit TES"):
        ExternalTES(replace(member.design, solver="implicit"))
    with pytest.raises(ValueError, match="verified single step"):
        member.trial(1, HeldBoundary(0, 300, 280), explicit_single=True)


@pytest.mark.parametrize("loss", ["constant_ambient", "surface_ambient"])
def test_held_air_reuses_existing_loss_physics_without_configuration_mutation(
    loss,
):
    api = reference()
    from enersyslab.experiments.external_interval import ExternalTES

    original = api["models"]()[1].design
    parameters = dict(original.parameters, loss_model=loss)
    if loss == "surface_ambient":
        parameters.update(
            u_lid_w_per_m2_k=1,
            u_side_w_per_m2_k=1,
            u_floor_w_per_m2_k=1,
        )
    member = ExternalTES(replace(original, parameters=parameters))
    before = member.fingerprint()
    legacy = member.trial(1, HeldBoundary(0, 300))
    same = member.trial(
        1, HeldBoundary(0, 300, original.ambient_temperature_k)
    )
    assert legacy.exchange == same.exchange
    colder = member.trial(1, HeldBoundary(0, 300, 270))
    warmer = member.trial(1, HeldBoundary(0, 300, 310))
    assert (
        colder.exchange.loss_j
        > legacy.exchange.loss_j
        > warmer.exchange.loss_j
    )
    assert member.fingerprint() == before
    member.commit(colder)
    member.commit(member.trial(1, HeldBoundary(0, 300, 310)))
    assert member.state.time == 2
