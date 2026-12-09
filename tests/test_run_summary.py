"""CLI metrics use consumption denominators and retain all failure gates."""

import json

import pytest

from enersyslab.run_summary import failed_checks, summary_lines


def routing_summary(tmp_path, totals):
    (tmp_path / "routing_summary.json").write_text(json.dumps(totals))
    return summary_lines(
        {"network": {"within_tolerance": True}, "ptes_interface": {}},
        tmp_path,
    )


def test_coverage_uses_requested_heat_and_consumed_pv(tmp_path):
    text = "\n".join(
        routing_summary(
            tmp_path,
            dict(
                demand=10,
                delivered=8,
                unmet=2,
                non_boiler_network=4,
                pellet=4,
                pv_consumed_mwh=2,
                electricity_demand_mwh=8,
                pv_generation_mwh=20,
                supply_below_setpoint_time_s=1800,
            ),
        )
    )
    assert "Solar thermal coverage / heat demand: 40.0 %" in text
    assert "PV coverage / electricity demand: 25.0 %" in text
    assert "Hours below supply setpoint: 0.50 h" in text
    assert "Unmet heat: 2.000 MWh" in text


@pytest.mark.parametrize("demand", [0, None])
def test_missing_or_zero_denominators_skip_coverage(tmp_path, demand):
    totals = dict(non_boiler_network=0, pv_generation_mwh=10)
    if demand is not None:
        totals.update(demand=demand, electricity_demand_mwh=demand)
    text = "\n".join(routing_summary(tmp_path, totals))
    assert "coverage" not in text
    assert "Pellet heat" not in text
    assert "Hours below" not in text


def test_single_store_and_failure_status(tmp_path):
    balances = {
        "tank": dict(
            demand_energy_j=3.6e9,
            delivered_energy_j=1.8e9,
            within_tolerance=True,
            interface_within_tolerance=False,
        )
    }
    text = "\n".join(summary_lines(balances, tmp_path))
    assert "Heat demand: 1.000 MWh" in text
    assert "Delivered heat: 0.500 MWh" in text
    assert "Solar" not in text
    assert "FAILED (tank)" in text
    assert failed_checks(balances) == ["tank"]
