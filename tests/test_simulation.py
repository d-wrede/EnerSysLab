"""Analytical physics, YAML sizing and accepted-step/rollback regression."""

import csv
import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from pathsim import Connection
from pathsim.blocks import ODE, Scope

from enersyslab.cli import main
from enersyslab.config import load_configuration, read_yaml
from enersyslab.models import MixedWaterTank
from enersyslab.simulation import build_simulation, simulate

EXAMPLE = Path(__file__).parents[1] / "examples/thermal_loop"


def test_constant_inlet_physics():
    tank = MixedWaterTank(1.0, 1000.0, 4180.0, 10.0)
    streams = ((0.1, 353.15), (0.2, 303.15))
    temperature = 323.15
    flow, loss = tank.powers(temperature, streams, 293.15)
    assert flow == pytest.approx(-4180.0)
    assert loss == 300.0
    assert tank.derivative(temperature, streams, 293.15) == pytest.approx(
        -4480 / 4180000
    )
    # The analytical solution satisfies the ODE away from the initial state.
    time, epsilon = 1000.0, 0.01

    def exact(t):
        return tank.constant_inlet_temperature(t, temperature, streams, 293.15)

    assert (exact(time + epsilon) - exact(time - epsilon)) / (
        2 * epsilon
    ) == pytest.approx(tank.derivative(exact(time), streams, 293.15))
    assert tank.constant_inlet_temperature(
        0, temperature, streams, 293.15
    ) == (pytest.approx(temperature))


def write_case(directory, volume=1.0, ua=2.0):
    directory.mkdir()
    plant = read_yaml(EXAMPLE / "plant.yaml")
    plant["components"]["tank"]["parameters"].update(
        volume_m3=volume, ua_w_per_k=ua
    )
    (directory / "plant.yaml").write_text(yaml.safe_dump(plant))
    scenario = read_yaml(EXAMPLE / "scenarios/synthetic.yaml")
    scenario["plant"] = "plant.yaml"
    scenario["solver"] = {
        "initial_dt_s": 3600.0,
        "max_dt_s": 3600.0,
        "absolute_tolerance": 1e-9,
        "relative_tolerance": 1e-9,
    }
    path = directory / "scenario.yaml"
    path.write_text(yaml.safe_dump(scenario))
    return path


def assert_loop_analytical(runtime):
    times, data = runtime.scopes["tank"].read()
    model = runtime.models["tank"]
    initial = runtime.scenario.initial_state["tank"]["temperature_k"]
    ambient = runtime.scenario.inputs["tank"]["ambient_temperature_k"]
    equilibrium = ambient + 2000.0 / model.ua_w_per_k
    expected = equilibrium + (initial - equilibrium) * np.exp(
        -model.ua_w_per_k * times / model.capacity_j_per_k
    )
    np.testing.assert_allclose(data[0], expected, rtol=0, atol=2e-6)
    assert times[-1] == runtime.scenario.duration_s
    return data[0, -1]


def test_volume_changes_only_in_yaml_and_energy_closes(tmp_path):
    temperatures = []
    for volume in (1.0, 2.0):
        path = write_case(tmp_path / str(volume), volume)
        runtime = simulate(path)
        temperatures.append(assert_loop_analytical(runtime))
        directory = tmp_path / f"results-{volume}"
        balance = runtime.export(directory)["tank"]
        assert balance["within_tolerance"]
        assert abs(balance["residual_j"]) < balance["tolerance_j"]
        assert balance["flow_energy_j"] == pytest.approx(2000 * 3600)
        rows = list(csv.DictReader((directory / "tank.csv").open()))
        assert float(rows[0]["time_s"]) == float(rows[0]["dt_s"]) == 0
        times = np.array([float(row["time_s"]) for row in rows])
        steps = np.array([float(row["dt_s"]) for row in rows])
        np.testing.assert_allclose(np.diff(times), steps[1:])
        assert np.all(steps[1:] > 0)
    assert temperatures[0] > temperatures[1] > 323.15


def test_default_scope_records_only_accepted_adaptive_steps(tmp_path):
    path = write_case(tmp_path / "adaptive", ua=2000.0)
    runtime = build_simulation(*load_configuration(path))
    simulation = runtime.simulation
    # Plain Scope's documented default must agree with the dt-extended scope.
    plain = Scope()
    tank = next(block for block in simulation.blocks if isinstance(block, ODE))
    simulation.add_block(plain)
    simulation.add_connection(Connection(tank[0], plain))
    attempts, accepted = [], []
    original = simulation._timestep

    def observe_trial(dt, adaptive):
        before_time = simulation.time
        before_state = tank.engine.state.copy()
        outcome = original(dt, adaptive)
        attempts.append(outcome[0])
        if outcome[0]:
            accepted.append((simulation.time, dt))
        else:
            assert simulation.time == before_time
            np.testing.assert_array_equal(tank.engine.state, before_state)
        return outcome

    simulation._timestep = observe_trial
    runtime.run()
    # Ensure rejected trials actually exercise rollback.
    assert False in attempts
    assert len(accepted) > 3
    assert len({round(dt, 6) for _, dt in accepted}) > 1
    scope = runtime.scopes["tank"]
    times, data = scope.read()
    plain_times, plain_data = plain.read()
    np.testing.assert_array_equal(times, plain_times)
    np.testing.assert_array_equal(data[0], plain_data[0])
    np.testing.assert_allclose(times[1:], [time for time, _ in accepted])
    np.testing.assert_allclose(
        scope.step_sizes[1:], [dt for _, dt in accepted]
    )
    assert len(times) == len(accepted) + 1
    assert_loop_analytical(runtime)
    assert runtime.export(tmp_path / "out")["tank"]["within_tolerance"]


def test_simulate_cli(tmp_path, capsys):
    assert (
        main(
            [
                "simulate",
                str(EXAMPLE / "scenarios/synthetic.yaml"),
                "--output",
                str(tmp_path),
            ]
        )
        == 0
    )
    assert "Balance checks: OK" in capsys.readouterr().out
    balance = json.loads((tmp_path / "energy_balance.json").read_text())[
        "tank"
    ]
    assert balance["within_tolerance"]
    assert (tmp_path / "tank.csv").exists()
