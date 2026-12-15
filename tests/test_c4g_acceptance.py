"""Synthetic continuation checks for the offline acceptance runner."""

import json
import runpy
from pathlib import Path

import numpy as np
import pytest

from enersyslab.modular_config import ModularConfiguration, load_modular
from enersyslab.modular_runtime import build_modular

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("dt", [75, 300])
def test_daily_snapshot_preserves_physics_and_controller_memory(
    monkeypatch, tmp_path, dt
):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    study = runpy.run_path(str(ROOT / "scripts/accept_c4g.py"))
    data = load_modular(study["ENTRY"]).model_dump()
    scenario = data["scenario"]
    scenario.update(duration_s=7200, max_dt_s=dt, sources={})
    scenario["storage_inputs"]["ptes"].update(
        ambient_temperature_source="constant",
        ambient_temperature_k=293.15,
    )
    scenario["inputs"]["thermal"][0]["heat_demand_w"] = 30000
    continuous = build_modular(ModularConfiguration.model_validate(data))
    expected = continuous.run()["assemblies"]["thermal"]
    scenario["duration_s"] = 3600
    prefix = build_modular(ModularConfiguration.model_validate(data))
    prefix_result = prefix.run()["assemblies"]["thermal"]
    block = prefix.assemblies["thermal"].view.coordinator
    before = block.fingerprint()
    saved = json.loads(json.dumps(study["snapshot"](block)))
    assert block.fingerprint() == before
    assert study["restore_routing"](saved["routing_state"]) == (
        block.routing_state
    )
    scenario["initial_state"] = saved["initial_state"]
    actual = study["run"](
        ModularConfiguration.model_validate(data), tmp_path, initial=saved
    )["summary"]
    for name in ("ptes", "buffer"):
        np.testing.assert_allclose(
            actual["storages"][name]["final_temperatures_k"],
            expected["storages"][name]["final_temperatures_k"],
            rtol=0,
            atol=1e-10,
        )
    np.testing.assert_allclose(
        actual["storages"]["ptes"]["final_ground_temperatures_k"],
        expected["storages"]["ptes"]["final_ground_temperatures_k"],
        rtol=0,
        atol=1e-10,
    )
    # Origin counters start fresh; physical energy and boiler cycles continue.
    for key in ("pellet", "buffer_charge", "buffer_discharge", "delivered"):
        assert actual["energies_j"][key] == pytest.approx(
            expected["energies_j"][key] - prefix_result["energies_j"][key],
            abs=1e-5,
        )
    for name in ("boiler", "boiler_2"):
        assert actual["boilers"][name]["starts"] == (
            expected["boilers"][name]["starts"]
            - prefix_result["boilers"][name]["starts"]
        )


def test_shortage_classifier_includes_startup_completion_interval(
    monkeypatch, tmp_path
):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    study = runpy.run_path(str(ROOT / "scripts/accept_c4g.py"))
    config = load_modular(study["ENTRY"])
    (tmp_path / "configuration.json").write_text(
        json.dumps(config.model_dump())
    )
    (tmp_path / "consumers.csv").write_text(
        "time_s,dt_s,unmet_power_kw,demand_power_kw,"
        "mass_flow_kg_per_s,supply_temperature_deg_c\n"
        "0,0,0,0,0,48\n300,300,10,100,2,48\n600,300,10,100,2,48\n"
    )
    header = "time_s,dt_s,mode,start_remaining_s,heat_power_kw\n"
    (tmp_path / "boiler.csv").write_text(
        header + "0,0,0,0,0\n300,300,1,300,0\n600,300,2,0,0\n"
    )
    (tmp_path / "boiler_2.csv").write_text(
        header + "0,0,0,0,0\n300,300,0,0,0\n600,300,0,0,0\n"
    )
    (tmp_path / "buffer.csv").write_text(
        "time_s,dt_s,mean_temperature_deg_c\n0,0,50\n300,300,50\n600,300,50\n"
    )
    result = study["analyze_shortages"](tmp_path)
    assert set(result["signatures"]) == {"startup_interval"}
    startup = result["signatures"]["startup_interval"]
    assert startup["intervals"] == 2
    assert startup["energy_kwh"] == pytest.approx(10 / 6)
    assert all(r["hydraulic_unmet_at_60_w"] == 0 for r in result["intervals"])
