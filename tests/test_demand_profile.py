"""Synthetic hourly demand boundaries and calendar accounting."""

import csv

import numpy as np
import pytest
import yaml

from enersyslab.annual_report import calendar_report
from enersyslab.config import load_configuration, read_yaml
from enersyslab.demand import DemandHour, load_demand
from enersyslab.simulation import build_simulation
from tests.test_thermal_system import synthetic_case


def write_demand(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(DemandHour.__dataclass_fields__)
        writer.writerows(rows)


@pytest.mark.parametrize(
    "bad",
    [
        [0, -1, 333.15, 323.15],
        [1, 30000, 333.15, 323.15],
        [0, float("nan"), 333.15, 323.15],
        [0, 30000, 323.15, 333.15],
    ],
)
def test_invalid_profile(tmp_path, bad):
    path = tmp_path / "demand.csv"
    write_demand(path, [bad])
    with pytest.raises(ValueError):
        load_demand(path, 1)


def test_coverage(tmp_path):
    path = tmp_path / "demand.csv"
    write_demand(path, [[0, 30000, 333.15, 323.15]])
    with pytest.raises(ValueError, match="coverage"):
        load_demand(path, 2)


@pytest.mark.parametrize("stratified", [False, True])
def test_profile_yaml_execution_and_reset(tmp_path, stratified):
    path = synthetic_case(tmp_path, house=True)
    source = read_yaml(path)
    if stratified:
        pytest.importorskip("thermal_energy_storage_model")
        from tests.test_thermal_system import PROJECT

        plant = read_yaml(PROJECT / "plant_stratified.yaml")
        (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
        source["initial_state"] = {"ptes": {"temperatures_deg_c": [50.0] * 5}}
        source["solver"] = {"initial_dt_s": 75.0, "max_dt_s": 75.0}
    source["demand_csv"] = "demand.csv"
    path.write_text(yaml.safe_dump(source))
    write_demand(
        tmp_path / "demand.csv",
        [
            [0, 20000, 333.15, 318.15],
            [3600, 40000, 333.15, 323.15],
            [7200, 30000, 333.15, 328.15],
        ],
    )
    runtime = build_simulation(*load_configuration(path))
    balance = runtime.run().export(tmp_path / "run")["ptes"]
    assert balance["within_tolerance"]
    assert balance["demand_energy_j"] == pytest.approx(90000 * 3600, rel=1e-10)
    times, first = runtime.scope.read()
    hours = {int(t // 3600) for t in times if t < 10800}
    assert hours == {0, 1, 2}
    obs = runtime.scope.observations
    assert {
        round(o["consumers"]["return_reference_temperature_k"], 2) for o in obs
    } == {318.15, 323.15, 328.15}
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[1], first)


def test_calendar_conservation_and_inventory():
    # A 2 W solar input, 1 W delivery, no boiler/loss; 1 W heats the store.
    times = np.array([0, 31 * 86400, 59 * 86400, 365 * 86400])
    capacity = 1e6
    channels = [
        "mean_temperature_k",
        "solar_energy_j",
        "boiler_energy_j",
        "demand_energy_j",
        "delivered_energy_j",
        "unmet_energy_j",
        "loss_energy_j",
    ]
    data = np.array(
        [
            273.15 + times / capacity,
            2 * times,
            0 * times,
            times,
            times,
            0 * times,
            0 * times,
        ]
    )
    report = calendar_report(times, channels, data, capacity, house=True)
    assert len(report["months"]) == 12
    annual = report["annual"]
    assert annual["system_residual_mwh"] == pytest.approx(0, abs=1e-15)
    assert sum(m["solar_mwh"] for m in report["months"]) == pytest.approx(
        annual["solar_mwh"]
    )
    assert annual["non_boiler_network_heat_mwh"] == annual["delivered_mwh"]
    assert annual["initial_state"]["temperatures_deg_c"] == [0]


def test_prepare_reference_monthly_normalization(tmp_path):
    import calendar
    import runpy
    from pathlib import Path

    from enersyslab.weather import WeatherHour

    root = Path(__file__).parents[1]
    prepare = runpy.run_path(root / "scripts/prepare_tempelhof_solar_70.py")[
        "prepare"
    ]
    weather = tmp_path / "weather.csv"
    with weather.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(WeatherHour.__dataclass_fields__)
        for i in range(8760):
            writer.writerow(
                [
                    i * 3600,
                    (i + 1) * 3600,
                    i * 3600 + 1800,
                    253.15 if i % 2 else 298.15,
                    0,
                    100,
                ]
            )
    assumptions = (
        root / "projects/schloss_tempelhof/inputs/tempelhof_solar_70.yaml"
    )
    metadata = prepare(weather, assumptions, tmp_path)
    rows = load_demand(tmp_path / "tempelhof_solar_70_demand.csv", 8760)
    assert sum(r.demand_power_w for r in rows) / 1e6 == pytest.approx(1289)
    assert {r.return_temperature_k for r in rows} == {318.15, 328.15}
    assert all(r.supply_temperature_k == 333.15 for r in rows)
    start = 0
    for month, target in enumerate(metadata["monthly_demand_mwh"], 1):
        end = start + calendar.monthrange(2001, month)[1] * 24
        assert sum(r.demand_power_w for r in rows[start:end]) / 1e6 == (
            pytest.approx(target)
        )
        # Weather shapes each month after independent normalization.
        assert rows[start].demand_power_w != rows[start + 1].demand_power_w
        start = end
