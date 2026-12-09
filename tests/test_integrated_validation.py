"""Integrated operational scenarios and fail-closed physical acceptance."""

import json
import runpy
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from enersyslab.config import load_configuration
from enersyslab.simulation import build_simulation
from enersyslab.validation import physical_checks

STUDY = runpy.run_path(
    str(Path(__file__).parents[1] / "scripts/validate_plant.py")
)
CASES = STUDY["CASES"]
prepare_case, refinement, run = (
    STUDY[name] for name in ("prepare_case", "refinement", "run")
)


@pytest.mark.parametrize("case", CASES)
def test_synthetic_operational_acceptance(tmp_path, case):
    pytest.importorskip("thermal_energy_storage_model")
    result = run(tmp_path / case, case=case, step=150)
    assert result["passed"]
    balance = result["balance"]
    assert balance["physical_checks_passed"]
    assert balance["interface_within_tolerance"]
    assert balance["system_within_tolerance"]
    if case == "boiler_limited":
        assert balance["unmet_energy_j"] == pytest.approx(570000 * 21600)
        assert balance["boiler_energy_j"] == pytest.approx(100000 * 21600)
    if case == "cold_storage":
        assert balance["boiler_energy_j"] == pytest.approx(430000 * 21600)
        assert balance["discharge_flow_energy_j"] == pytest.approx(0, abs=1e-5)
    if case == "hot_storage":
        assert balance["boiler_energy_j"] == 0
        assert balance["solar_energy_j"] == 0
    assert result["pump_running_time_s"]["solar_pump"] == pytest.approx(
        balance["solar_pump_running_time_s"]
    )


def test_temporal_refinement_and_failed_evidence(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    coarse, fine = tmp_path / "coarse", tmp_path / "fine"
    run(coarse, case="simultaneous", step=150)
    run(fine, case="simultaneous", step=75)
    assert refinement(coarse, fine)["passed"]
    summary_path = fine / "summary.json"
    summary = json.loads(summary_path.read_text())
    summary["passed"] = False
    summary_path.write_text(json.dumps(summary))
    assert not refinement(coarse, fine)["passed"]


@pytest.mark.parametrize("corruption", ["mass", "heat", "nan", "timestamp"])
def test_component_and_connection_corruption_fails(tmp_path, corruption):
    pytest.importorskip("thermal_energy_storage_model")
    entry = prepare_case(tmp_path, case="simultaneous", step=150)
    plant, scenario = load_configuration(entry)
    runtime = build_simulation(plant, scenario).run()
    times, data = runtime.scope.read()
    observations = deepcopy(runtime.scope.observations)
    times = np.array(times, copy=True)
    if corruption == "mass":
        observations[-1]["load_pump"]["storage_mass_flow_kg_per_s"] += 1
    elif corruption == "heat":
        observations[-1]["boiler"]["heat_power_w"] += 1000
    elif corruption == "nan":
        observations[-1]["consumers"]["outlet_temperature_k"] = float("nan")
    else:
        times[-1] -= 1
    result = physical_checks(
        plant,
        times,
        runtime.scope.step_sizes,
        observations,
        data[0],
        scenario.duration_s,
    )
    assert not result["passed"]


def test_invalid_physics_blocks_cli_and_manifest(tmp_path, monkeypatch):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab import cli
    from enersyslab import simulation as adapter

    entry = prepare_case(tmp_path, case="simultaneous", step=150)
    runtime = build_simulation(*load_configuration(entry))
    original = runtime.scope.observe

    def corrupt(*args):
        values = original(*args)
        values["boiler"]["heat_power_w"] += 1000
        return values

    runtime.scope.observe = corrupt
    monkeypatch.setattr(adapter, "build_simulation", lambda *args: runtime)
    output = tmp_path / "result"
    assert cli.main(["simulate", str(entry), "--output", str(output)]) == 1
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["physical_checks_passed"] is False
    assert (
        manifest["annual_assessment"] == "requires integrated validation suite"
    )


@pytest.mark.parametrize(
    "failure", [None, "winter", "annual", "refinement", "10layers"]
)
def test_annual_assessment_requires_all_gates(tmp_path, monkeypatch, failure):
    suite = STUDY["suite"]
    namespace = suite.__globals__

    def fake_run(directory, **kwargs):
        return {"passed": failure is None or failure not in directory.name}

    def fake_refinement(*args, **kwargs):
        return {"passed": failure != "refinement"}

    monkeypatch.setitem(namespace, "run", fake_run)
    monkeypatch.setitem(namespace, "refinement", fake_refinement)
    monkeypatch.setitem(namespace, "main", lambda *args: 0)
    monkeypatch.setitem(namespace, "plot_assessment", lambda *args: None)
    report = suite(tmp_path, annual=True)
    assert report["evaluable"] is (failure is None)


def test_interrupted_assessment_invalidates_previous_success(
    tmp_path, monkeypatch
):
    suite = STUDY["suite"]
    report_path = tmp_path / "validation.json"
    report_path.write_text('{"evaluable": true}')

    def interrupted(*args, **kwargs):
        raise RuntimeError("interrupted run")

    monkeypatch.setitem(suite.__globals__, "run", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        suite(tmp_path, annual=True)
    assert json.loads(report_path.read_text())["evaluable"] is False


def test_saved_audit_detects_changed_integral_without_simulation(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    run(tmp_path, case="simultaneous", step=150)
    audit = STUDY["audit_saved"]
    assert audit(tmp_path, case="simultaneous")["passed"]
    path = tmp_path / "ptes.csv"
    lines = path.read_text().splitlines()
    names = lines[0].split(",")
    values = lines[-1].split(",")
    index = names.index("solar_energy_kwh")
    values[index] = str(float(values[index]) + 1e6 / 3.6e6)
    lines[-1] = ",".join(values)
    path.write_text("\n".join(lines) + "\n")
    assert not audit(tmp_path, case="simultaneous")["passed"]


def test_actual_external_storage_port_mass_conservation(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    runtime = build_simulation(
        *load_configuration(prepare_case(tmp_path, case="simultaneous"))
    )
    evaluate = runtime.storage.evaluate_interval
    checked = []

    def verify(*args, **kwargs):
        residual, details = evaluate(*args, **kwargs)
        ports = {port.label: port.m_dot for port in details[2].ports}
        checked.append(ports)
        assert sum(ports.values()) == pytest.approx(0, abs=1e-12)
        for circuit in ("charge", "discharge"):
            assert ports.get(f"{circuit}_in", 0) == pytest.approx(
                -ports.get(f"{circuit}_out", 0), abs=1e-12
            )
        return residual, details

    runtime.storage.evaluate_interval = verify
    runtime.run()
    assert checked
    assert any(
        "charge_in" in ports and "discharge_in" in ports for ports in checked
    )
