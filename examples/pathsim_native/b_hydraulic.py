"""Run Example B with native algebraic loops and scheduled mode transitions."""

import json
import time

from enersyslab.experiments.native_pathsim import hydraulic_graph


def run(compact=False):
    simulation, tank, scope, model, hot, cold, c, d = hydraulic_graph(
        compact=compact
    )
    start = time.perf_counter()
    simulation.run(150, reset=True)
    elapsed = time.perf_counter() - start
    times, data = scope.read()
    residual = float(
        model.capacity_j_per_k * (data[0, -1] - data[0, 0])
        - data[1, -1]
        + data[2, -1]
    )
    tolerance = 1e-3 + 1e-8 * max(abs(data[1:, -1]))
    if max(abs(residual), abs(data[5, -1]), data[6, -1]) > tolerance:
        raise ValueError("Native hydraulic conservation gate failed")
    return dict(
        runtime_s=elapsed,
        accepted_intervals=len(times) - 1,
        algebraic_evaluations=hot.evaluations + cold.evaluations,
        algebraic_iterations=simulation.loop_iterations,
        mass_residual_kg_per_s=hot.max_mass_residual + cold.max_mass_residual,
        enthalpy_residual_w=hot.max_enthalpy_residual
        + cold.max_enthalpy_residual,
        interface_signed_j=float(data[5, -1]),
        interface_absolute_j=float(data[6, -1]),
        source_energy_j=float(data[3, -1]),
        load_energy_j=float(data[4, -1]),
        balance_residual_j=residual,
        conservation_pass=True,
        switches_s=list(simulation.events[0]),
        times_s=times.tolist(),
        dt_s=scope.step_sizes,
        temperatures_k=data[0].tolist(),
    )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
