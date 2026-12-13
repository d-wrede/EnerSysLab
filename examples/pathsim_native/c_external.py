"""Run Example C; plant policy stays outside the external storage adapter."""

import json
import time

import numpy as np
from pathsim import Connection
from pathsim.blocks import ODE
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.experiments.external_interval import (
    Design,
    ExternalTES,
    HeldBoundary,
)
from enersyslab.experiments.interval_contract import AssemblyEvaluation
from enersyslab.experiments.interval_pathsim import IntervalCoordinator
from enersyslab.experiments.native_pathsim import (
    WATER,
    AuditSimulation,
    FlowCommand,
)
from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import ThermalJunction
from enersyslab.simulation import AcceptedScope


class CircuitAssembly:
    """Two independent flow owners and local temperature characteristics."""

    def __init__(self, charge=3, discharge=1):
        self.charge_command = FlowCommand(charge)
        self.discharge_command = FlowCommand(discharge)
        self.junction = ThermalJunction("water", WATER)

    @property
    def charge(self):
        return self.charge_command.value

    @charge.setter
    def charge(self, value):
        self.charge_command.value = value

    @property
    def discharge(self):
        return self.discharge_command.value

    @discharge.setter
    def discharge(self, value):
        self.discharge_command.value = value

    def __call__(self, interface, withdrawal):
        hot, cold = interface
        result = two_header_storage(
            self.junction,
            self.charge,
            self.discharge,
            cold + 12,
            303.15 + 0.5 * (hot - 303.15),
            *withdrawal,
        )
        boundary = HeldBoundary(
            result.storage_mass_flow_kg_per_s,
            result.storage_inlet_temperature_k or 300.0,
        )
        actual = (
            result.hot.mixed_temperature_k or 300.0,
            result.cold.mixed_temperature_k or 300.0,
        )
        supplied = self.charge * 4180 * 12
        extracted = self.discharge * 4180 * 0.5 * (hot - 303.15)
        return AssemblyEvaluation(
            boundary,
            actual,
            (supplied, -extracted),
            (
                result.charge_power_w - supplied,
                -result.discharge_power_w + extracted,
            ),
        )


def build(
    strategy="explicit-single",
    solver="explicit",
    dt=1,
    reject=False,
    charge=3,
    discharge=1,
    Solver=RKBS32,
):
    external = ExternalTES(Design(solver=solver))
    assembly = CircuitAssembly(charge, discharge)
    block = IntervalCoordinator(external, assembly, strategy)
    scope = AcceptedScope()
    # A native fast mode forces genuine LTE rejection without imposing an
    # invented error estimator on the external storage.
    driver = ODE(lambda x, u, t: -x, 1.0)
    modes = [(3, 1), (1, 3), (2, 2), (0, 0), (3, 0)]

    def switch(t):
        assembly.charge, assembly.discharge = modes[int(round(t / 30)) % 5]

    simulation = AuditSimulation(
        [block, scope, assembly.charge_command, assembly.discharge_command]
        + ([driver] if reject else []),
        [Connection(block[i], scope[i]) for i in range(4)],
        events=[Schedule(t_start=30, t_period=30, func_act=switch)],
        Solver=Solver,
        dt=dt,
        dt_max=dt,
        tolerance_lte_abs=1e-6,
        tolerance_lte_rel=1e-6,
        log=False,
    )
    simulation.audit = lambda: (
        external.fingerprint(),
        block.interface_signed_j,
        block.interface_absolute_j,
        tuple(block.circuit_interface_signed_j),
        tuple(block.circuit_interface_absolute_j),
        block.throughput_j,
        block.mass_residual_kg,
        tuple(block.accepted),
        tuple(block.boundaries),
    )
    return simulation, block, scope, assembly


def run(
    strategy="explicit-single",
    solver="explicit",
    dt=1,
    duration=150,
    charge=3,
    discharge=1,
):
    simulation, block, scope, assembly = build(
        strategy, solver, dt, charge=charge, discharge=discharge
    )
    start = time.perf_counter()
    simulation.run(duration, reset=True)
    elapsed = time.perf_counter() - start
    times, data = scope.read()
    external = block.external
    # Constant-property inventory relative to the fixture's initial mean 45 C.
    capacity = (
        external.design.volume_m3
        * external.design.density_kg_per_m3
        * external.design.cp_j_per_kg_k
    )
    residual = (
        capacity * (np.mean(external.state.temperatures) - 45)
        - external.energy_j
        + external.loss_j
    )
    tolerance = 1e-3 + 1e-8 * block.throughput_j
    if (
        max(
            abs(residual),
            abs(block.interface_signed_j),
            block.interface_absolute_j,
            *block.circuit_interface_absolute_j,
        )
        > tolerance
    ):
        raise ValueError("Accumulated external conservation gate failed")
    return dict(
        strategy=strategy,
        solver=solver,
        runtime_s=elapsed,
        accepted_intervals=len(block.accepted),
        residual_evaluations=block.evaluations,
        root_evaluations=block.iterations,
        storage_advances=external.advances,
        storage_copies=external.copies,
        internal_substeps=sum(a[2] for a in block.accepted),
        balance_residual_j=float(residual),
        interface_signed_j=block.interface_signed_j,
        interface_absolute_j=block.interface_absolute_j,
        circuit_interface_signed_j=block.circuit_interface_signed_j.tolist(),
        circuit_interface_absolute_j=block.circuit_interface_absolute_j.tolist(),
        mass_residual_kg=block.mass_residual_kg,
        conservation_pass=True,
        held_boundaries=block.boundaries,
        switches_s=list(simulation.events[0]),
        times_s=times.tolist(),
        dt_s=scope.step_sizes,
        temperatures_k=data[:2].T.tolist(),
        final_layers_k=(external.state.temperatures + 273.15).tolist(),
    )


if __name__ == "__main__":
    print(
        json.dumps(
            [
                run(),
                run("iterative", "explicit", 30, charge=40, discharge=5),
                run("iterative", "implicit", 30),
            ],
            indent=2,
        )
    )
