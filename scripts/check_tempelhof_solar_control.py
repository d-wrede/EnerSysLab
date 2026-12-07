"""Reproducible five-hour synthetic check with the current Tempelhof state.

Run with ``uv run --locked --extra tes-1d python
scripts/check_tempelhof_solar_control.py``. Generated inputs and reports stay
under results; the annual configuration and prepared weather are untouched.
"""

import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml

from enersyslab.config import read_yaml
from enersyslab.solar import Geometry, prepare_solar
from enersyslab.weather import WeatherHour

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "projects/schloss_tempelhof"


def check(output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    irradiance = [800, 250, 250, 140, 0]
    demands = [100000, 100000, 0, 0, 100000]
    with (output / "weather.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(WeatherHour.__dataclass_fields__)
        for i, poa in enumerate(irradiance):
            writer.writerow(
                [i * 3600, (i + 1) * 3600, i * 3600 + 1800, 293.15, 0, poa]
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
    source = read_yaml(PROJECT / "scenarios/tempelhof_direct_buffer.yaml")
    source.update(
        plant=str(PROJECT / "plant_tempelhof_direct_buffer.yaml"),
        controls=str(PROJECT / "controls_tempelhof_direct_buffer.yaml"),
        duration_s=18000,
        weather={"weather_csv": "weather.csv", "solar_csv": "solar.csv"},
        demand_csv="demand.csv",
    )
    path = output / "scenario.yaml"
    path.write_text(yaml.safe_dump(source, sort_keys=False))
    # Use the same supported YAML entry point as an ordinary project run.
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
    )
    control = np.genfromtxt(
        output / "run/solar_control.csv", delimiter=",", names=True
    )
    dispatch = np.genfromtxt(
        output / "run/thermal_dispatch.csv", delimiter=",", names=True
    )
    ptes = np.genfromtxt(output / "run/ptes.csv", delimiter=",", names=True)
    state = source["initial_state"]["ptes"]
    for i, temperature in enumerate(state["temperatures_deg_c"]):
        assert ptes[f"layer_{i}_temperature_k"][0] == temperature + 273.15
    for i, row in enumerate(state["ground_temperatures_deg_c"]):
        for j, temperature in enumerate(row):
            assert ptes[f"ground_layer_{i}_cell_{j}_temperature_k"][0] == (
                temperature + 273.15
            )
    report = []
    for i, poa in enumerate(irradiance):
        selected = (control["time_s"] > i * 3600) & (
            control["time_s"] <= (i + 1) * 3600
        )
        row = dict(hour=i, irradiance_w_per_m2=poa)
        for field in ("existing", "new"):
            flow = control[f"{field}_mass_flow_kg_per_s"][selected]
            row[f"{field}_flow_min_kg_per_s"] = float(min(flow))
            row[f"{field}_flow_max_kg_per_s"] = float(max(flow))
            for mode in ("direct", "charge"):
                powers = dispatch[f"{field}_{mode}_power_w"][selected]
                dt = dispatch["dt_s"][selected]
                row[f"{field}_{mode}_kwh"] = float(sum(powers * dt) / 3.6e6)
                active = powers > 1e-5
                if any(active):
                    outlet = control[f"{field}_{mode}_outlet_temperature_k"][
                        selected
                    ][active]
                    if mode == "direct":
                        assert min(outlet) >= 335.15 - 1e-9
                    else:
                        receiver = (
                            ptes["buffer_temperature_k"][:-1]
                            if field == "existing"
                            else ptes["layer_0_temperature_k"][:-1]
                        )
                        assert np.all(
                            outlet >= receiver[selected[1:]][active] + 5 - 1e-9
                        )
                    row[f"{field}_{mode}_minimum_outlet_deg_c"] = float(
                        min(outlet) - 273.15
                    )
        report.append(row)
    for field in ("existing", "new"):
        assert report[1][f"{field}_direct_kwh"] > 0
        assert (
            0
            < report[1][f"{field}_flow_max_kg_per_s"]
            < (report[0][f"{field}_flow_max_kg_per_s"])
        )
        assert report[2][f"{field}_charge_kwh"] > 0
        assert report[3][f"{field}_charge_kwh"] == 0
        assert report[3][f"{field}_flow_max_kg_per_s"] == 0
    balances = json.loads((output / "run/energy_balance.json").read_text())
    assert all(value["within_tolerance"] for value in balances.values())
    result = dict(hours=report, energy_balance=balances)
    (output / "check.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    check(ROOT / "results/tempelhof_direct_buffer/control-check")
