"""Complete routed plant: physical exchanges and joint state acceptance."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from pathsim.blocks import ODE

from enersyslab.modular_config import (
    ModularConfiguration,
    RoutedForcing,
    load_modular,
    read_yaml,
)
from enersyslab.modular_runtime import build_modular

ROOT = Path(__file__).parents[1]
ENTRY = ROOT / "examples/modular_routing/scenario.yaml"


def configured(*, duration=150, irradiance=0, demand=0, cold=False):
    data = load_modular(ENTRY).model_dump()
    s = data["scenario"]
    s["duration_s"] = duration
    s["inputs"]["thermal"] = [
        RoutedForcing(
            irradiance_w_per_m2=irradiance,
            heat_demand_w=demand,
        ).model_dump()
    ]
    if cold:
        for name in ("ptes", "buffer"):
            s["initial_state"][name]["temperatures_k"] = [303.15] * len(
                s["initial_state"][name]["temperatures_k"]
            )
    return ModularConfiguration.model_validate(data)


def run(**kwargs):
    runtime = build_modular(configured(**kwargs))
    result = runtime.run()["assemblies"]["thermal"]
    assert result["passed"]
    assert result["duration_s"] == kwargs.get("duration", 150)
    for gate in result["balances"].values():
        assert abs(gate["residual_j"]) <= gate["tolerance_j"]
    return runtime, result


def test_original_physical_parameters_controls_and_initial_states_preserved():
    modular = read_yaml(
        ROOT / "projects/schloss_tempelhof/plant_modular_solar_70.yaml"
    )
    original = read_yaml(
        ROOT / "projects/schloss_tempelhof/plant_tempelhof_solar_70.yaml"
    )
    assert modular["components"] == original["components"]
    assert modular["media"] == original["media"]
    assert [(x["source"], x["target"]) for x in modular["connections"]] == [
        (x["from"], x["to"]) for x in original["connections"]
    ]
    original_controls = read_yaml(
        ROOT / "projects/schloss_tempelhof/controls_tempelhof_solar_70.yaml"
    )
    modular_controls = read_yaml(
        ROOT / "projects/schloss_tempelhof/controls_modular_solar_70.yaml"
    )
    assert modular_controls["assemblies"]["thermal"] == original_controls
    old = read_yaml(
        ROOT / "projects/schloss_tempelhof/scenarios/tempelhof_solar_70.yaml"
    )
    for season in ("summer", "winter"):
        new = read_yaml(
            ROOT
            / "projects/schloss_tempelhof/scenarios"
            / f"modular_solar_70_{season}.yaml"
        )["scenario"]
        assert new["storage_inputs"] == old["inputs"]
        assert new["max_dt_s"] == old["solver"]["max_dt_s"]
        for name in ("ptes", "buffer"):
            assert new["initial_state"][name] == old["initial_state"][name]
        for field in ("weather_csv", "solar_csv"):
            assert new["sources"]["thermal"][field] == old["weather"][field]
        assert new["sources"]["thermal"]["demand_csv"] == old["demand_csv"]


def test_solar_direct_and_joint_charging_close_independent_port_exchanges():
    _, result = run(irradiance=800, demand=30000)
    e = result["energies_j"]
    assert e["direct"] > 0
    assert e["buffer_charge"] > 0 and e["ptes_charge"] > 0
    for row in result["intervals"]:
        for name, charge, discharge in (
            ("ptes", "new_charge", "ptes_discharge"),
            ("buffer", "existing_charge", "buffer_discharge"),
        ):
            s = row["storages"][name]
            assert s["net_mass_flow_kg_per_s"] == pytest.approx(
                s["charge_mass_flow_kg_per_s"]
                - s["discharge_mass_flow_kg_per_s"]
            )
            assert sum(s["port_energy_j"]) == pytest.approx(
                row["dt_s"]
                * (row["routing"][charge] - row["routing"][discharge]),
                abs=1e-4,
            )
    assert max(result["circuit_interface_absolute_j"]) < 1e-4


def test_preheating_and_actual_two_boiler_startup_shortage():
    _, result = run(demand=400000, duration=900)
    assert result["energies_j"]["buffer_discharge"] > 0
    assert result["energies_j"]["pellet"] > 0
    assert result["energies_j"]["unmet"] > 0
    first = result["intervals"][0]
    assert first["network"]["boiler_request_power_w"] > 0
    assert first["network"]["boiler_heat_power_w"] == 0
    _, staged = run(demand=600000, duration=900, cold=True)
    assert all(s["starts"] == 1 for s in staged["boilers"].values())
    assert all(s["useful_energy_j"] > 0 for s in staged["boilers"].values())
    assert staged["energies_j"]["unmet"] > 0


def test_ptes_preheat_after_buffer_and_independent_changing_flows():
    config = configured(duration=225, demand=400000)
    data = config.model_dump()
    data["scenario"]["initial_state"]["buffer"]["temperatures_k"] = [
        303.15
    ] * 5
    data["scenario"]["inputs"]["thermal"] += [
        RoutedForcing(time_s=75, irradiance_w_per_m2=800).model_dump(),
        RoutedForcing(time_s=150).model_dump(),
    ]
    runtime = build_modular(ModularConfiguration.model_validate(data))
    result = runtime.run()["assemblies"]["thermal"]
    assert result["energies_j"]["ptes_discharge"] > 0
    rows = result["intervals"]
    assert rows[0]["storages"]["ptes"]["net_mass_flow_kg_per_s"] < 0
    assert rows[1]["storages"]["ptes"]["net_mass_flow_kg_per_s"] > 0
    assert rows[2]["storages"]["ptes"]["net_mass_flow_kg_per_s"] == 0
    assert rows[0]["storages"]["buffer"]["net_mass_flow_kg_per_s"] == 0
    assert rows[1]["storages"]["buffer"]["net_mass_flow_kg_per_s"] > 0
    assert {75, 150, 225} == {r["time_s"] for r in rows}
    # Candidate withdrawal means carry enthalpy, rather than endpoint layers.
    assert any(
        not np.allclose(
            s["withdrawal_means_k"],
            s["endpoint_observations_k"],
            rtol=0,
            atol=1e-5,
        )
        for r in rows
        for s in r["storages"].values()
    )


def test_standstill_losses_and_fuel_water_ground_balances():
    _, result = run()
    assert (
        result["energies_j"]["delivered"] == result["energies_j"]["solar"] == 0
    )
    for s in result["storages"].values():
        assert s["port_energy_j"] == 0
        assert s["final_energy_j"] < s["initial_energy_j"]
    soil = result["storages"]["ptes"]
    assert soil["ground_transfer_energy_j"] > 0
    assert abs(soil["ground_residual_j"]) < 1e-3


@pytest.mark.parametrize("fault", ["buffer", "ground", "boiler", "ledger"])
def test_failed_prepare_discards_every_state_owner(fault, monkeypatch):
    runtime = build_modular(configured(demand=600000, cold=True))
    block = runtime.assemblies["thermal"].view.coordinator
    block.buffer(75)
    before = runtime.simulation.audit()
    block.step(0, 75)
    if fault == "buffer":
        monkeypatch.setattr(
            block.external.members[1],
            "prepare_commit",
            lambda _: (_ for _ in ()).throw(
                ValueError("Injected buffer failure")
            ),
        )
    elif fault == "ground":
        candidate = block.pending[0].members[0]
        candidate.result.state.loss_state[1, 0] = float("nan")
    elif fault == "boiler":
        route, streams, headers = block.routing_pending
        state = replace(route.cascade.states[0], fuel_energy_j=float("nan"))
        cascade = replace(
            route.cascade, states=(state, route.cascade.states[1])
        )
        block.routing_pending = (
            replace(route, cascade=cascade),
            streams,
            headers,
        )
    else:
        route, streams, headers = block.routing_pending
        block.routing_pending = (
            replace(
                route, network=replace(route.network, delivered_power_w=1e9)
            ),
            streams,
            headers,
        )
    with pytest.raises(ValueError):
        runtime.simulation.blocks[0].sample(75, 75)
    assert runtime.simulation.audit() == before
    assert block.pending is block.routing_pending is None


def test_prepare_read_only_install_revert_native_rejection_and_reset(tmp_path):
    runtime = build_modular(configured(duration=150, demand=600000, cold=True))
    block = runtime.assemblies["thermal"].view.coordinator
    before = runtime.simulation.audit()
    block.buffer(75)
    block.step(0, 75)
    ready = block.prepare_sample(75, 75)
    assert runtime.simulation.audit() == before
    block.revert()
    assert runtime.simulation.audit() == before
    block.step(0, 75)
    ready = block.prepare_sample(75, 75)
    block.install_sample(ready)
    assert block.states[0].starts == block.states[1].starts == 1
    assert all(
        m.state.time == block.time_s == 75 for m in block.external.members
    )
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1.0))
    result = runtime.export(tmp_path)
    rejected = [a for a in runtime.simulation.attempts if not a[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)
    assert runtime.run() == result
    saved = json.loads((tmp_path / "modular_result.json").read_text())
    assert saved == result
    snapshot = json.loads(
        (tmp_path / "modular_configuration.json").read_text()
    )
    assert ModularConfiguration.model_validate(snapshot) == runtime.config


@pytest.mark.parametrize(
    "fault",
    [
        "topology",
        "group",
        "state",
        "controller",
        "air",
        "soil",
        "medium",
        "ports",
    ],
)
def test_invalid_routed_contracts_fail_before_execution(fault):
    data = configured().model_dump()
    p, s = data["plant"], data["scenario"]
    if fault == "topology":
        p["connections"].pop()
    elif fault == "group":
        p["execution_groups"][1]["strategy"] = "explicit-single"
    elif fault == "state":
        s["initial_state"]["buffer"]["temperatures_k"] = [300]
    elif fault == "controller":
        data["controls"]["assemblies"]["thermal"]["controllers"]["pellet"][
            "follower"
        ] = "collectors"
    elif fault == "air":
        s["storage_inputs"]["ptes"] = dict(
            ambient_temperature_source="weather",
            far_ground_temperature_k=283.15,
        )
    elif fault == "soil":
        s["storage_inputs"]["ptes"]["far_ground_temperature_k"] = None
    elif fault == "medium":
        p["media"]["other"] = p["media"]["water"]
        p["components"]["buffer"]["medium"] = "other"
    else:
        p["components"]["buffer"]["parameters"]["charge_out_height_m"] = 1
    with pytest.raises(ValueError):
        ModularConfiguration.model_validate(data)


@pytest.mark.parametrize("max_dt_s", [75, 900])
def test_held_weather_at_interval_start_events_and_separate_soil(
    tmp_path, max_dt_s
):
    import csv
    from dataclasses import asdict

    from enersyslab.solar import Geometry, prepare_solar
    from enersyslab.weather import WeatherHour

    weather_path = tmp_path / "weather.csv"
    hours = [
        WeatherHour(
            i * 3600,
            (i + 1) * 3600,
            i * 3600 + 1800,
            273.15 + 30 * i,
            0,
            100 * i,
        )
        for i in range(3)
    ]
    with weather_path.open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=asdict(hours[0]))
        writer.writeheader()
        writer.writerows(asdict(h) for h in hours)
    solar_path = tmp_path / "solar.csv"
    prepare_solar(
        weather_path,
        solar_path,
        Geometry(
            latitude_deg=49,
            longitude_deg=10,
            tilt_deg=30,
            azimuth_deg=180,
            albedo=0.2,
        ),
    )
    demand_path = tmp_path / "demand.csv"
    demand_path.write_text(
        "interval_start_s,demand_power_w,supply_temperature_k,return_temperature_k\n"
        + "".join(f"{i * 3600},{1000 * i},333.15,318.15\n" for i in range(3))
    )
    data = configured(duration=150).model_dump()
    data["scenario"].update(duration_s=4050, max_dt_s=max_dt_s)
    data["scenario"]["sources"] = dict(
        thermal=dict(
            weather_csv=str(weather_path),
            solar_csv=str(solar_path),
            demand_csv=str(demand_path),
            time_offset_s=3550,
        )
    )
    data["scenario"]["storage_inputs"]["ptes"] = dict(
        ambient_temperature_source="weather", far_ground_temperature_k=283.15
    )
    config = ModularConfiguration.model_validate(data)
    runtime = build_modular(config)
    result = runtime.run()["assemblies"]["thermal"]
    block = runtime.assemblies["thermal"].view.coordinator
    assert 50 in {r["time_s"] for r in result["intervals"]}
    assert 3650 in {r["time_s"] for r in result["intervals"]}
    solar = block.assembly.data[1]
    expected_irradiation = 50 * solar[0] + 3600 * solar[1] + 400 * solar[2]
    assert sum(
        r["dt_s"] * r["irradiance_w_per_m2"] for r in result["intervals"]
    ) == pytest.approx(expected_irradiation)
    assert result["energies_j"]["demand"] == pytest.approx(4400000)
    for row in result["intervals"]:
        assert row["storages"]["ptes"][
            "ambient_temperature_k"
        ] == block.assembly.environments[0].at(row["time_s"] - row["dt_s"])
        assert row["storages"]["buffer"]["ambient_temperature_k"] == 293.15
    assert (
        result["intervals"][0]["storages"]["ptes"]["ambient_temperature_k"]
        < result["intervals"][-1]["storages"]["ptes"]["ambient_temperature_k"]
    )
    assert block.external.members[0].model.config.loss_model.T_far == 10
    assert "sha256" in result["provenance"]["weather_csv"]
    data["scenario"]["duration_s"] = 10000
    with pytest.raises(ValueError, match="coverage"):
        ModularConfiguration.model_validate(data)


def test_assembly_uses_configured_roles_with_arbitrary_component_ids():
    data = configured(irradiance=800, demand=30000).model_dump()
    p, c, s = data["plant"], data["controls"], data["scenario"]
    names = {n: f"asset_{i}_kw" for i, n in enumerate(p["components"])}
    p["components"] = {names[n]: v for n, v in p["components"].items()}
    for key, value in p["assemblies"]["thermal"].items():
        p["assemblies"]["thermal"][key] = (
            [names[n] for n in value]
            if isinstance(value, list)
            else names[value]
        )
    for link in p["connections"]:
        for key in ("source", "target"):
            name, port = link[key].split(".")
            link[key] = f"{names[name]}.{port}"
    for group in p["execution_groups"]:
        group["members"] = [names[n] for n in group["members"]]
    for control in c["assemblies"]["thermal"]["controllers"].values():
        for key in ("actuator", "follower"):
            if key in control:
                control[key] = names[control[key]]
    for key in ("initial_state", "storage_inputs"):
        s[key] = {names[n]: v for n, v in s[key].items()}
    result = build_modular(ModularConfiguration.model_validate(data)).run()[
        "assemblies"
    ]["thermal"]
    assert result["energies_j"]["solar"] > 0
    assert set(result["storages"]) == {names["ptes"], names["buffer"]}
