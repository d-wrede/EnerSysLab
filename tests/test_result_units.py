"""Physical examples verify display files and their SI read boundary."""

import csv
import json
from pathlib import Path

import numpy as np
import pytest

from enersyslab.config import load_configuration
from enersyslab.demand import load_demand
from enersyslab.plotting import load_run, prepare_curves
from enersyslab.results import channel_metadata, write_manifest, write_trace
from enersyslab.simulation import build_simulation
from enersyslab.weather import WeatherProvider

EXAMPLE = (
    Path(__file__).parents[1]
    / "examples/thermal_loop/scenarios/synthetic.yaml"
)


def test_physical_export_in_display_units_and_si_readback(tmp_path):
    runtime = build_simulation(*load_configuration(EXAMPLE)).run()
    balance = runtime.export(tmp_path)["tank"]
    saved = json.loads((tmp_path / "energy_balance.json").read_text())["tank"]
    assert saved["flow_energy_kwh"] == pytest.approx(2)
    assert saved["flow_energy_kwh"] * 3.6e6 == balance["flow_energy_j"]
    assert saved["tolerance_kwh"] * 3.6e6 == pytest.approx(
        balance["tolerance_j"]
    )
    with (tmp_path / "tank.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert float(rows[0]["mean_temperature_deg_c"]) == pytest.approx(50)
    assert float(rows[-1]["flow_energy_kwh"]) == pytest.approx(2)
    with (tmp_path / "heater.csv").open() as stream:
        assert float(next(csv.DictReader(stream))["heat_power_kw"]) == 6
    manifest, balances, traces = load_run(tmp_path)
    assert manifest["result_version"] == "2.0"
    assert balances["tank"]["flow_energy_j"] == pytest.approx(7_200_000)
    tank = next(t for t in traces if t.name == "tank")
    times, data = runtime.scopes["tank"].read()
    np.testing.assert_array_equal(tank.times, times)
    np.testing.assert_allclose(tank.data["mean_temperature_k"], data[0])
    np.testing.assert_allclose(tank.data["flow_energy_j"], data[1])
    curves = prepare_curves(tank)
    power = next(
        c for c in curves if c.channel == "flow_energy_j:interval_mean"
    )
    np.testing.assert_allclose(power.values, 2)
    assert power.unit == "kW"


def test_nested_temperature_metadata_and_differences(tmp_path):
    fields = [
        "ground_layer_0_cell_0_temperature_k",
        "supply_deficit_temperature_k",
    ]
    write_trace(
        tmp_path / "tank.csv",
        [0, 60],
        [0, 60],
        fields,
        [[283.15, 288.15], [0, 5]],
    )
    write_manifest(
        tmp_path,
        {
            "result_version": "2.0",
            "results": {
                "tank": {
                    "file": "tank.csv",
                    "channels": {c: channel_metadata(c) for c in fields},
                    "ground": {"channels": [[fields[0]]]},
                }
            },
        },
    )
    (tmp_path / "energy_balance.json").write_text("{}")
    raw = json.loads((tmp_path / "manifest.json").read_text())
    result = raw["results"]["tank"]
    assert result["ground"]["channels"] == [
        ["ground_layer_0_cell_0_temperature_deg_c"]
    ]
    assert (
        result["channels"]["ground_layer_0_cell_0_temperature_deg_c"]["unit"]
        == "°C"
    )
    _, _, traces = load_run(tmp_path)
    curves = prepare_curves(traces[0])
    difference = next(c for c in curves if c.channel == fields[1])
    np.testing.assert_array_equal(difference.values, [0, 5])
    assert difference.unit == "K"


@pytest.mark.parametrize("modern", [False, True])
def test_demand_and_weather_csv_boundaries(tmp_path, modern):
    demand = tmp_path / "demand.csv"
    demand.write_text(
        (
            "interval_start_s,demand_power_kw,"
            "supply_temperature_deg_c,return_temperature_deg_c\n"
            "0,100,60,45\n"
        )
        if modern
        else (
            "interval_start_s,demand_power_w,"
            "supply_temperature_k,return_temperature_k\n"
            "0,100000,333.15,318.15\n"
        )
    )
    row = load_demand(demand, 1)[0]
    assert row.demand_power_w == 100_000
    assert row.supply_temperature_k == 333.15
    assert row.return_temperature_k == 318.15
    weather = tmp_path / "weather.csv"
    weather.write_text(
        "interval_start_s,interval_end_s,temperature_time_s,"
        + ("temperature_deg_c" if modern else "temperature_k")
        + ",direct_horizontal_w_per_m2,diffuse_horizontal_w_per_m2\n"
        + "0,3600,1800,"
        + ("-10" if modern else "263.15")
        + ",100,50\n"
    )
    assert WeatherProvider.from_csv(weather).at(0).temperature_k == 263.15
