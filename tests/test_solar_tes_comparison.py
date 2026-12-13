"""Check experiment accounting on public synthetic C2b YAMLs."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location(
    "compare_solar_tes", ROOT / "scripts/compare_solar_tes.py"
)
study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(study)


@pytest.mark.parametrize("name", ["charging", "switching_c"])
def test_accepted_accounting_and_inverse_search_separation(name):
    pytest.importorskip("thermal_energy_storage_model")
    row = study.measure(ROOT / f"examples/modular_thermal/{name}.yaml")
    assert row["failure"] is None
    assert row["completed_s"] == 60
    m, w = row["metrics"], row["work"]
    assert m["solar_delivered_kwh"] == pytest.approx(
        m["collector_kwh"] - m["pipe_loss_kwh"], abs=1e-10
    )
    assert m["tes_charge_kwh"] - m["tes_discharge_kwh"] == pytest.approx(
        m["solar_delivered_kwh"] - m["load_delivered_kwh"], abs=1e-10
    )
    assert m["load_requested_kwh"] == pytest.approx(
        2 / 60 if name == "charging" else (2 * 35 + 3 * 25) / 3600
    )
    assert w["inverse_calls_in_assembly"] == 0
    assert bool(w["inverse_calls"]) == (row["variant"] == "A")
    assert w["collector_evaluations"] > 0
    assert w["outer_residual_evaluations"] == (
        row["result"]["interval_evaluations"]
        - row["result"]["accepted_intervals"]
    )
    assert row["actual_dt_range_s"] == [5, 5]


def test_failed_attempt_does_not_enter_energy_or_duration_ledger(monkeypatch):
    pytest.importorskip("thermal_energy_storage_model")
    original = study.build_modular

    def build(config):
        runtime = original(config)
        raw = runtime.assembly.raw

        def fail(*args):
            if runtime.external.state.time >= 10:
                raise ValueError("Synthetic algebraic failure")
            return raw(*args)

        monkeypatch.setattr(runtime.assembly, "raw", fail)
        return runtime

    monkeypatch.setattr(study, "build_modular", build)
    row = study.measure(ROOT / "examples/modular_thermal/charging.yaml")
    assert row["failure"] == "Synthetic algebraic failure"
    assert row["completed_s"] == 10
    assert row["result"]["passed"] is False
    assert row["result"]["accepted_intervals"] == 2
    assert abs(row["result"]["balance_residual_j"]) < 1e-5
    assert row["metrics"]["load_requested_kwh"] == pytest.approx(20 / 3600)
