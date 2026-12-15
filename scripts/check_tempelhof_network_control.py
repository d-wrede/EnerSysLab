"""Short synthetic YAML runs for coupled Solar70 pump and boiler control."""

import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml

from enersyslab.config import read_yaml
from enersyslab.results import read_trace
from enersyslab.solar import Geometry, prepare_solar
from enersyslab.weather import WeatherHour

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "tests/fixtures/tempelhof_legacy"


def run_case(output, demands, ptes_temperature, buffer_temperature):
    """Prepare synthetic inputs and run the supported YAML entry point."""
    output.mkdir(parents=True, exist_ok=True)
    with (output / "weather.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(WeatherHour.__dataclass_fields__)
        for i in range(len(demands)):
            writer.writerow(
                [i * 3600, (i + 1) * 3600, i * 3600 + 1800, 273.15, 0, 0]
            )
    prepare_solar(
        output / "weather.csv",
        output / "solar.csv",
        Geometry(
            latitude_deg=49,
            longitude_deg=10,
            tilt_deg=0,
            azimuth_deg=180,
            albedo=0.2,
        ),
    )
    with (output / "demand.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "interval_start_s",
                "demand_power_w",
                "supply_temperature_k",
                "return_temperature_k",
            ]
        )
        for i, demand in enumerate(demands):
            writer.writerow([i * 3600, demand, 333.15, 318.15])
    scenario = read_yaml(PROJECT / "scenarios/tempelhof_solar_70.yaml")
    scenario.update(
        plant=str(PROJECT / "plant_tempelhof_solar_70.yaml"),
        controls=str(PROJECT / "controls_tempelhof_solar_70.yaml"),
        duration_s=len(demands) * 3600,
        weather={"weather_csv": "weather.csv", "solar_csv": "solar.csv"},
        demand_csv="demand.csv",
        initial_state={
            "ptes": {
                "temperatures_deg_c": [ptes_temperature] * 10,
                "ground_temperature_deg_c": 30.0,
            },
            "buffer": {"temperatures_deg_c": [buffer_temperature] * 5},
        },
    )
    path = output / "scenario.yaml"
    path.write_text(yaml.safe_dump(scenario, sort_keys=False))
    subprocess.run(
        [
            sys.executable,
            "-m",
            "enersyslab",
            "simulate",
            str(path),
            "--output",
            str(output / "run"),
        ],
        check=True,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
    )
    trace = {
        k: v[1:] for k, v in read_trace(output / "run/consumers.csv").items()
    }
    balances = json.loads((output / "run/energy_balance.json").read_text())
    assert all(v["within_tolerance"] for v in balances.values()), balances
    summary = json.loads((output / "run/routing_summary.json").read_text())
    active = trace["mass_flow_kg_per_s"] > 0
    assert np.all(trace["mass_flow_kg_per_s"][active] >= 0.5)
    assert np.all(trace["mass_flow_kg_per_s"][active] <= 8)
    report = []
    for i, demand in enumerate(demands):
        mask = (trace["time_s"] > i * 3600) & (
            trace["time_s"] <= (i + 1) * 3600
        )
        hour = {k: v[mask] for k, v in trace.items()}
        report.append(
            dict(
                demand_kw=demand / 1000,
                flow_kg_per_s=float(hour["mass_flow_kg_per_s"][-1]),
                final_supply_deg_c=float(
                    hour["supply_temperature_k"][-1] - 273.15
                ),
                final_return_deg_c=float(
                    hour["return_temperature_k"][-1] - 273.15
                ),
                final_request_kw=float(
                    hour["boiler_request_power_w"][-1] / 1000
                ),
                final_boiler_kw=float(hour["boiler_heat_power_w"][-1] / 1000),
                unmet_heat_kwh=float(
                    sum(hour["unmet_power_w"] * hour["dt_s"]) / 3.6e6
                ),
                below_setpoint_s=float(
                    sum(
                        hour["dt_s"][
                            (hour["mass_flow_kg_per_s"] > 0)
                            & (hour["supply_deficit_temperature_k"] > 1e-6)
                        ]
                    )
                ),
            )
        )
    assert summary["unmet_heat_kwh"] > 0
    assert np.isclose(
        summary["unmet_heat_kwh"], sum(row["unmet_heat_kwh"] for row in report)
    )
    assert summary["supply_below_setpoint_time_s"] == sum(
        row["below_setpoint_s"] for row in report
    )
    return trace, report


def check(output):
    output = output.resolve()
    warm, warm_report = run_case(
        output / "warm",
        [171255.67633832738, 400000, 1000, 0],
        46.9436006787761,
        41.8632003326336,
    )
    first = warm[0]
    assert abs(first["mass_flow_kg_per_s"] - 1.6388178658030814) < 1e-9
    assert first["boiler_request_power_w"] > 80000
    assert first["boiler_heat_power_w"] == 0
    assert first["supply_temperature_k"] < 333.15
    assert abs(warm_report[0]["final_supply_deg_c"] - 60) < 1e-6
    assert abs(warm_report[1]["final_supply_deg_c"] - 60) < 1e-6
    assert warm_report[2]["flow_kg_per_s"] == 0.5
    assert warm_report[2]["unmet_heat_kwh"] < 1e-6
    assert warm_report[2]["below_setpoint_s"] == 3600
    assert warm_report[3]["flow_kg_per_s"] == 0
    assert warm_report[3]["below_setpoint_s"] == 0
    cold, cold_report = run_case(output / "cold", [900000], 20, 20)
    assert np.all(cold["mass_flow_kg_per_s"] == 8)
    assert cold_report[0]["final_request_kw"] > 500
    assert cold_report[0]["final_boiler_kw"] == 500
    assert cold_report[0]["final_supply_deg_c"] < 60
    report = dict(warm=warm_report, cold=cold_report)
    (output / "check.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    check(ROOT / "results/tempelhof_solar_70/network-control-check")
