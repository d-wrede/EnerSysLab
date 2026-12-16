"""Whole-plant supply, physical limits and transactional C4f regressions."""

from pathlib import Path

import pytest
from pathsim.blocks import ODE

from enersyslab.modular_config import ModularConfiguration, load_modular
from enersyslab.modular_runtime import build_modular
from enersyslab.solar import PlaneIrradiance

ENTRY = (
    Path(__file__).parents[1]
    / "projects/schloss_tempelhof/scenarios/solar_70_reference.yaml"
)


def configuration(demand=30000, buffer=323.15, duration=7200, dt=300):
    data = load_modular(ENTRY).model_dump()
    scenario = data["scenario"]
    scenario.update(duration_s=duration, max_dt_s=dt, sources={})
    scenario["storage_inputs"]["ptes"].update(
        ambient_temperature_source="constant",
        ambient_temperature_k=293.15,
    )
    scenario["initial_state"]["ptes"]["temperatures_k"] = [303.15] * 10
    scenario["initial_state"]["buffer"]["temperature_k"] = buffer
    scenario["inputs"]["thermal"][0]["heat_demand_w"] = demand
    return ModularConfiguration.model_validate(data)


def run(**kwargs):
    runtime = build_modular(configuration(**kwargs))
    result = runtime.run()["assemblies"]["thermal"]
    assert result["passed"]
    return runtime, result


@pytest.mark.parametrize("dt", [75, 300])
@pytest.mark.parametrize("demand", [1000, 30000])
def test_subminimum_load_starts_charges_and_keeps_real_supply(dt, demand):
    _, result = run(dt=dt, demand=demand, duration=36000)
    rows = result["intervals"]
    assert rows[0]["boilers"]["boiler"]["command_power_w"] >= 75000
    assert rows[0]["boilers"]["boiler"]["heat_power_w"] == 0
    assert result["energies_j"]["pellet_charge"] > 0
    assert result["energies_j"]["buffer_discharge"] > 0
    for row in rows:
        rates = row["routing"]
        assert rates["pellet"] == pytest.approx(
            rates["pellet_direct"] + rates["pellet_charge"]
        )
        assert not (rates["existing_charge"] and rates["buffer_discharge"])
        assert rates["delivered"] == pytest.approx(
            sum(
                rates[f"{origin}_network"]
                for origin in ("solar", "pellet", "unknown")
            )
        )
        assert rates["solar_network"] == 0
        assert max(row["storages"]["buffer"]["temperatures_k"]) <= 353.15
        if row["time_s"] > 600:
            assert row["network"]["unmet_power_w"] < 1e-5
            assert row["network"]["supply_temperature_k"] >= 333.15 - 1e-6


@pytest.mark.parametrize("dt", [75, 300])
def test_reserve_starts_before_exhaustion_and_bridges_startup(dt):
    _, result = run(demand=100000, buffer=343.15, duration=14400, dt=dt)
    rows = result["intervals"]
    starts = [r for r in rows if r["boilers"]["boiler"]["mode"] == 1]
    assert starts
    assert starts[0]["time_s"] > dt
    assert all(r["routing"]["buffer_discharge"] > 0 for r in starts)
    assert result["energies_j"]["unmet"] < 0.1
    assert all(
        r["network"]["supply_temperature_k"] >= 333.15 - 1e-6 for r in rows
    )


@pytest.mark.parametrize(
    "demand, expected", [(255000, (180000, 75000)), (400000, (250000, 150000))]
)
def test_follower_load_sharing(demand, expected):
    _, result = run(demand=demand, duration=1800)
    row = result["intervals"][-1]
    assert tuple(
        row["boilers"][name]["heat_power_w"] for name in ("boiler", "boiler_2")
    ) == pytest.approx(expected)
    assert row["network"]["unmet_power_w"] < 1e-5


def test_solar_bypasses_pellet_buffer_and_its_temperature(monkeypatch):
    from enersyslab.routed_assembly import RoutedAssembly

    original = RoutedAssembly.hold

    def hold(self, *args):
        original(self, *args)
        self.irradiance = PlaneIrradiance(800, 100, 30)

    monkeypatch.setattr(RoutedAssembly, "hold", hold)
    runs = [run(buffer=t, duration=300)[1] for t in (313.15, 353.15)]
    for result in runs:
        rates = result["intervals"][0]["routing"]
        assert rates["new_direct"] > 0
        assert rates["new_charge"] > 0
        assert rates["existing_charge"] == 0
        assert rates["pellet"] == 0
    for key in ("new_collector", "new_direct", "new_charge"):
        assert runs[0]["intervals"][0]["routing"][key] == pytest.approx(
            runs[1]["intervals"][0]["routing"][key]
        )


def test_pump_bounds_and_capacity_are_diagnostics():
    _, result = run(demand=900000, duration=1800)
    row = result["intervals"][-1]
    assert row["routing"]["network_pump_limited"] == 1
    assert row["network"]["mass_flow_kg_per_s"] == 8
    assert row["network"]["unmet_power_w"] > 0
    assert row["routing"]["network_requested_mass_flow_kg_per_s"] > 8


def test_rejected_trials_preserve_cascade_and_origins():
    runtime = build_modular(configuration(duration=300))
    block = runtime.assemblies["thermal"].view.coordinator
    before = runtime.simulation.audit()
    block.buffer(75)
    block.step(0, 75)
    block.prepare_sample(75, 75)
    assert runtime.simulation.audit() == before
    block.revert()
    assert runtime.simulation.audit() == before
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1))
    assert runtime.run()["passed"]
    rejected = [a for a in runtime.simulation.attempts if not a[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)


def test_native_startup_event_aligns_irregular_forcing():
    data = configuration(demand=0, duration=1200).model_dump()
    forcing = data["scenario"]["inputs"]["thermal"][0]
    data["scenario"]["inputs"]["thermal"] = [
        forcing,
        dict(forcing, time_s=37, heat_demand_w=1000),
        dict(forcing, time_s=500, heat_demand_w=1000),
    ]
    result = build_modular(ModularConfiguration.model_validate(data)).run()[
        "assemblies"
    ]["thermal"]
    rows = result["intervals"]
    assert any(abs(row["time_s"] - 637) < 1e-6 for row in rows)
    assert all(
        row["routing"]["pellet"] == 0
        for row in rows
        if row["time_s"] <= 637 + 1e-6
    )
    assert result["energies_j"]["pellet"] > 0


def test_saved_comparison_replay_and_physical_restart(tmp_path):
    import yaml

    from enersyslab.plotting import load_run, prepare_curves
    from enersyslab.reference_comparison import load_comparison
    from enersyslab.replay import build_replay

    runtime = build_modular(configuration(duration=1800))
    runtime.export(tmp_path)
    from enersyslab.refresh_heat_attribution import refresh

    refresh(tmp_path)
    project = ENTRY.parents[1]
    with pytest.raises(ValueError, match="incompatible"):
        load_comparison(
            tmp_path, project / "reference_data/solites_solar_70.yaml"
        )
    rows, warnings, *_ = load_comparison(
        tmp_path,
        project / "reference_data/solites_solar_70.yaml",
        project / "reference_data/solites_solar_70_c4f_mapping.yaml",
    )
    annual = {row["metric"]: row for row in rows if row["period"] == "annual"}
    for key in (
        "solar_heat_to_network_mwh",
        "pellet_heat_mwh",
        "solar_inventory_change_mwh",
        "solar_net_yield_mwh",
        "collector_field_yield_mwh",
    ):
        assert annual[key]["simulation"] is not None
    assert annual["solar_heat_to_network_mwh"]["simulation"] == pytest.approx(
        annual["solar_direct_mwh"]["simulation"]
        + annual["ptes_discharge_mwh"]["simulation"]
    )
    assert not any("missing" in warning.lower() for warning in warnings)
    replay = build_replay(tmp_path, step_s=75)
    assert replay["buffer"]["charge_source"] == "pellet"
    manifest, balances, traces = load_run(tmp_path)
    assert all(prepare_curves(trace, max_points=100) for trace in traces)
    station = next(trace for trace in traces if trace.name == "consumers")
    assert "pump_limited" in station.data
    assert "requested_mass_flow_kg_per_s" in station.data
    native = next(trace for trace in traces if trace.name == "ptes")
    assert native.data["routing_pellet_charge_energy_j"][-1] > 0
    assert native.data["solar_energy_j"][-1] == 0
    data = runtime.config.model_dump()
    for section in ("plant", "controls"):
        (tmp_path / f"{section}.yaml").write_text(
            yaml.safe_dump(data[section])
        )
    (tmp_path / "scenario.yaml").write_text(
        yaml.safe_dump(
            dict(
                modular_version="plant-1",
                plant="plant.yaml",
                controls="controls.yaml",
                scenario=data["scenario"],
            )
        )
    )
    config = load_modular(
        tmp_path / "scenario.yaml", initial_state_from=tmp_path
    )
    restarted = build_modular(config)
    block = restarted.assemblies["thermal"].view.coordinator
    assert all(pool[:2] == (0, 0) for pool in block.origin_inventories)
    assert all(state.starts == 0 for state in block.states)
    assert restarted.run()["passed"]


def test_full_buffer_and_missing_absorption_never_force_extra_heat():
    _, result = run(demand=1000, buffer=353.15, duration=3600)
    assert result["energies_j"]["pellet"] == 0
    assert result["energies_j"]["unmet"] < 0.1
    assert result["energies_j"]["unknown_network"] > 0
    assert result["energies_j"]["solar_network"] == 0
    assert all(
        row["storages"]["buffer"]["temperatures_k"][0] <= 353.15
        for row in result["intervals"]
    )


def test_failed_prepare_keeps_complete_committed_state(monkeypatch):
    runtime = build_modular(configuration(duration=300))
    block = runtime.assemblies["thermal"].view.coordinator
    before = block.fingerprint()
    block.buffer(75)
    block.step(0, 75)

    def fail(_):
        raise ValueError("buffer validation failed")

    monkeypatch.setattr(block.external.members[1], "prepare_commit", fail)
    with pytest.raises(ValueError, match="buffer validation"):
        runtime.simulation.blocks[0].sample(75, 75)
    assert block.pending is None
    assert block.fingerprint() == before


def test_return_curve_clipping_is_not_a_false_thermal_power_limit():
    _, result = run(demand=500000, duration=1800)
    row = result["intervals"][-1]
    assert row["routing"][
        "network_return_reference_temperature_k"
    ] == pytest.approx(325.15)
    assert row["routing"]["network_pump_limited"] == 1
    assert row["network"]["return_temperature_k"] < 325.15
    assert row["network"]["delivered_power_w"] == pytest.approx(500000)
    assert row["network"]["unmet_power_w"] < 1e-5


def test_pooled_origin_labels_close_without_turning_initial_heat_into_solar():
    from enersyslab.heat_origin import origin_interval

    inventory, delivery, losses = origin_interval(
        (0, 0, 100), (100, 0, 0), 50, 10
    )
    assert inventory == pytest.approx((70, 0, 70))
    assert delivery == pytest.approx((25, 0, 25))
    assert losses == pytest.approx((5, 0, 5))
    inventory, delivery, _ = origin_interval(
        (0, 100, 100), (0, 50, 0), 50, -10
    )
    assert delivery[0] == 0
    assert sum(inventory) + sum(delivery) == pytest.approx(260)


def test_fully_covered_upstream_duty_does_not_start_on_roundoff():
    data = configuration(demand=36246.4712239504, duration=10800).model_dump()
    data["scenario"]["initial_state"]["ptes"]["temperatures_k"] = [353.15] * 10
    result = build_modular(ModularConfiguration.model_validate(data)).run()[
        "assemblies"
    ]["thermal"]
    assert result["energies_j"]["ptes_discharge"] > 0
    assert result["energies_j"]["pellet"] == 0
    assert all(boiler["starts"] == 0 for boiler in result["boilers"].values())
    assert result["energies_j"]["unmet"] < 0.01


@pytest.mark.parametrize("fault", ["source", "initial_overheat", "long_step"])
def test_physical_topology_and_startup_contracts_fail_before_execution(fault):
    data = configuration().model_dump()
    if fault == "source":
        data["plant"]["assemblies"]["thermal"]["buffer_charge_source"] = (
            "solar"
        )
    elif fault == "initial_overheat":
        data["scenario"]["initial_state"]["buffer"]["temperature_k"] = 354
    else:
        data["scenario"]["max_dt_s"] = 900
    with pytest.raises(ValueError):
        config = ModularConfiguration.model_validate(data)
        config.assembly_configuration("thermal")


@pytest.mark.parametrize(
    "profile", [[353.15] * 10, [341.4 - i * 1.74 for i in range(10)]]
)
@pytest.mark.parametrize("active", [False, True])
def test_hot_ptes_return_does_not_block_feasible_direct_solar(
    monkeypatch, profile, active
):
    from enersyslab.routed_assembly import RoutedAssembly

    original = RoutedAssembly.hold

    def hold(self, *args):
        original(self, *args)
        self.irradiance = PlaneIrradiance(700, 100, 30)

    monkeypatch.setattr(RoutedAssembly, "hold", hold)
    data = configuration(demand=30000, duration=300).model_dump()
    data["controls"]["assemblies"]["thermal"]["controllers"]["pellet"][
        "active_buffer_charging"
    ] = active
    data["scenario"]["initial_state"]["ptes"]["temperatures_k"] = profile
    result = build_modular(ModularConfiguration.model_validate(data)).run()[
        "assemblies"
    ]["thermal"]
    row = result["intervals"][0]
    assert row["routing"]["new_direct"] == pytest.approx(30000, abs=1e-5)
    assert row["routing"]["new_charge"] > 0
    assert row["routing"]["ptes_discharge"] < 1e-5
    assert row["routing"]["existing_charge"] == 0
    assert row["routing"]["pellet"] == 0


@pytest.mark.parametrize("ptes_temperature", [328.15, 353.15])
@pytest.mark.parametrize("load_dependent", [False, True])
def test_active_policy_preserves_ptes_preheat_and_full_supply(
    ptes_temperature,
    load_dependent,
):
    data = configuration(demand=40000, duration=1200).model_dump()
    data["controls"]["assemblies"]["thermal"]["controllers"]["pellet"][
        "load_dependent_dispatch"
    ] = load_dependent
    data["controls"]["assemblies"]["thermal"]["controllers"]["pellet"][
        "active_buffer_charging"
    ] = True
    data["scenario"]["initial_state"]["ptes"]["temperatures_k"] = [
        ptes_temperature
    ] * 10
    result = build_modular(ModularConfiguration.model_validate(data)).run()[
        "assemblies"
    ]["thermal"]
    assert result["passed"]
    assert result["energies_j"]["ptes_discharge"] > 0
    if ptes_temperature < 333.15:
        assert result["energies_j"]["pellet"] > 0
        supplied = [
            r for r in result["intervals"] if r["routing"]["pellet_direct"] > 0
        ]
        assert supplied
        assert all(r["routing"]["ptes_discharge"] > 0 for r in supplied)
        assert all(
            r["network"]["supply_temperature_k"] >= 333.15 - 1e-6
            for r in supplied
        )
    else:
        assert result["energies_j"]["pellet"] == 0


def test_active_low_load_charge_approaches_upper_limit_conservatively():
    data = configuration(
        demand=10000, buffer=337.15, duration=36000
    ).model_dump()
    data["plant"]["components"]["buffer_charge_pump"]["parameters"][
        "mass_flow_kg_per_s"
    ] = 4.0
    control = data["controls"]["assemblies"]["thermal"]["controllers"][
        "pellet"
    ]
    control.update(
        active_buffer_charging=True,
        buffer_on_delta_k=5,
        buffer_off_delta_k=15,
        charge_temperature_k=353.15,
    )
    result = build_modular(ModularConfiguration.model_validate(data)).run()[
        "assemblies"
    ]["thermal"]
    assert result["passed"]
    rows = result["intervals"]
    temperatures = [r["storages"]["buffer"]["temperatures_k"][0] for r in rows]
    # Stable boiler minima and whole-interval absorption can stop a cycle
    # slightly before the upper threshold rather than overheating the tank.
    assert 347.15 < max(temperatures) <= 348.15
    for row in rows:
        rates = row["routing"]
        assert not (rates["pellet_charge"] and rates["buffer_discharge"])


@pytest.mark.parametrize("demand", [0, 40000, 100000, 400000])
def test_load_dependent_full_plant_dispatch(demand, tmp_path):
    from enersyslab.modular_results import export_routed

    data = configuration(
        demand=demand, buffer=343.15, duration=86400
    ).model_dump()
    control = data["controls"]["assemblies"]["thermal"]["controllers"][
        "pellet"
    ]
    control.update(
        load_dependent_dispatch=True,
        active_buffer_charging=True,
        buffer_on_delta_k=5,
        buffer_off_delta_k=15,
        charge_temperature_k=353.15,
    )
    runtime = build_modular(ModularConfiguration.model_validate(data))
    result = runtime.run()
    summary = result["assemblies"]["thermal"]
    assert summary["passed"]
    if demand == 0:
        assert summary["boilers"]["boiler"]["starts"] == 0
    if demand == 100000:
        assert summary["boilers"]["boiler"]["starts"] == 1
        assert summary["boilers"]["boiler"]["mode"] == 2
        assert summary["boilers"]["boiler_2"]["starts"] == 0
    for row in summary["intervals"]:
        r = row["routing"]
        assert r["boiler_dispatch"]["residual_w"] == pytest.approx(demand)
        assert not (r["pellet_charge"] and r["buffer_discharge"])
    if demand == 100000:
        export_routed(runtime, result, tmp_path)
        assert (
            "dispatch_operating_mode"
            in (tmp_path / "boiler.csv").read_text().splitlines()[0]
        )
