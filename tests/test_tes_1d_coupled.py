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

PROJECT = Path(__file__).parents[1] / "projects/schloss_tempelhof"


@pytest.mark.parametrize("charge,discharge", [(0.5, 0), (0, 0.3), (0.5, 0.3)])
def test_held_streams_match_independent_external_replay(charge, discharge):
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

    def boundary(time, top, outlets):
        observed.append((time, top, outlets))
        s = charge * 4180 * (353.15 - outlets[0])
        delivered = discharge * 4180 * (outlets[1] - 303.15)
        return (
            (s, 0, delivered, delivered, 0),
            ((charge, 353.15), (discharge, 303.15)),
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
        dt=2.0,
        dt_max=2.0,
        log=False,
    )
    simulation.run(4.0)
    times, data = scope.read()
    index = {name: i for i, name in enumerate(storage.channels)}
    charge_energy = discharge_energy = losses = 0.0
    for column, dt in enumerate(scope.step_sizes[1:], 1):
        prior = state.copy()
        from thermal_energy_storage_model import StorageInputs

        inputs = StorageInputs.two_port(
            m_dot_charge=charge,
            T_charge_in=80.0,
            m_dot_discharge=discharge,
            T_discharge_in=30.0,
            height=0.2,
            T_ambient=20.0,
        )
        result = reference.step(state, dt, inputs)
        state = result.state
        np.testing.assert_allclose(
            data[-4:, column], state.temperatures + 273.15, rtol=0, atol=1e-10
        )
        assert observed[column - 1][0] == times[column - 1]
        assert observed[column - 1][1] == prior.T_top + 273.15
        assert observed[column - 1][2] == (
            prior.T_bottom + 273.15,
            prior.T_top + 273.15,
        )
        means = {
            port.label: t
            for port, t in zip(
                inputs.ports, result.port_temperatures, strict=True
            )
        }
        if charge:
            charge_energy += dt * charge * 4180 * (80 - means["charge_out"])
        if discharge:
            discharge_energy += (
                dt * discharge * 4180 * (30 - means["discharge_out"])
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
    if charge and discharge:
        assert abs(data[index["discharge_interface_energy_j"], -1]) > 100
    simulation.run(4.0, reset=True)
    np.testing.assert_array_equal(scope.read()[0], times)
    np.testing.assert_array_equal(scope.read()[1], data)


def test_weather_coupling_rejects_restores_events_and_reset(tmp_path):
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
        "temperatures_k": [343.15, 333.15, 323.15, 313.15]
    }
    path.write_text(yaml.safe_dump(config))
    runtime = build_simulation(*load_configuration(path))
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
    assert balance["system_residual_j"] == pytest.approx(
        balance["residual_j"]
        + balance["charge_interface_energy_j"]
        + balance["discharge_interface_energy_j"],
        abs=1e-5,
    )
    runtime.run()
    np.testing.assert_array_equal(runtime.scope.read()[0], times)
    np.testing.assert_array_equal(runtime.scope.read()[1], data)
