"""Sampled pump ownership, weather ordering and transactional replay."""

import csv
from pathlib import Path

import numpy as np
import pytest
import yaml

from enersyslab.config import (
    Controls,
    Plant,
    Scenario,
    load_configuration,
    read_yaml,
)
from enersyslab.controllers import solar_pump_command
from enersyslab.simulation import build_simulation
from enersyslab.solar import Geometry, prepare_solar
from enersyslab.weather import WeatherHour

PROJECT = Path(__file__).parents[1] / "projects/schloss_tempelhof"


def pump_case(
    tmp_path, *, stratified=False, irradiance=None, temperature=333.15
):
    if stratified:
        pytest.importorskip("thermal_energy_storage_model")
    name = "plant_stratified.yaml" if stratified else "plant.yaml"
    plant = Plant.model_validate(read_yaml(PROJECT / name)).model_dump(
        by_alias=True
    )
    plant["components"]["ptes"]["parameters"].update(
        volume_m3=1e4, ua_w_per_k=0.0
    )
    if stratified:
        plant["components"]["ptes"]["parameters"]["layers"] = 4
    plant["components"]["collectors"]["parameters"].update(
        aperture_area_m2=1000.0, optical_efficiency=1.0, loss_w_per_m2_k=0.001
    )
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    controls = Controls.model_validate(
        read_yaml(PROJECT / "controls.yaml")
    ).model_dump()
    controls["controllers"]["solar_pump"].update(
        sample_period_s=300.0, on_power_kw=20.0, off_power_kw=5.0
    )
    (tmp_path / "controls.yaml").write_text(yaml.safe_dump(controls))
    irradiance = (
        (0, 30, 15, 4, 15, 30, 0) if irradiance is None else irradiance
    )
    with (tmp_path / "weather.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(WeatherHour.__dataclass_fields__)
        for i, value in enumerate(irradiance):
            writer.writerow(
                [i * 3600, (i + 1) * 3600, i * 3600 + 1800, 333.15, 0.0, value]
            )
    prepare_solar(
        tmp_path / "weather.csv",
        tmp_path / "solar.csv",
        Geometry(
            latitude_deg=49.0,
            longitude_deg=10.0,
            tilt_deg=0.0,
            azimuth_deg=180.0,
            albedo=0.2,
        ),
    )
    scenario = Scenario.model_validate(
        read_yaml(PROJECT / "scenarios/try_typical.yaml")
    ).model_dump()
    scenario.update(
        plant="plant.yaml",
        controls="controls.yaml",
        duration_s=len(irradiance) * 3600.0,
        weather={"weather_csv": "weather.csv", "solar_csv": "solar.csv"},
        initial_state={
            "ptes": {"temperatures_k": [temperature] * 4}
            if stratified
            else {"temperature_k": temperature}
        },
        solver={
            "initial_dt_s": 5000.0,
            "max_dt_s": 5000.0,
            "absolute_tolerance": 1e-8,
            "relative_tolerance": 1e-8,
        },
    )
    path = tmp_path / "scenario.yaml"
    path.write_text(yaml.safe_dump(scenario))
    return path


def test_pure_hysteresis_thresholds_and_memory():
    assert solar_pump_command(20000, False, 20000, 5000)
    assert solar_pump_command(15000, True, 20000, 5000)
    assert not solar_pump_command(15000, False, 20000, 5000)
    assert not solar_pump_command(5000, True, 20000, 5000)
    assert not solar_pump_command(0, False, 20000, 5000)


@pytest.mark.parametrize("stratified", [False, True])
def test_sampled_pump_events_rollback_and_replay(tmp_path, stratified):
    path = pump_case(tmp_path, stratified=stratified)
    runtime = build_simulation(*load_configuration(path))
    if stratified:
        # A coincident tick must observe new radiation in either event order.
        runtime.simulation.events.reverse()
    original = runtime.simulation._timestep
    rejected = []

    def observed(*args, **kwargs):
        before = runtime.pump.on, list(runtime.pump.switches)
        result = original(*args, **kwargs)
        if not result[0]:
            rejected.append(result)
            assert (runtime.pump.on, runtime.pump.switches) == before
        return result

    runtime.simulation._timestep = observed
    runtime.run()
    assert rejected
    switches = list(runtime.pump.switches)
    assert [(s[0], s[1]) for s in switches] == [
        (3600, 1),
        (10800, 0),
        (18000, 1),
        (21600, 0),
    ]
    times, data = runtime.scope.read()
    index = {name: i for i, name in enumerate(runtime.channels)}
    commands = data[index["solar_pump_command"]]
    flow = data[index["solar_mass_flow_kg_per_s"]]
    np.testing.assert_array_equal(flow, commands * runtime.pump.nominal_flow)
    # Endpoint command is right-continuous; the completed interval still
    # integrates the old command and the old radiation.
    solar = data[index["solar_energy_j"]]
    start = int(np.argmin(abs(times - 3600)))
    assert times[start] == pytest.approx(3600)
    assert solar[start] == 0
    assert commands[start] == 1
    assert solar[start + 1] > 0
    assert commands[0] == 0
    assert np.all(solar[times <= 3600] == 0)
    # During both off periods there is neither circulation nor solar input.
    for left, right in ((10800, 18000), (21600, 25200)):
        mask = (times >= left) & (times <= right)
        np.testing.assert_allclose(solar[mask], solar[mask][0], atol=1e-5)
    balances = runtime.export(tmp_path / "result")
    assert balances["ptes"]["within_tolerance"]
    with (tmp_path / "result/solar_pump_switches.csv").open() as stream:
        exported = list(csv.DictReader(stream))
    assert [float(row["time_s"]) for row in exported] == [
        s[0] for s in switches
    ]
    runtime.run()
    assert runtime.pump.switches == switches
    np.testing.assert_array_equal(runtime.scope.read()[0], times)
    np.testing.assert_array_equal(runtime.scope.read()[1], data)


@pytest.mark.parametrize("stratified", [False, True])
@pytest.mark.parametrize(
    "temperature,expected", [(333.15, True), (363.15, False)]
)
def test_initial_sun_and_storage_temperature_limit(
    tmp_path, stratified, temperature, expected
):
    path = pump_case(
        tmp_path,
        stratified=stratified,
        irradiance=(100,),
        temperature=temperature,
    )
    runtime = build_simulation(*load_configuration(path)).run()
    _, data = runtime.scope.read()
    command = data[runtime.channels.index("solar_pump_command")]
    assert bool(command[0]) is expected
    if not expected:
        assert runtime.pump.switches == []
        assert np.all(command == 0)
        assert np.all(data[runtime.channels.index("solar_energy_j")] == 0)


def test_invalid_pump_thresholds_and_actuator(tmp_path):
    path = pump_case(tmp_path)
    plant, _ = load_configuration(path)
    raw = Controls.model_validate(
        read_yaml(tmp_path / "controls.yaml")
    ).model_dump()
    control = raw["controllers"]["solar_pump"]
    control["off_power_kw"] = control["on_power_kw"]
    with pytest.raises(ValueError, match="below on"):
        Controls.model_validate(raw)
    control["off_power_kw"] = 5.0
    for value in (0.0, float("nan"), float("inf")):
        control["sample_period_s"] = value
        with pytest.raises(ValueError):
            Controls.model_validate(raw)
    control["sample_period_s"] = 300.0
    control["actuator"] = "load_pump"
    with pytest.raises(ValueError, match="sole charge driver"):
        Controls.model_validate(raw).validate_for(plant)


@pytest.mark.parametrize("stratified", [False, True])
def test_running_pump_stops_as_temperature_taper_removes_useful_heat(
    tmp_path, stratified
):
    path = pump_case(
        tmp_path, stratified=stratified, irradiance=(100,), temperature=362.15
    )
    plant = read_yaml(tmp_path / "plant.yaml")
    plant["components"]["ptes"]["parameters"]["volume_m3"] = 1.0
    plant["components"]["consumers"]["parameters"]["base_demand_w"] = 0.0
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    runtime = build_simulation(*load_configuration(path)).run()
    assert runtime.pump.switches[0][0:2] == (0, 1)
    assert runtime.pump.switches[1][1] == 0
    assert runtime.pump.switches[1][3] <= 5000
    _, data = runtime.scope.read()
    top = "top_temperature_k" if stratified else "temperature_k"
    temperatures = data[runtime.channels.index(top)]
    if stratified:
        # The taper is held from the interval start, so a coarse external
        # step can overshoot. Once observed, the limit prevents more heat;
        # it is not an implicit endpoint thermostat for the stratified path.
        solar = data[runtime.channels.index("solar_energy_j")]
        above_limit = temperatures[:-1] >= 363.15
        assert np.any(above_limit)
        np.testing.assert_allclose(np.diff(solar)[above_limit], 0, atol=1e-6)
    else:
        assert np.max(temperatures) <= 363.15 + 1e-6
    assert runtime.export(tmp_path / "taper")["ptes"]["within_tolerance"]
    assert not runtime.pump.on


def test_weather_update_waits_for_next_controller_tick(tmp_path):
    path = pump_case(tmp_path)
    controls_path = tmp_path / "controls.yaml"
    controls = read_yaml(controls_path)
    controls["controllers"]["solar_pump"]["sample_period_s"] = 700.0
    controls_path.write_text(yaml.safe_dump(controls))
    runtime = build_simulation(*load_configuration(path)).run()
    assert [(s[0], s[1]) for s in runtime.pump.switches] == [
        (4200, 1),
        (11200, 0),
        (18200, 1),
        (21700, 0),
    ]


@pytest.mark.parametrize("top,expected", [(353.15, True), (363.15, False)])
def test_stratified_control_uses_withdrawal_and_top_separately(
    tmp_path, top, expected
):
    path = pump_case(tmp_path, stratified=True, irradiance=(10,))
    plant = read_yaml(tmp_path / "plant.yaml")
    plant["components"]["collectors"]["parameters"]["loss_w_per_m2_k"] = 3.5
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    raw = read_yaml(path)
    raw["duration_s"] = 600.0
    raw["initial_state"]["ptes"]["temperatures_k"] = [
        top,
        343.15,
        323.15,
        313.15,
    ]
    path.write_text(yaml.safe_dump(raw))
    runtime = build_simulation(*load_configuration(path)).run()
    # Bottom withdrawal is cooler than ambient, yielding >20 kW at only
    # 10 W/m2. Mean temperature would not enable pumping. Top at the limit
    # must still prevent startup even though lower layers remain cool.
    data = runtime.scope.read()[1]
    assert (
        bool(data[runtime.channels.index("solar_pump_command"), 0]) is expected
    )
