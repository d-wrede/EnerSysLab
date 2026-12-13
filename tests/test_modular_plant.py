"""Shared plant ownership, scheduling and joint transaction regression."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from pathsim.blocks import ODE

from enersyslab.modular_config import ModularConfiguration, load_modular
from enersyslab.modular_runtime import build_modular

ENTRY = Path(__file__).parents[1] / "examples/modular_plant/scenario.yaml"


def build(data=None):
    config = (
        load_modular(ENTRY)
        if data is None
        else ModularConfiguration.model_validate(data)
    )
    return build_modular(config)


def stage(runtime, dt=5):
    solar = runtime.assemblies["solar"].view
    supply = runtime.assemblies["supply"].view.coordinator
    for part in runtime.assemblies.values():
        for p in part.participants:
            p.buffer(dt)
    solar.coordinator.step(0, dt)
    supply.step(0, dt)
    solar.control.tick(dt)
    return solar, supply


def test_shared_graph_balances_reset_and_portable_snapshot(tmp_path):
    runtime = build()
    result = runtime.export(tmp_path)
    assert result["passed"]
    solar, supply = (result["assemblies"][n] for n in ("solar", "supply"))
    assert set(solar["storages"]) == {"tes", "buffer"}
    assert set(supply["boilers"]) == {"lead", "follower"}
    assert solar["accepted_intervals"] == supply["accepted_intervals"]
    assert solar["time_s"][1:] == [r["time_s"] for r in supply["intervals"]]
    assert {30, 43, 45, 60} <= set(solar["time_s"])
    assert solar["storages"]["tes"]["ground_residual_j"] < 1e-3
    assert runtime.run() == result
    snapshot = json.loads(
        (tmp_path / "modular_configuration.json").read_text()
    )
    assert ModularConfiguration.model_validate(snapshot) == runtime.config
    assert json.loads((tmp_path / "modular_result.json").read_text()) == result
    assert all(
        part.view.simulation is runtime.simulation
        for part in runtime.assemblies.values()
    )


def test_joint_prepare_is_read_only_then_all_members_install():
    runtime = build()
    solar, supply = stage(runtime)
    before = runtime.simulation.audit()
    participants = runtime.simulation.blocks[0].participants
    ready = tuple(p.prepare_sample(5, 5) for p in participants)
    assert runtime.simulation.audit() == before
    for p, value in zip(participants, ready, strict=True):
        p.install_sample(value)
    assert supply.states[0].starts == 1
    assert solar.external.members[0].state.time == supply.time_s == 5
    assert solar.external.members[1].state.time == 5
    assert len(solar.control.transitions) == 1
    assert len(solar.coordinator.accepted) == len(supply.rows) == 1
    assert all(p.pending is None for p in participants)


@pytest.mark.parametrize("fault", ["tes", "boiler", "controller", "missing"])
@pytest.mark.parametrize("supply_first", [False, True])
def test_failed_member_preparation_never_installs_another_member(
    fault, supply_first, monkeypatch
):
    runtime = build()
    solar, supply = stage(runtime)
    barrier = runtime.simulation.blocks[0]
    if supply_first:
        barrier.participants = (supply, solar.coordinator, solar.control)
    before = runtime.simulation.audit()
    if fault == "tes":
        member = solar.external.members[-1]
        monkeypatch.setattr(
            member,
            "prepare_commit",
            lambda _: (_ for _ in ()).throw(
                ValueError("Injected member prepare failure")
            ),
        )
    elif fault == "boiler":
        end, dt, candidate, observation, water = supply.pending
        state = replace(candidate.states[0], fuel_energy_j=float("nan"))
        supply.pending = (
            end,
            dt,
            replace(candidate, states=(state, candidate.states[1])),
            observation,
            water,
        )
    elif fault == "controller":
        _, forcing, command = solar.control.pending
        solar.control.pending = (4, forcing, command)
    else:
        supply.revert()
    with pytest.raises(ValueError):
        barrier.sample(5, 5)
    assert runtime.simulation.audit() == before
    assert all(p.pending is None for p in barrier.participants)
    # Dropped trials do not poison a fresh attempt or deterministic reset.
    monkeypatch.undo()
    assert runtime.run() == runtime.run()


def test_native_lte_rejection_preserves_entire_plant_and_reset():
    runtime = build()
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1.0))
    result = runtime.run()
    rejected = [a for a in runtime.simulation.attempts if not a[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)
    assert runtime.run() == result


def test_joint_revert_drops_trials_without_changing_committed_state():
    runtime = build()
    before = runtime.simulation.audit()
    stage(runtime)
    for part in runtime.assemblies.values():
        for participant in part.participants:
            participant.revert()
    assert runtime.simulation.audit() == before


@pytest.mark.parametrize(
    "fault",
    [
        "component_owner",
        "group_owner",
        "group_id",
        "connection_id",
        "port",
        "controller",
        "state",
        "inputs",
        "cross_link",
        "cross_group",
        "medium",
    ],
)
def test_common_ownership_fails_before_build(fault):
    data = load_modular(ENTRY).model_dump()
    p, c, s = data["plant"], data["controls"], data["scenario"]
    if fault == "component_owner":
        p["assemblies"]["supply"]["pump"] = "pump"
    elif fault == "group_owner":
        p["execution_groups"][-1]["members"].append("tes")
    elif fault == "group_id":
        p["execution_groups"][-1]["id"] = p["execution_groups"][0]["id"]
    elif fault == "connection_id":
        p["connections"][-1]["id"] = p["connections"][0]["id"]
    elif fault == "port":
        p["connections"][-1]["target"] = "tes.inlet"
    elif fault == "controller":
        c["assemblies"]["supply"]["cascade"]["actuator"] = "tes"
    elif fault == "state":
        s["initial_state"]["collector"] = s["initial_state"].pop("lead")
    elif fault == "inputs":
        s["inputs"].pop("supply")
    elif fault == "cross_link":
        p["connections"][-1]["target"] = "collector.inlet"
    elif fault == "cross_group":
        a, b = p["execution_groups"][1:]
        a["members"][0], b["members"][0] = b["members"][0], a["members"][0]
    else:
        p["components"]["lead"]["medium"] = "unknown"
    with pytest.raises(ValueError):
        build(data)
