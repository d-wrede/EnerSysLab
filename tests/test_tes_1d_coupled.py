"""Optional two-circuit energy, feedback, rejection and replay checks."""

import copy
from pathlib import Path

import numpy as np
import pytest
import yaml

pytest.importorskip("thermal_energy_storage_model")

from pathsim import Connection, Simulation  # noqa: E402
from pathsim.solvers import RKBS32  # noqa: E402

from enersyslab.adapters.tes_1d_coupled import (  # noqa: E402
    TwoCircuitStorage,
)
from enersyslab.config import Water, load_configuration, read_yaml  # noqa: E402
from enersyslab.simulation import AcceptedScope, build_simulation  # noqa: E402
from tests.test_thermal_system import synthetic_case  # noqa: E402

PROJECT = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"


@pytest.mark.parametrize("feedback", [False, True])
@pytest.mark.parametrize("dt", [2.0, 1.0, 0.5])
@pytest.mark.parametrize(
    "charge,discharge", [(0.5, 0), (0, 0.3), (0.5, 0.3), (0.5, 0.5)]
)
def test_coupled_streams_match_independent_external_replay(
    charge, discharge, dt, feedback
):
    p = read_yaml(PROJECT / "plant_stratified.yaml")["components"]["ptes"][
        "parameters"
    ]
    p.update(
        volume_m3=0.001,
        height_m=0.2,
        layers=4,
        charge_in_height_m=0.2,
        charge_out_height_m=0.0,
        discharge_in_height_m=0.0,
        discharge_out_height_m=0.2,
        ua_w_per_k=0.5,
    )
    water = Water(density_kg_per_m3=1000.0, specific_heat_j_per_kg_k=4180.0)
    observed = []

    def circuit(outlets):
        if feedback:
            # Zero-capacity source and a consumer whose extraction depends
            # on available supply temperature, both fed by current means.
            solar = 500.0 if charge else 0.0
            delivered = discharge * 4180 * max(outlets[1] - 303.15, 0) * 0.2
            hot = (
                outlets[0] + solar / (charge * 4180) if charge else outlets[0]
            )
            cold = (
                outlets[1] - delivered / (discharge * 4180)
                if discharge
                else outlets[1]
            )
        else:
            hot, cold = 353.15, 303.15
            solar = charge * 4180 * (hot - outlets[0])
            delivered = discharge * 4180 * (outlets[1] - cold)
        return solar, delivered, hot, cold

    def boundary(time, top, outlets):
        observed.append((time, top, tuple(outlets)))
        solar, delivered, hot, cold = circuit(outlets)
        return (
            (solar, 0, delivered, delivered, 0),
            ((charge, hot), (discharge, cold)),
            100.0,
        )

    storage = TwoCircuitStorage(
        p, water, [343.15, 333.15, 323.15, 313.15], 293.15, boundary
    )
    reference = copy.deepcopy(storage.model)
    state = storage.committed.copy()
    initial_energy = reference.get_stored_energy(state)
    scope = AcceptedScope()
    simulation = Simulation(
        [storage, scope],
        [
            Connection(storage[i], scope[i])
            for i in range(len(storage.channels))
        ],
        Solver=RKBS32,
        dt=dt,
        dt_max=dt,
        log=False,
    )
    simulation.run(4.0)
    times, data = scope.read()
    index = {name: i for i, name in enumerate(storage.channels)}
    charge_energy = discharge_energy = losses = 0.0
    for column, dt in enumerate(scope.step_sizes[1:], 1):
        prior = state.copy()
        from thermal_energy_storage_model import StorageInputs

        used = [row for row in observed if row[0] == times[column - 1]][-1]
        _, _, hot, cold = circuit(used[2])
        inputs = StorageInputs.two_port(
            m_dot_charge=charge,
            T_charge_in=hot - 273.15,
            m_dot_discharge=discharge,
            T_discharge_in=cold - 273.15,
            height=0.2,
            T_ambient=20.0,
        )
        result = reference.step(state, dt, inputs)
        state = result.state
        np.testing.assert_allclose(
            data[-4:, column], state.temperatures + 273.15, rtol=0, atol=1e-10
        )
        # Final circuit evaluation uses solved interval means; top control
        # still observes the committed initial layer.
        assert used[1] == prior.T_top + 273.15
        means = {
            port.label: t
            for port, t in zip(
                inputs.ports, result.port_temperatures, strict=True
            )
        }
        if charge:
            charge_energy += (
                dt * charge * 4180 * (hot - 273.15 - means["charge_out"])
            )
        if discharge:
            discharge_energy += (
                dt
                * discharge
                * 4180
                * (cold - 273.15 - means["discharge_out"])
            )
        losses += dt * result.Q_loss
        stored = reference.get_stored_energy(state)
        assert data[index["charge_flow_energy_j"], column] == pytest.approx(
            charge_energy, abs=1e-6
        )
        assert data[index["discharge_flow_energy_j"], column] == pytest.approx(
            discharge_energy, abs=1e-6
        )
        assert stored - initial_energy - charge_energy - discharge_energy + (
            losses
        ) == pytest.approx(0, abs=1e-6)
        # Independently calculate circuit/port mismatch and header mixing
        # where inlet and outlet share a cell and internal substeps are active.
        circuit_charge = data[index["solar_energy_j"], column]
        circuit_discharge = -data[index["delivered_energy_j"], column]
        assert data[index["charge_interface_energy_j"], column] == (
            pytest.approx(charge_energy - circuit_charge, abs=1e-6)
        )
        assert data[index["discharge_interface_energy_j"], column] == (
            pytest.approx(discharge_energy - circuit_discharge, abs=1e-6)
        )
        for name in ("charge", "discharge"):
            assert (
                abs(data[index[f"{name}_interface_energy_j"], column]) < 1e-6
            )
            assert (
                data[index[f"{name}_interface_absolute_energy_j"], column]
                < 1e-6
            )
        system = (
            stored
            - initial_energy
            - circuit_charge
            - circuit_discharge
            + losses
        )
        assert system == pytest.approx(0, abs=1e-6)
        for i, name in enumerate(("charge_out", "discharge_out")):
            if name in means:
                assert used[2][i] == pytest.approx(
                    means[name] + 273.15, abs=1e-10
                )
    if charge and discharge:
        # Shared-header outflow genuinely differs from the layer observation.
        first = [row for row in observed if row[0] == 0][-1]
        assert abs(first[2][1] - 343.15) > 0.1
    simulation.run(4.0, reset=True)
    np.testing.assert_array_equal(scope.read()[0], times)
    np.testing.assert_array_equal(scope.read()[1], data)


def weather_runtime(tmp_path):
    path = synthetic_case(tmp_path)
    raw = read_yaml(PROJECT / "plant_stratified.yaml")
    raw["components"]["ptes"]["parameters"].update(
        volume_m3=10.0, layers=4, ua_w_per_k=2000.0
    )
    for pump in ("solar_pump", "load_pump"):
        raw["components"][pump]["parameters"]["mass_flow_kg_per_s"] = 0.1
    raw["components"]["collectors"]["parameters"]["aperture_area_m2"] = 1.0
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(raw))
    config = read_yaml(path)
    config["initial_state"]["ptes"] = {
        "temperatures_deg_c": [70.0, 60.0, 50.0, 40.0]
    }
    path.write_text(yaml.safe_dump(config))
    runtime = build_simulation(*load_configuration(path))
    return runtime


def test_weather_coupling_rejects_restores_events_and_reset(tmp_path):
    runtime = weather_runtime(tmp_path)
    storage = runtime.storage
    attempts = []
    original = runtime.simulation._timestep

    def timestep(*args, **kwargs):
        before = storage.snapshot()
        calls = storage.calls
        result = original(*args, **kwargs)
        attempts.append(
            (result[0], before, storage.snapshot(), storage.calls - calls)
        )
        return result

    runtime.simulation._timestep = timestep
    runtime.run()
    times, data = runtime.scope.read()
    rejected = [a for a in attempts if not a[0]]
    assert (
        rejected
    )  # Real PathSim event backtracking, no fabricated rejection.
    for _, before, after, calls in rejected:
        assert calls == 1
        assert before == after
    assert len(times) == sum(a[0] for a in attempts) + 1
    np.testing.assert_allclose(np.diff(times), runtime.scope.step_sizes[1:])
    for time in (3600, 7200, 10800):
        assert np.min(np.abs(times - time)) < 1e-8
    poa = storage.channels.index("incident_energy_j_per_m2")
    assert data[poa, -1] == pytest.approx(900 * 3600, abs=1e-5)
    # First interval after 3600 sees the new irradiance; its endpoint carries
    # exactly dt*800 more incident energy. Ending at 3600 still used zero.
    i = int(np.argmin(abs(times - 3600)))
    assert data[poa, i] == 0
    assert data[poa, i + 1] == pytest.approx((times[i + 1] - 3600) * 800)
    balance = runtime.export(tmp_path / "result")["ptes"]
    assert balance["within_tolerance"]
    assert balance["interface_within_tolerance"]
    assert balance["system_within_tolerance"]
    assert balance["system_residual_j"] == pytest.approx(
        balance["residual_j"]
        + balance["charge_interface_energy_j"]
        + balance["discharge_interface_energy_j"],
        abs=1e-5,
    )
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[0], times)
    np.testing.assert_array_equal(runtime.scope.read()[1], data)


@pytest.mark.parametrize("cancel_system_error", [False, True])
def test_inconsistent_circuit_fails_export_and_cli(
    tmp_path, monkeypatch, cancel_system_error
):
    from enersyslab.cli import main

    runtime = weather_runtime(tmp_path)
    boundary = runtime.storage.boundary

    def broken_boundary(*args):
        powers, streams, poa = boundary(*args)
        solar, boiler, demand, delivered, unmet = powers
        # Corrupt only the claimed circuit heat, leaving physical streams
        # untouched. Opposite biases hide from the signed system balance.
        return (
            (
                solar + 1000,
                boiler - 1000 * cancel_system_error,
                demand,
                delivered,
                unmet,
            ),
            streams,
            poa,
        )

    runtime.storage.boundary = broken_boundary
    balance = runtime.run().export(tmp_path / "broken")["ptes"]
    assert abs(balance["residual_j"]) <= balance["tolerance_j"]
    assert not balance["interface_within_tolerance"]
    assert balance["system_within_tolerance"] == cancel_system_error
    assert not balance["within_tolerance"]
    monkeypatch.setattr(
        "enersyslab.simulation.build_simulation", lambda *_: runtime
    )
    assert (
        main(
            [
                "simulate",
                str(tmp_path / "scenario.yaml"),
                "--output",
                str(tmp_path / "cli-broken"),
            ]
        )
        == 1
    )


def test_nonconvergent_coupling_preserves_committed_state(tmp_path):
    runtime = weather_runtime(tmp_path)
    storage = runtime.storage
    before = storage.snapshot()

    def impossible_boundary(time, top, outlets):
        # Equal opposing flows bypass the storage at the common cells. A
        # positive temperature rise around this lossless algebraic loop
        # cannot have a finite consistent outlet temperature.
        return (
            (418, 0, 0, 0, 0),
            ((0.1, outlets[0] + 1), (0.1, outlets[1])),
            0,
        )

    storage.boundary = impossible_boundary
    storage.buffer(1)
    with pytest.raises(ValueError, match="coupling did not converge"):
        storage.step(0, 1)
    assert storage.snapshot() == before


@pytest.mark.parametrize("max_dt", [300.0, 150.0])
def test_sunny_yaml_couples_actual_circuits_conservatively(tmp_path, max_dt):
    weather_runtime(tmp_path)
    plant = read_yaml(tmp_path / "plant.yaml")
    plant["components"]["solar_pump"]["parameters"]["mass_flow_kg_per_s"] = 0.2
    plant["components"]["collectors"]["parameters"]["aperture_area_m2"] = 100.0
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    scenario = read_yaml(tmp_path / "scenario.yaml")
    scenario["solver"].update(initial_dt_s=max_dt, max_dt_s=max_dt)
    (tmp_path / "scenario.yaml").write_text(yaml.safe_dump(scenario))
    runtime = build_simulation(*load_configuration(tmp_path / "scenario.yaml"))
    balance = runtime.run().export(tmp_path / "sunny")["ptes"]
    assert balance["solar_energy_j"] > 0
    assert balance["delivered_energy_j"] > 0
    assert balance["within_tolerance"]
    assert balance["interface_within_tolerance"]
    assert balance["system_within_tolerance"]
    # Recorded circuit withdrawal temperatures are the actual solved means,
    # not endpoint layers or the next interval's observations.
    _, data = runtime.scope.read()
    for i, observations in enumerate(runtime.scope.observations[1:], 1):
        for component, channel in (
            ("solar_pump", "charge_outlet_mean_temperature_k"),
            ("load_pump", "discharge_outlet_mean_temperature_k"),
        ):
            assert observations[component][
                "inlet_temperature_k"
            ] == pytest.approx(
                data[runtime.channels.index(channel), i], abs=1e-10
            )
