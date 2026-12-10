"""Compare against actual pinned TES-1D, not a copied header formula."""

import numpy as np
import pytest

from enersyslab.config import Water
from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import ThermalJunction

pytest.importorskip("thermal_energy_storage_model")
from thermal_energy_storage_model import (  # noqa: E402
    Port,
    StorageConfig,
    StorageInputs,
    ThermalStorage1D,
)


@pytest.mark.parametrize("solver", ["explicit", "implicit"])
@pytest.mark.parametrize("dt", [0.1, 30.0, 1200.0])
@pytest.mark.parametrize("scheme", ["upwind", "tvd"])
def test_shared_header_transition_equivalence(solver, dt, scheme):
    """Same geometry, initial state, dt, fluid, advection and buoyancy.

    Compare complete evolving profiles plus interval-mean circuit enthalpy.
    Only the nonzero residual storage flow crosses the external formulation.
    """
    water = Water(density_kg_per_m3=1000, specific_heat_j_per_kg_k=4180)
    junction = ThermalJunction("water", water)
    config = dict(
        volume=1.0,
        height=2.0,
        n_nodes=6,
        rho=1000,
        cp=4180,
        lambda_fluid=0.6,
        advection_scheme=scheme,
        solver=solver,
    )
    shared = ThermalStorage1D(StorageConfig(**config))
    external = ThermalStorage1D(StorageConfig(**config))
    a = shared.initialize(np.linspace(60, 30, 6))
    b = external.initialize(np.linspace(60, 30, 6))
    # Reversal, complete bypass, standstill and single loops.
    for charge, discharge in ((3, 1), (2, 2), (1, 3), (0, 0), (0, 2), (2, 0)):
        old_energy = external.get_stored_energy(b)
        gross = StorageInputs.two_port(
            m_dot_charge=charge,
            T_charge_in=80,
            m_dot_discharge=discharge,
            T_discharge_in=40,
            height=2,
        )
        net = charge - discharge
        ports = (
            [Port(z=2, m_dot=net, T_in=80), Port(z=0, m_dot=-net)]
            if net > 0
            else [Port(z=0, m_dot=-net, T_in=40), Port(z=2, m_dot=net)]
            if net < 0
            else []
        )
        x = shared.step(a, dt, gross)
        y = external.step(b, dt, StorageInputs(ports=ports))
        upper, lower = b.T_top + 273.15, b.T_bottom + 273.15
        if net > 0:
            lower = y.port_temperatures[1] + 273.15
        elif net < 0:
            upper = y.port_temperatures[1] + 273.15
        result = two_header_storage(
            junction, charge, discharge, 353.15, 313.15, upper, lower
        )
        np.testing.assert_allclose(
            x.state.temperatures, y.state.temperatures, atol=1e-11, rtol=0
        )
        by_label = dict(
            zip(
                (p.label for p in gross.ports),
                x.port_temperatures,
                strict=True,
            )
        )
        if charge:
            assert by_label["charge_out"] + 273.15 == pytest.approx(
                result.cold.mixed_temperature_k, abs=1e-10
            )
        if discharge:
            assert by_label["discharge_out"] + 273.15 == pytest.approx(
                result.hot.mixed_temperature_k, abs=1e-10
            )
        gross_power = 4180 * (
            charge * (80 - by_label.get("charge_out", 80))
            + discharge * (40 - by_label.get("discharge_out", 40))
        )
        assert gross_power == pytest.approx(result.storage_power_w, abs=1e-7)
        assert external.get_stored_energy(
            y.state
        ) - old_energy == pytest.approx(
            dt * (result.storage_power_w - y.Q_loss), abs=1e-6
        )
        a, b = x.state, y.state


def test_equal_flows_at_different_nodes_do_not_bypass_storage():
    """Independent physical nozzles are not a shared zero-volume header."""
    model = ThermalStorage1D(
        StorageConfig(
            volume=1,
            height=2,
            n_nodes=6,
            rho=1000,
            cp=4180,
            lambda_fluid=0.6,
            buoyancy=False,
            advection_scheme="upwind",
        )
    )
    state = model.initialize(np.linspace(60, 30, 6))
    separated = StorageInputs.two_port(
        m_dot_charge=2,
        T_charge_in=80,
        m_dot_discharge=2,
        T_discharge_in=40,
        height=2,
        z_charge_in=2,
        z_discharge_out=1.5,
        z_discharge_in=0,
        z_charge_out=0.5,
    )
    result = model.step(state, 1, separated)
    idle = model.step(state.copy(), 1, StorageInputs())
    assert not np.allclose(idle.state.temperatures, result.state.temperatures)
    labels = dict(
        zip(
            (p.label for p in separated.ports),
            result.port_temperatures,
            strict=True,
        )
    )
    assert labels["discharge_out"] != pytest.approx(80)
