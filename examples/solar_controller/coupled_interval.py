"""One synthetic held-boundary interval closed with SciPy, not a scheduler.

The return is the interval-mean temperature of a lossless mixed tank. This is
not an instantaneous observation and not a replacement for TES coupling.
"""

from dataclasses import replace

from scipy.optimize import brentq

from enersyslab.models import MixedWaterTank
from enersyslab.pipes import ThermalPipe
from enersyslab.solar_operating_point import (
    NativeCollector,
    OperatingInputs,
    SolarCircuit,
)


def close_interval(solve, *, initial_k=313.15, dt_s=60):
    tank = MixedWaterTank(2, 1000, 4180, 0)
    observation = OperatingInputs(
        800, 293.15, initial_k, 343.15, 0.1, 2, 373.15
    )
    calls = 0

    def residual(returned):
        nonlocal calls
        calls += 1
        mass, delivered, power = solve(
            replace(observation, return_temperature_k=returned)
        )
        final = tank.constant_power_temperature(dt_s, initial_k, power, 293.15)
        return returned - (initial_k + final) / 2

    returned = brentq(residual, initial_k, initial_k + 10, xtol=1e-12)
    mass, delivered, power = solve(
        replace(observation, return_temperature_k=returned)
    )
    final = tank.constant_power_temperature(dt_s, initial_k, power, 293.15)
    inventory_j = tank.capacity_j_per_k * (final - initial_k)
    actual_exchange_j = mass * 4180 * (delivered - returned) * dt_s
    return {
        "final_temperature_k": final,
        "mean_return_temperature_k": returned,
        "outer_evaluations": calls,
        "closure_residual_k": returned - (initial_k + final) / 2,
        "interface_residual_j": actual_exchange_j - power * dt_s,
        "inventory_residual_j": inventory_j - actual_exchange_j,
    }


def main():
    circuit = SolarCircuit(
        NativeCollector(
            {
                "reference_area_m2": 100,
                "reference_area_basis": "aperture",
                "eta_0": 0.8,
                "a1_w_per_m2_k": 3,
                "a2_w_per_m2_k2": 0.01,
            }
        ),
        ThermalPipe(20, 0.3, 293.15),
        ThermalPipe(20, 0.3, 293.15),
    )

    def solve(observation):
        p = circuit.solve(observation)
        assert p.feasible
        return (
            p.mass_flow_kg_per_s,
            p.delivered_temperature_k,
            p.delivered_power_w,
        )

    result = close_interval(solve)
    assert abs(result["inventory_residual_j"]) < 1e-3
    assert abs(result["interface_residual_j"]) < 1e-3
    print(result)


if __name__ == "__main__":
    main()
