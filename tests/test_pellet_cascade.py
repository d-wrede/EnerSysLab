"""Dynamic pellet acceptance: startup, staging, low load, fuel and rollback."""

import csv
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pytest
import yaml

from enersyslab.config import Controls, Plant, load_configuration, read_yaml
from enersyslab.controllers import pellet_cascade_command
from enersyslab.pellet import BoilerState, boiler_interval
from enersyslab.results import read_result_json
from enersyslab.simulation import build_simulation
from enersyslab.solar import Geometry, prepare_solar
from enersyslab.solar_routing import route_substation_network
from enersyslab.weather import WeatherHour
from tests.test_demand_profile import write_demand

PROJECT = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"


def configuration():
    plant = Plant.model_validate(
        read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    )
    controls = Controls.model_validate(
        read_yaml(PROJECT / "controls_tempelhof_solar_70.yaml")
    )
    return [
        plant.components[n].parameters for n in ("boiler", "boiler_2")
    ], controls.controllers["pellet"]


def test_start_split_abort_and_efficiency():
    parameters, _ = configuration()
    p = parameters[0]
    initial = BoilerState()
    starting, heat = boiler_interval(p, initial, 150000, 300)
    assert initial == BoilerState()
    assert starting.mode == 1 and starting.starts == 1 and heat == 0
    assert starting.fuel_energy_j == starting.start_loss_energy_j == 9e6
    aborted, _ = boiler_interval(p, starting, 0, 100)
    restarted, _ = boiler_interval(p, aborted, 150000, 100)
    assert restarted.starts == 2
    whole, _ = boiler_interval(p, initial, 150000, 1000)
    split, _ = boiler_interval(p, starting, 150000, 700)
    assert asdict(whole) == pytest.approx(asdict(split))
    assert whole.running_time_s == 400
    for power, eta in ((75000, 0.80), (250000, 0.88)):
        state, heat = boiler_interval(p, BoilerState(mode=2), power, 10)
        assert heat == power
        assert state.fuel_energy_j == pytest.approx(power * 10 / eta)


def test_cascade_hysteresis():
    parameters, control = configuration()
    off, running = BoilerState(), BoilerState(mode=2)
    assert pellet_cascade_command(parameters, (off, off), 79000, control) == (
        0,
        0,
    )
    assert pellet_cascade_command(
        parameters, (running, off), 79000, control
    ) == (79000, 0)
    assert pellet_cascade_command(
        parameters, (running, off), 259000, control
    ) == (250000, 0)
    assert pellet_cascade_command(
        parameters, (running, off), 260000, control
    ) == (185000, 75000)
    assert pellet_cascade_command(
        parameters, (running, running), 240000, control
    ) == (165000, 75000)
    assert pellet_cascade_command(
        parameters, (running, running), 230000, control
    ) == (230000, 0)
    assert pellet_cascade_command(
        parameters, (running, running), 20000, control
    ) == (0, 0)
    assert pellet_cascade_command(
        parameters, (running, running), 1000000, control
    ) == (250000, 250000)
    control.enabled = False
    assert pellet_cascade_command(
        parameters, (running, running), 400000, control
    ) == (0, 0)


@pytest.mark.parametrize(
    "overrides",
    [
        {"minimum_heat_power_w": 250000.0},
        {"start_duration_s": 0.0},
        {"start_energy_j": -1.0},
        {"minimum_load_efficiency": 1.01},
        {"nominal_efficiency": float("nan")},
    ],
)
def test_invalid_boiler_parameters(overrides):
    from enersyslab.config import DynamicBoilerParameters

    parameters, _ = configuration()
    with pytest.raises(ValueError):
        DynamicBoilerParameters.model_validate(
            dict(parameters[0], **overrides)
        )


def write_case(directory, max_dt=75.0):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "weather.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(WeatherHour.__dataclass_fields__)
        for i in range(6):
            writer.writerow(
                [i * 3600, (i + 1) * 3600, i * 3600 + 1800, 273.15, 0.0, 0.0]
            )
    prepare_solar(
        directory / "weather.csv",
        directory / "solar.csv",
        Geometry(
            latitude_deg=49.0,
            longitude_deg=10.0,
            tilt_deg=0.0,
            azimuth_deg=180.0,
            albedo=0.2,
        ),
    )
    write_demand(
        directory / "demand.csv",
        [
            [i * 3600, power, 333.15, 318.15]
            for i, power in enumerate(
                (150000, 400000, 240000, 20000, 150000, 0)
            )
        ],
    )
    source = read_yaml(PROJECT / "scenarios/tempelhof_solar_70.yaml")
    source.update(
        plant=str(PROJECT / "plant_tempelhof_solar_70.yaml"),
        controls=str(PROJECT / "controls_tempelhof_solar_70.yaml"),
        duration_s=21600.0,
        weather={"weather_csv": "weather.csv", "solar_csv": "solar.csv"},
        demand_csv="demand.csv",
        initial_state={
            "ptes": {
                "temperatures_deg_c": [20.0] * 10,
                "ground_temperature_deg_c": 10.0,
            },
            "buffer": {"temperatures_deg_c": [20.0] * 5},
        },
        solver={"initial_dt_s": max_dt, "max_dt_s": max_dt},
    )
    path = directory / "scenario.yaml"
    path.write_text(yaml.safe_dump(source))
    return path


@pytest.mark.parametrize(
    "follower,expected_powers",
    [
        (BoilerState(), (250000, 0)),
        (
            BoilerState(mode=1, start_remaining_s=30, starts=1),
            (215000, 45000),
        ),
        (BoilerState(mode=2), (185000, 75000)),
    ],
)
def test_lead_covers_actual_follower_startup_heat(
    tmp_path, follower, expected_powers
):
    pytest.importorskip("thermal_energy_storage_model")
    runtime = build_simulation(*load_configuration(write_case(tmp_path)))
    storage = runtime.storage
    storage.buffer(75)
    storage.boiler_states = (BoilerState(mode=2), follower)
    before = storage.snapshot()
    assert storage.pellet_supply(260000) == sum(expected_powers)
    states, powers = storage.pending_boilers
    assert powers == expected_powers
    for state, initial, power in zip(
        states, storage.boiler_states, powers, strict=True
    ):
        assert state.useful_energy_j - initial.useful_energy_j == power * 75
        assert state.fuel_energy_j == pytest.approx(
            state.useful_energy_j
            + state.start_loss_energy_j
            + state.combustion_loss_energy_j
        )
    assert storage.snapshot() == before
    storage.revert()
    assert storage.snapshot() == before


def test_substation_return_closes_across_follower_staging(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    plant, scenario = load_configuration(write_case(tmp_path))
    storage = build_simulation(plant, scenario).storage
    storage.buffer(75)
    storage.boiler_states = (BoilerState(mode=2), BoilerState())
    before = storage.snapshot()
    # The setpoint request stages the follower; its startup must not displace
    # the running lead while the actual-power return balance is solved.
    rates, streams = route_substation_network(
        plant,
        storage.controls,
        (310.25, 313.6, 313.6, 310.67),
        264.5,
        0,
        361000,
        333.15,
        buffer_capacity_per_second=836000,
        pellet_supply=storage.pellet_supply,
    )
    returned = rates["network_return_temperature_k"]
    supplied = rates["network_supply_temperature_k"]
    delivered = rates["delivered"]
    assert rates["pellet"] == 250000
    assert storage.pending_boilers[0][1].mode == 1
    assert storage.pending_boilers[1] == (250000, 0)
    assert delivered == pytest.approx(
        rates["ptes_discharge"] + rates["buffer_discharge"] + 250000
    )
    flow = rates["network_mass_flow_kg_per_s"]
    assert flow * 4180 * (supplied - returned) == pytest.approx(
        delivered, abs=1e-6
    )
    assert rates["network_capacity_power_w"] == pytest.approx(
        delivered, abs=1e-6
    )
    assert delivered + rates["unmet"] == 361000
    assert streams[1][1] == pytest.approx(
        returned + rates["buffer_discharge"] / (flow * 4180)
    )
    assert storage.snapshot() == before


@pytest.mark.parametrize("mode", [0, 1, 2])
@pytest.mark.parametrize("demand", [171255.67633832738, 400000.0])
def test_solar70_supply_setpoint_diagnosis(tmp_path, mode, demand):
    """Variable flow and held boiler request correct the supply diagnosis."""
    pytest.importorskip("thermal_energy_storage_model")
    plant, scenario = load_configuration(write_case(tmp_path))
    storage = build_simulation(plant, scenario).storage
    storage.buffer(75)
    storage.boiler_states = (
        BoilerState(mode=mode, start_remaining_s=300 if mode == 1 else 0),
        BoilerState(),
    )
    before = storage.snapshot()
    requests = []

    def pellet_supply(request):
        requests.append(request)
        return storage.pellet_supply(request)

    rates, _ = route_substation_network(
        plant,
        storage.controls,
        (321.0, 320.0936006787761, 320.0936006787761, 315.0132003326336),
        273.15,
        0.0,
        demand,
        333.15,
        buffer_capacity_per_second=storage.buffer_model.capacity_j_per_k / 75,
        pellet_supply=pellet_supply,
    )
    states, powers = storage.pending_boilers
    supplied = rates["network_supply_temperature_k"]
    returned = rates["network_return_temperature_k"]
    flow = rates["network_mass_flow_kg_per_s"]
    assert 0.5 <= flow < 8
    assert flow == pytest.approx(
        1.6388178658030814 if demand < 200000 else 3.888216751735177
    )
    assert rates["delivered"] == pytest.approx(
        flow * 4180 * (supplied - returned), abs=1e-6
    )
    assert rates["delivered"] + rates["unmet"] == pytest.approx(demand)
    assert states[1].mode == 0 and powers[1] == 0
    assert storage.snapshot() == before

    request = requests[-1]
    assert (
        len(requests) == 1
    )  # Actual-power fallback cannot cancel the request.
    assert request == pytest.approx(flow * 4180 * (333.15 - 320.0936006787761))
    assert rates["network_boiler_request_power_w"] == request
    assert rates["network_boiler_heat_power_w"] == sum(powers)
    assert rates["buffer_discharge"] > 0
    assert rates["ptes_discharge"] > 0
    if mode == 2:
        assert supplied == pytest.approx(333.15)
        assert rates["unmet"] == pytest.approx(0, abs=1e-6)
        assert powers == pytest.approx((request, 0))
        assert rates["network_supply_deficit_temperature_k"] == 0
    else:
        assert supplied == pytest.approx(320.0936006787761)
        assert rates["unmet"] > 0
        assert rates["network_supply_deficit_temperature_k"] > 13
        assert powers == (0, 0)
        assert states[0].mode == 1
        assert states[0].start_remaining_s == (525 if mode == 0 else 225)


def test_yaml_acceptance_and_rejected_trials(tmp_path, monkeypatch):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.tes_1d import ProbeSimulation

    plant, scenario = load_configuration(write_case(tmp_path, 5000.0))
    monkeypatch.chdir(tmp_path)
    runtime = build_simulation(plant, scenario)
    old = runtime.simulation
    runtime.simulation = ProbeSimulation(
        runtime.storage,
        old.blocks,
        old.connections,
        events=old.events,
        Solver=type(old.engine),
        log=False,
        dt=5000,
        dt_max=5000,
    )
    balances = runtime.run().export(tmp_path / "run")
    assert all(v["within_tolerance"] for v in balances.values())
    rejected = [a for a in runtime.simulation.attempts if not a["accepted"]]
    assert rejected and all(a["before"] == a["after"] for a in rejected)
    _, first = runtime.scope.read()
    summary = read_result_json(tmp_path / "run/routing_summary.json")
    assert summary["boilers"]["boiler"]["starts"] == 2
    assert summary["boilers"]["boiler_2"]["starts"] == 1
    assert summary["boilers"]["boiler"]["useful_energy_j"] > 0
    assert summary["boilers"]["boiler_2"]["useful_energy_j"] > 0
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[1], first)


def test_resolved_start_states_and_small_load(tmp_path, monkeypatch):
    pytest.importorskip("thermal_energy_storage_model")
    plant, scenario = load_configuration(write_case(tmp_path))
    monkeypatch.chdir(tmp_path)
    runtime = build_simulation(plant, scenario).run()
    times, data = runtime.scope.read()

    def values(name):
        return data[runtime.storage.channels.index(name)]

    lead, follower = values("boiler_mode"), values("boiler_2_mode")
    assert 1 in lead and 2 in lead and 1 in follower and 2 in follower
    assert np.all(lead[(times > 10800) & (times <= 14400)] == 0)
    assert np.all(follower[(times > 10800) & (times <= 14400)] == 0)
    assert np.all(follower[(times > 600) & (times <= 3600)] == 0)
    balances = runtime.export(tmp_path / "run")
    assert all(v["within_tolerance"] for v in balances.values())
    summary = read_result_json(tmp_path / "run/routing_summary.json")
    lead_result = summary["boilers"]["boiler"]
    follower_result = summary["boilers"]["boiler_2"]
    assert lead_result["starts"] == 2
    assert follower_result["starts"] == 1
    assert lead_result["running_time_s"] == 13200
    assert follower_result["running_time_s"] == 6600
    assert lead_result["useful_energy_j"] == pytest.approx(665 * 3.6e6)
    assert follower_result["useful_energy_j"] == pytest.approx(200 * 3.6e6)
    assert lead_result["fuel_energy_j"] == pytest.approx(2843676461.23233)
    assert follower_result["fuel_energy_j"] == pytest.approx(894883561.64384)
    assert summary["unmet"] == pytest.approx(0.095)


@pytest.mark.parametrize("variable", [False, True])
@pytest.mark.parametrize("enabled", [False, True])
def test_actual_cascade_rating_and_enable_limit(tmp_path, variable, enabled):
    pytest.importorskip("thermal_energy_storage_model")
    plant, scenario = load_configuration(write_case(tmp_path))
    if not variable:
        pump = plant.components["network_supply_pump"].parameters
        pump["minimum_mass_flow_kg_per_s"] = None
        pump["maximum_mass_flow_kg_per_s"] = None
    storage = build_simulation(plant, scenario).storage
    storage.controls.controllers["pellet"].enabled = enabled
    storage.buffer(75)
    storage.boiler_states = (BoilerState(mode=2), BoilerState(mode=2))
    before = storage.snapshot()
    rates, _ = route_substation_network(
        plant,
        storage.controls,
        (293.15,) * 4,
        273.15,
        0,
        900000,
        333.15,
        buffer_capacity_per_second=836000,
        pellet_supply=storage.pellet_supply,
    )
    assert rates["network_mass_flow_kg_per_s"] == 8
    assert rates["network_boiler_request_power_w"] > 500000
    assert rates["pellet"] == (500000 if enabled else 0)
    assert rates["network_supply_temperature_k"] < 333.15
    assert rates["unmet"] == pytest.approx(900000 - rates["pellet"])
    assert rates["network_supply_deficit_temperature_k"] > 0
    assert storage.snapshot() == before
