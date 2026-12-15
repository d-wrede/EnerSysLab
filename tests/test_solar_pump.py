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
from enersyslab.controllers import (
    solar_pump_command,
    solar_temperature_command,
)
from enersyslab.simulation import build_simulation
from enersyslab.solar import (
    Geometry,
    potential_collector_outlet,
    prepare_solar,
)
from enersyslab.weather import WeatherHour

PROJECT = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"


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
    plant["components"]["solar_pump"]["parameters"]["mass_flow_kg_per_s"] = 1.0
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    controls = Controls.model_validate(
        read_yaml(PROJECT / "controls.yaml")
    ).model_dump()
    # Isolate sampled solar controls from house-circuit modulation.
    controls["controllers"].pop("house", None)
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
    with pytest.raises(
        ValueError, match="Multiple controllers|sole charge driver"
    ):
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
    top = "top_temperature_k" if stratified else "mean_temperature_k"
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


@pytest.mark.parametrize(
    "top,expected", [(323.15, True), (353.15, False), (363.15, False)]
)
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
    # Potential outlet is about 59 C despite >20 kW yield. A hot top
    # must prevent startup even though the withdrawal layer remains cool.
    data = runtime.scope.read()[1]
    assert (
        bool(data[runtime.channels.index("solar_pump_command"), 0]) is expected
    )


def test_temperature_hysteresis_retains_memory_near_threshold():
    assert solar_temperature_command(338.15, 333.15, False, 5, 2)
    assert not solar_temperature_command(335.15, 333.15, True, 5, 2)
    for outlet in (337.9, 338.0, 337.8, 336.0, 335.2):
        assert solar_temperature_command(outlet, 333.15, True, 5, 2)
        assert not solar_temperature_command(outlet, 333.15, False, 5, 2)
    assert not solar_temperature_command(318.15, 333.15, True, 5, 2)


def test_potential_outlet_at_nominal_flow_without_running_pump():
    outlet, power = potential_collector_outlet(
        dict(aperture_area_m2=1000, optical_efficiency=1, loss_w_per_m2_k=0),
        20.9,
        313.15,
        293.15,
        1,
        4180,
    )
    assert outlet == pytest.approx(318.15)
    assert power == 20900


def test_reject_45_degree_charge_into_60_degree_top(tmp_path):
    path = pump_case(tmp_path, stratified=True, irradiance=(20.88,))
    raw = read_yaml(path)
    raw["initial_state"]["ptes"]["temperatures_k"] = [
        333.15,
        333.15,
        323.15,
        313.15,
    ]
    raw["duration_s"] = 600
    path.write_text(yaml.safe_dump(raw))
    runtime = build_simulation(*load_configuration(path)).run()
    observations = runtime.scope.observations[0]["collectors"]
    assert observations["potential_outlet_temperature_k"] == pytest.approx(
        318.15
    )
    assert observations["receiving_temperature_k"] == pytest.approx(333.15)
    assert not runtime.pump.on
    assert runtime.pump.switches == []
    assert runtime.export(tmp_path / "result")["ptes"]["solar_energy_j"] == 0


@pytest.mark.parametrize("stratified", [False, True])
def test_cold_weather_interval_blocks_flow_before_next_tick(
    tmp_path, stratified
):
    path = pump_case(tmp_path, stratified=stratified, irradiance=(300, 0))
    controls_path = tmp_path / "controls.yaml"
    controls = read_yaml(controls_path)
    controls["controllers"]["solar_pump"]["sample_period_s"] = 700
    controls_path.write_text(yaml.safe_dump(controls))
    raw = read_yaml(path)
    raw["duration_s"] = 4200
    if stratified:
        raw["initial_state"]["ptes"]["temperatures_k"] = [
            333.15,
            333.15,
            323.15,
            313.15,
        ]
    else:
        # Cooler ambient makes the zero-radiation outlet strictly colder
        # than the store, rather than equal to it.
        weather_path = tmp_path / "weather.csv"
        weather_path.write_text(
            weather_path.read_text().replace("333.15", "293.15")
        )
        prepare_solar(
            weather_path,
            tmp_path / "solar.csv",
            Geometry(
                latitude_deg=49,
                longitude_deg=10,
                tilt_deg=0,
                azimuth_deg=180,
                albedo=0.2,
            ),
        )
    path.write_text(yaml.safe_dump(raw))
    runtime = build_simulation(*load_configuration(path)).run()
    times, data = runtime.scope.read()
    solar = data[runtime.channels.index("solar_energy_j")]
    np.testing.assert_allclose(solar[times >= 3600], solar[times == 3600][0])
    assert [(s[0], s[1]) for s in runtime.pump.switches] == [(0, 1), (4200, 0)]
    balance = runtime.export(tmp_path / "result")["ptes"]
    assert balance["solar_pump_running_time_s"] == pytest.approx(
        3600, abs=1e-4
    )
    assert balance["within_tolerance"]
    for row, time in zip(runtime.scope.observations, times, strict=True):
        collector = row["collectors"]
        if collector["mass_flow_kg_per_s"] > 0:
            assert (
                collector["outlet_temperature_k"]
                >= collector["receiving_temperature_k"]
            )
        if time > 3600:
            assert collector["mass_flow_kg_per_s"] == 0


def test_temperature_thresholds_are_validated(tmp_path):
    pump_case(tmp_path)
    controls = read_yaml(tmp_path / "controls.yaml")
    pump = controls["controllers"]["solar_pump"]
    for on, off in ((2, 2), (1, 2), (5, -1), (float("nan"), 2)):
        pump.update(
            on_temperature_difference_k=on, off_temperature_difference_k=off
        )
        with pytest.raises(ValueError):
            Controls.model_validate(controls)


@pytest.mark.parametrize("height,expected", [(10.0, False), (5.0, True)])
def test_temperature_release_uses_configured_charge_inlet_height(
    tmp_path, height, expected
):
    path = pump_case(tmp_path, stratified=True, irradiance=(30,))
    plant_path = tmp_path / "plant.yaml"
    plant = read_yaml(plant_path)
    plant["components"]["ptes"]["parameters"]["charge_in_height_m"] = height
    plant_path.write_text(yaml.safe_dump(plant))
    raw = read_yaml(path)
    raw["duration_s"] = 300
    raw["initial_state"]["ptes"]["temperatures_k"] = [
        353.15,
        313.15,
        313.15,
        313.15,
    ]
    path.write_text(yaml.safe_dump(raw))
    runtime = build_simulation(*load_configuration(path)).run()
    command = runtime.scope.read()[1][
        runtime.channels.index("solar_pump_command")
    ]
    assert bool(command[0]) is expected
    receiving = runtime.scope.observations[0]["collectors"][
        "receiving_temperature_k"
    ]
    assert receiving == pytest.approx(313.15 if expected else 353.15)
