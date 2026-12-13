"""C2a synthetic references; run from the repository root using uv."""

import argparse
import json
import time

from pathsim import Connection
from pathsim.blocks import ODE
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.experiments.execution_groups import HeaderCircuit
from enersyslab.experiments.native_pathsim import WATER, AuditSimulation
from enersyslab.junction_reference import two_header_storage
from enersyslab.simulation import AcceptedScope


def run_hydraulic(strategy):
    from enersyslab.experiments.native_pathsim import hydraulic_graph

    circuit = HeaderCircuit(WATER)
    group = (
        None if strategy in ("native", "compact") else circuit.group(strategy)
    )
    simulation, tank, scope, model, hot, cold, _, _ = hydraulic_graph(
        group=group, compact=strategy == "compact", circuit=circuit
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
    if max(abs(residual), data[6, -1]) > 1e-3 + 1e-8 * max(abs(data[1:, -1])):
        raise ValueError("Hydraulic conservation gate failed")
    return dict(
        strategy=strategy,
        runtime_s=elapsed,
        algebraic_evaluations=(
            group.evaluations if group else hot.evaluations + cold.evaluations
        ),
        group_solves=group.solves if group else 0,
        native_loop_iterations=simulation.loop_iterations,
        balance_residual_j=residual,
        interface_absolute_j=float(data[6, -1]),
        times_s=times.tolist(),
        dt_s=scope.step_sizes,
        temperatures_k=data[0].tolist(),
        switches_s=list(simulation.events[0]),
    )


class CoupledHeaders:
    """Two independent header pairs joined by a balanced transfer circuit.

    Store 1 supplies store 2's charging header; store 2's charging return
    feeds store 1's discharge header. Local source/load components remain
    replaceable. Transfer flow is owned once, not independently by each store.
    """

    def __init__(self):
        self.first = HeaderCircuit(WATER)
        self.second = HeaderCircuit(WATER)
        self.transfer = 1.0

    def __call__(self, interface, withdrawal):
        from enersyslab.experiments.interval_contract import (
            AssemblyEvaluation,
            HeldBoundary,
        )
        from enersyslab.experiments.interval_group import GroupBoundary

        h1, c1, h2, c2 = interface
        f = self.transfer
        charge, demand, cp = 3.0, 0.5, 4180.0
        first = two_header_storage(
            self.first.junction,
            charge,
            f,
            self.first.source.evaluate(c1),
            c2,
            *withdrawal[:2],
        )
        second = two_header_storage(
            self.second.junction,
            f,
            demand,
            h1,
            self.second.load.evaluate(h2),
            *withdrawal[2:],
        )
        source = charge * cp * (self.first.source.evaluate(c1) - c1)
        transfer = f * cp * (h1 - c2)
        load = demand * cp * (h2 - self.second.load.evaluate(h2))
        # Per-circuit and per-storage checks prevent equal/opposite errors
        # from disappearing in the summed group exchange.
        errors = (
            first.charge_power_w - source,
            -first.discharge_power_w + transfer,
            second.charge_power_w - transfer,
            -second.discharge_power_w + load,
            first.storage_power_w - source + transfer,
            second.storage_power_w - transfer + load,
        )
        return AssemblyEvaluation(
            GroupBoundary(
                tuple(
                    HeldBoundary(
                        r.storage_mass_flow_kg_per_s,
                        r.storage_inlet_temperature_k or 300.0,
                    )
                    for r in (first, second)
                )
            ),
            tuple(
                v
                for r in (first, second)
                for v in (
                    r.hot.mixed_temperature_k or 300.0,
                    r.cold.mixed_temperature_k or 300.0,
                )
            ),
            (source, -transfer, transfer, -load, 0.0, 0.0),
            errors,
        )


def build_coupled(dt=10, solver="implicit", reject=False, Solver=RKBS32):
    from enersyslab.experiments.external_interval import Design, ExternalTES
    from enersyslab.experiments.interval_group import IntervalGroup
    from enersyslab.experiments.interval_pathsim import IntervalCoordinator

    models = [ExternalTES(Design(solver=solver)) for _ in range(2)]
    group = IntervalGroup(models)
    assembly = CoupledHeaders()
    coordinator = IntervalCoordinator(group, assembly, "iterative")
    scope = AcceptedScope()

    # The transfer reverses each storage's net flow across operating modes.
    def switch(t):
        assembly.transfer = (1.0, 4.0, 0.0)[int(round(t / 30)) % 3]

    class ResetScope(AcceptedScope):
        def reset(self):
            super().reset()
            assembly.transfer = 1.0

    scope = ResetScope()
    blocks = [coordinator, scope]
    if reject:
        blocks.append(ODE(lambda x, u, t: -x, 1.0))
    simulation = AuditSimulation(
        blocks,
        [Connection(coordinator[i], scope[i]) for i in range(6)],
        events=[Schedule(t_start=30, t_period=30, func_act=switch)],
        Solver=Solver,
        dt=dt,
        dt_max=dt,
        tolerance_lte_abs=1e-6,
        tolerance_lte_rel=1e-6,
        log=False,
    )
    simulation.audit = lambda: (
        tuple(m.fingerprint() for m in models),
        tuple(coordinator.accepted),
        coordinator.interface_absolute_j,
        tuple(coordinator.circuit_interface_absolute_j),
    )
    return simulation, coordinator, scope, assembly


def run_coupled(dt=10, solver="implicit", duration=90):
    simulation, block, scope, assembly = build_coupled(dt, solver)
    start = time.perf_counter()
    simulation.run(duration, reset=True)
    elapsed = time.perf_counter() - start
    times, data = scope.read()
    balances = [
        float(
            m.model.get_stored_energy(m.state)
            - m.design.volume_m3 * 1000 * 4180 * 45
            - m.energy_j
            + m.loss_j
        )
        for m in block.external.members
    ]
    if max(map(abs, balances)) > 1e-3 + 1e-8 * block.throughput_j:
        raise ValueError("Joint inventory gate failed")
    return dict(
        runtime_s=elapsed,
        dt=dt,
        solver=solver,
        balance_residuals_j=balances,
        interface_absolute_j=block.interface_absolute_j,
        circuit_interface_absolute_j=block.circuit_interface_absolute_j.tolist(),
        mass_residual_kg=block.mass_residual_kg,
        evaluations=block.evaluations,
        advances=[m.advances for m in block.external.members],
        copies=[m.copies for m in block.external.members],
        accepted_intervals=len(block.accepted),
        accepted_substeps=sum(a[2] for a in block.accepted),
        temperature_residual_k=block.maximum_temperature_residual_k,
        held_boundaries=block.boundaries,
        times_s=times.tolist(),
        dt_s=scope.step_sizes,
        temperatures_k=data[:4].T.tolist(),
        final_layers_k=[
            (m.state.temperatures + 273.15).tolist()
            for m in block.external.members
        ],
        switches_s=list(simulation.events[0]),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--coupled", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            run_coupled()
            if args.coupled
            else [run_hydraulic(s) for s in ("native", "direct", "root")],
            indent=2,
        )
    )
