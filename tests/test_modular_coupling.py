"""Synthetic regressions for near-roundoff and switched header closures."""

from pathlib import Path

import numpy as np
import pytest
from scipy.optimize import root

from enersyslab.modular_config import Configuration, Forcing, load_modular
from enersyslab.solar_control import SampledSolarState


@pytest.mark.parametrize("tolerance_k", [0.001, 0.01])
@pytest.mark.parametrize(
    "irradiance,ambient,flow,withdrawal,minimum_error",
    [
        (516.6, 292.9, 0.388, (333.4, 320.3), 1e-10),
        (408.5, 289.6, 0.310, (333.8, 319.8), 3.0),
    ],
)
def test_header_failure_regressions(
    irradiance, ambient, flow, withdrawal, minimum_error, tolerance_k
):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.modular_runtime import build_modular

    path = Path(__file__).parents[1] / (
        "examples/solar_tes_comparison/scenario_template.yaml"
    )
    runtime = build_modular(load_modular(path))
    a = runtime.assembly
    a.group.tolerance_k = tolerance_k
    a.forcing = Forcing(
        time_s=0,
        irradiance_w_per_m2=irradiance,
        ambient_temperature_k=ambient,
        required_supply_temperature_k=343.1,
        charge_enabled=True,
        demand_mass_flow_kg_per_s=0.4,
        heat_demand_w=15000,
        load_supply_temperature_k=338.1,
        load_return_temperature_k=313.1,
    )
    a.command = SampledSolarState(mode="DELIVERY", mass_flow_kg_per_s=flow)

    def residual(x):
        return np.asarray(a.raw(x, withdrawal)[0]) - x

    original = root(residual, withdrawal, options={"xtol": 1e-10}).x
    assert max(abs(residual(original))) > minimum_error
    before = runtime.external.fingerprint()
    solved, _ = a.solve_headers(withdrawal)
    assert max(abs(residual(solved))) < 0.001
    _, headers, _, errors = a.raw(solved, withdrawal)
    assert max(abs(np.asarray(errors))) < 1e-5
    assert headers.charge_power_w > 0
    assert runtime.external.fingerprint() == before
    # Revalidate a changed command even when reusing a numerical seed.
    a.forcing = a.forcing.model_copy(update={"charge_enabled": False})
    off = a.group.solve(withdrawal, withdrawal)
    assert a.raw(off, withdrawal)[1].charge_power_w == 0
    a.group.reset()
    assert a.group.previous is None


def test_inadmissible_delivery_closes_valve_without_inventing_heat():
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.modular_runtime import build_modular

    path = Path(__file__).parents[1] / (
        "examples/solar_tes_comparison/scenario_template.yaml"
    )
    data = load_modular(path).model_dump()
    data["scenario"]["initial_state"]["tes"]["temperatures_k"] = np.linspace(
        333.4, 325.6, 6
    ).tolist()
    runtime = build_modular(Configuration.model_validate(data))
    a, block = runtime.assembly, runtime.coordinator
    a.forcing = Forcing(
        time_s=0,
        irradiance_w_per_m2=265.5,
        ambient_temperature_k=291.4,
        required_supply_temperature_k=343.15,
        charge_enabled=True,
        demand_mass_flow_kg_per_s=0.4,
        heat_demand_w=15000,
        load_supply_temperature_k=338.15,
        load_return_temperature_k=313.15,
    )
    a.command = SampledSolarState(mode="WARMUP", mass_flow_kg_per_s=0.05)
    before = runtime.simulation.audit()
    block.buffer(75)
    block.step(0, 75)
    candidate = block.pending[0]
    assert candidate.boundary.net_mass_flow_kg_per_s == -0.4
    assert a.curtailed_solves > 0
    assert a._charge_branch is None
    assert runtime.simulation.audit() == before
    block.revert()
    assert runtime.simulation.audit() == before
    block.buffer(75)
    block.step(0, 75)
    block.sample(75, 75)
    assert block.energies[0] == 0
    assert abs(block.interface_signed_j) < 1e-5
    assert runtime.external.state.time == 75


@pytest.mark.parametrize("value", [0, -0.001, float("nan"), float("inf")])
def test_invalid_group_temperature_tolerance_is_rejected(value):
    from enersyslab.modular_config import Group

    with pytest.raises(ValueError):
        Group(
            id="circuit",
            kind="algebraic",
            strategy="root",
            members=["collector"],
            temperature_tolerance_k=value,
        )
