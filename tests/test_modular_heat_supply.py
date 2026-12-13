"""Modular reuse, stationary enthalpy, native acceptance and YAML contracts."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from pathsim.blocks import ODE
from scipy.optimize import brentq

from enersyslab.cli import main
from enersyslab.heat_supply import cascade_interval
from enersyslab.heat_supply_config import SupplyConfiguration
from enersyslab.modular_config import load_modular
from enersyslab.modular_runtime import build_modular
from enersyslab.pellet import BoilerState

ROOT = Path(__file__).parents[1] / "examples/modular_heat_supply"


def build(data=None):
    return build_modular(
        SupplyConfiguration.model_validate(data)
        if data is not None
        else load_modular(ROOT / "scenario.yaml")
    )


def test_reference_starts_stages_stops_and_reports_real_shortage():
    runtime = build()
    result = runtime.run()
    rows = result["intervals"]
    assert result["passed"]
    assert result["accepted_intervals"] == 47
    np.testing.assert_allclose(
        np.diff([0, *[r["time_s"] for r in rows]]),
        [r["dt_s"] for r in rows],
    )
    assert rows[-1]["time_s"] == 310
    assert {f.time_s for f in runtime.config.scenario.inputs[1:]} <= {
        r["time_s"] for r in rows
    }
    assert rows[0]["boilers"]["lead"]["mode"] == 1
    assert rows[0]["delivered_power_w"] == 0
    assert rows[1]["boilers"]["lead"]["mode"] == 2
    assert rows[1]["delivered_power_w"] == pytest.approx(150000 * 2 / 7)
    assert rows[1]["boilers"]["lead"]["start_loss_energy_j"] == 360000
    for row in rows:
        t, boilers = row["time_s"], row["boilers"]
        lead, follower = boilers["lead"], boilers["follower"]
        if 43 < t <= 57:
            assert lead["heat_power_w"] == 250000
            assert follower["mode"] == 1
        if 92 < t <= 127:
            assert follower["heat_power_w"] == 75000
            assert lead["heat_power_w"] == pytest.approx(165000)
        if 127 < t <= 153:
            assert follower["mode"] == 0
        if 153 < t <= 203:
            assert lead["mode"] == follower["mode"] == 0
            assert row["unmet_power_w"] == row["demand_power_w"]
        if 268 < t <= 289:
            assert row["delivered_power_w"] == pytest.approx(500000)
            assert row["unmet_power_w"] == pytest.approx(500000)
            assert row["supply_deficit_temperature_k"] > 0
            assert row["mass_flow_kg_per_s"] == 8
        if t > 289:
            assert row["mass_flow_kg_per_s"] == 0
        elif 153 < t <= 178:
            assert row["mass_flow_kg_per_s"] == 0.5
        else:
            assert 0.5 <= row["mass_flow_kg_per_s"] <= 8
        assert lead["outlet_temperature_k"] == pytest.approx(
            follower["inlet_temperature_k"]
        )
        assert follower["outlet_temperature_k"] == pytest.approx(
            row["supply_temperature_k"]
        )
    assert result["boilers"]["lead"]["starts"] == 2
    assert result["boilers"]["follower"]["starts"] == 2
    assert result["delivered_energy_j"] == pytest.approx(57630000)
    assert result["unmet_energy_j"] == pytest.approx(33875000)
    assert all(
        abs(v["residual_j"]) <= v["tolerance_j"]
        for v in result["balances"].values()
    )
    assert result["water_absolute_residual_j"] < 1e-6


def test_station_matches_existing_law_and_independent_scalar_balance():
    runtime = build()
    b = runtime.coordinator
    for row in runtime.run()["intervals"]:
        flow, supply, returned = (
            row[k]
            for k in (
                "mass_flow_kg_per_s",
                "supply_temperature_k",
                "return_temperature_k",
            )
        )
        expected = b.station.evaluate(
            supply, flow, b.cp, row["demand_power_w"]
        )
        assert expected == pytest.approx(
            (
                returned,
                row["delivered_power_w"],
                row["unmet_power_w"],
                row["capacity_power_w"],
            ),
            abs=1e-7,
        )
        assert flow * b.cp * (supply - returned) == pytest.approx(
            row["boiler_heat_power_w"], abs=1e-7
        )
        heat = row["boiler_heat_power_w"]
        if flow and 0 < heat < row["demand_power_w"]:
            # Same existing bounded physical balance, independently solved.
            root = brentq(
                lambda t, flow=flow, row=row, heat=heat: (
                    b.station.evaluate(t, flow, b.cp, row["demand_power_w"])[1]
                    - heat
                ),
                b.station.secondary_return_temperature_k,
                row["supply_setpoint_temperature_k"],
                xtol=1e-12,
            )
            assert supply == pytest.approx(root, abs=1e-10)


@pytest.mark.parametrize("dt", [1.0, 7.0, 19.0])
def test_small_reference_step_comparison(dt):
    data = load_modular(ROOT / "scenario.yaml").model_dump()
    data["scenario"]["max_dt_s"] = dt
    result = build(data).run()
    assert result["delivered_energy_j"] == pytest.approx(57630000, abs=1e-6)
    assert result["unmet_energy_j"] == pytest.approx(33875000, abs=1e-6)
    assert sum(s["fuel_energy_j"] for s in result["boilers"].values()) == (
        pytest.approx(68848731.77425407, abs=1e-6)
    )


def test_real_lte_rejection_restores_every_committed_field_and_reset():
    runtime = build()
    runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1.0))
    result = runtime.run()
    rejected = [item for item in runtime.simulation.attempts if not item[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)
    assert runtime.run() == result


def test_discarded_trial_and_repeated_stages_never_commit():
    runtime = build()
    b = runtime.coordinator
    before = b.fingerprint()
    b.buffer(14)
    b.step(0, 14)
    candidate = b.pending
    assert candidate[2].states[0].starts == 1
    b.step(7, 14)
    assert b.pending is candidate
    assert b.fingerprint() == before
    b.revert()
    assert b.pending is None
    assert b.fingerprint() == before
    assert runtime.run() == runtime.run()


@pytest.mark.parametrize(
    "duty,dt,second_mode",
    [
        (20000, 7, 0),
        (150000, 14, 0),
        (260000, 20, 0),
        (400000, 7, 0),
        (400000, 20, 0),
        (240000, 7, 2),
        (230000, 7, 2),
        (1000000, 30, 2),
    ],
)
def test_candidate_reuses_production_cascade_including_start_compensation(
    duty, dt, second_mode
):
    from enersyslab.adapters.solar_routing import RoutedStorage

    b = build().coordinator
    states = (BoilerState(mode=2), BoilerState(mode=second_mode))
    control = b.config.controls.cascade
    # The existing method consumes explicit design/state/control inputs.
    legacy = SimpleNamespace(
        controls=SimpleNamespace(
            controllers={
                "cascade": control.model_copy(update={"actuator": "boiler"})
            }
        ),
        plant=b.config.plant,
        boiler_names=b.config.plant.layout.boilers,
        boiler_states=states,
        interval_dt=dt,
    )
    legacy_power = RoutedStorage.pellet_supply(legacy, duty)
    candidate = cascade_interval(b.parameters, states, duty, control, dt)
    assert candidate.states == legacy.pending_boilers[0]
    assert candidate.powers_w == legacy.pending_boilers[1]
    assert candidate.heat_power_w == legacy_power
    assert states == (BoilerState(mode=2), BoilerState(mode=second_mode))
    with pytest.raises(ValueError, match="positive"):
        cascade_interval(b.parameters, states, duty, control, 0)


@pytest.mark.parametrize(
    "change", ["disabled", "ceiling", "weak_ua", "cold_supply"]
)
def test_physical_and_control_limits_remain_explicit(change):
    data = load_modular(ROOT / "scenario.yaml").model_dump()
    if change == "disabled":
        data["controls"]["cascade"]["enabled"] = False
    elif change == "ceiling":
        data["controls"]["cascade"]["maximum_temperature_k"] = 320.15
    elif change == "weak_ua":
        data["plant"]["components"]["station"]["parameters"]["ua_w_per_k"] = (
            500
        )
    else:
        for forcing in data["scenario"]["inputs"]:
            forcing["required_supply_temperature_k"] = 303.15
    runtime = build(data)
    result = runtime.run()
    assert result["unmet_energy_j"] > 0
    if change in ("disabled", "cold_supply"):
        assert result["delivered_energy_j"] == 0
        assert all(s["starts"] == 0 for s in result["boilers"].values())
    if change == "ceiling":
        assert (
            max(
                r["supply_temperature_k"]
                for r in result["intervals"]
                if r["mass_flow_kg_per_s"]
            )
            <= 320.15
        )
    if change == "weak_ua":
        assert max(r["delivered_power_w"] for r in result["intervals"]) < 12500


@pytest.mark.parametrize(
    "fault,message",
    [
        ("missing_return", "loop"),
        ("reverse", "loop"),
        ("duplicate_link", "unique"),
        ("medium", "medium"),
        ("model", "requires model"),
        ("group", "exactly once"),
        ("cascade_owner", "ordered"),
        ("pump_owner", "layout pump"),
        ("initial_owner", "state owners"),
        ("initial_mode", "Startup time"),
        ("epoch", "epochs"),
        ("bounds", "flow bounds"),
        ("parameter", "Extra inputs"),
    ],
)
def test_invalid_yaml_contracts_fail_before_execution(fault, message):
    data = load_modular(ROOT / "scenario.yaml").model_dump()
    p, c, s = data["plant"], data["controls"], data["scenario"]
    if fault == "missing_return":
        p["connections"].pop()
    elif fault == "reverse":
        link = p["connections"][0]
        link["source"], link["target"] = link["target"], link["source"]
    elif fault == "duplicate_link":
        p["connections"][0]["id"] = p["connections"][1]["id"]
    elif fault == "medium":
        p["components"]["lead"]["medium"] = "other"
    elif fault == "model":
        p["components"]["lead"].update(
            kind="pump",
            model="prescribed_mass_flow",
            parameters={"mass_flow_kg_per_s": 1},
        )
    elif fault == "group":
        p["execution_groups"][0]["members"].append("lead")
    elif fault == "cascade_owner":
        c["cascade"]["follower"] = "lead"
    elif fault == "pump_owner":
        c["pump"] = "station"
    elif fault == "initial_owner":
        s["initial_state"].pop("follower")
    elif fault == "initial_mode":
        s["initial_state"]["lead"]["mode"] = 1
    elif fault == "epoch":
        s["inputs"][1]["time_s"] = 0
    elif fault == "bounds":
        p["components"]["network_pump"]["parameters"].update(
            minimum_mass_flow_kg_per_s=None, maximum_mass_flow_kg_per_s=None
        )
    elif fault == "parameter":
        p["components"]["lead"]["parameters"]["new_strategy"] = True
    with pytest.raises(ValueError, match=message):
        build(data)


def test_cli_exports_units_and_revalidatable_snapshot(tmp_path):
    entry = str(ROOT / "scenario.yaml")
    assert main(["validate-modular", entry]) == 0
    assert main(["simulate-modular", entry, "--output", str(tmp_path)]) == 0
    result = json.loads((tmp_path / "modular_result.json").read_text())
    assert result["intervals"][0]["supply_temperature_deg_c"] == 35
    assert result["intervals"][0]["boilers"]["lead"]["fuel_energy_kwh"] > 0
    assert result["unmet_energy_kwh"] > 0
    snapshot = json.loads(
        (tmp_path / "modular_configuration.json").read_text()
    )
    assert SupplyConfiguration.model_validate(snapshot) == load_modular(entry)


def test_aborted_start_and_scenario_initial_modes_are_transactional():
    data = load_modular(ROOT / "scenario.yaml").model_dump()
    s = data["scenario"]
    s.update(duration_s=12, max_dt_s=7)
    s["inputs"] = [
        s["inputs"][0],
        dict(time_s=5, heat_demand_w=0, required_supply_temperature_k=333.15),
    ]
    result = build(data).run()
    state = result["boilers"]["lead"]
    assert state["starts"] == 1
    assert state["start_loss_energy_j"] == pytest.approx(360000 * 5 / 12)
    assert state["mode"] == 0
    assert state["useful_energy_j"] == 0
    s["initial_state"]["lead"].update(mode=1, start_remaining_s=3)
    result = build(data).run()
    assert result["boilers"]["lead"]["starts"] == 0
    assert result["boilers"]["lead"]["useful_energy_j"] == pytest.approx(
        300000
    )


def test_independent_boiler_designs_and_arbitrary_identities(tmp_path):
    runtime = build()
    # Rename all physical roles, including names resembling unit fields.
    names = {
        "lead": "unit_w",
        "follower": "unit_kw",
        "station": "consumer",
        "network_pump": "circulator",
    }

    def rename(value):
        if isinstance(value, dict):
            return {k: rename(v) for k, v in value.items()}
        if isinstance(value, list):
            return [rename(v) for v in value]
        if isinstance(value, str):
            owner, dot, port = value.partition(".")
            return names.get(owner, owner) + dot + port
        return value

    data = rename(runtime.config.model_dump())
    for mapping in (
        data["plant"]["components"],
        data["scenario"]["initial_state"],
    ):
        for old in list(mapping):
            mapping[names.get(old, old)] = mapping.pop(old)
    data["plant"]["components"]["unit_kw"]["parameters"].update(
        nominal_heat_power_w=180000,
        minimum_heat_power_w=50000,
        nominal_efficiency=0.9,
    )
    runtime = build(data)
    result = runtime.export(tmp_path)
    portable = json.loads((tmp_path / "modular_result.json").read_text())
    assert set(portable["boilers"]) == {"unit_w", "unit_kw"}
    assert set(portable["intervals"][0]["boilers"]) == {"unit_w", "unit_kw"}
    for row in result["intervals"]:
        assert row["boilers"]["unit_kw"]["heat_power_w"] <= 180000
        assert row["boilers"]["unit_w"]["heat_power_w"] <= 250000
    assert max(r["boiler_heat_power_w"] for r in result["intervals"]) == 430000
