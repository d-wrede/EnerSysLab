"""C1 native thermal graphs. Units: K, kg/s, W, J, s throughout."""

import time

import numpy as np
from pathsim import Connection, Simulation
from pathsim.blocks import ODE, Block, Constant, Function
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.config import Water
from enersyslab.controllers import solar_pump_command
from enersyslab.experiments.execution_groups import HeaderCircuit
from enersyslab.experiments.execution_pathsim import AlgebraicGroupBlock
from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import JunctionFlow, ThermalJunction
from enersyslab.models import MixedWaterTank, heated_outlet
from enersyslab.simulation import AcceptedScope

CP = 4180.0
WATER = Water(density_kg_per_m3=1000, specific_heat_j_per_kg_k=CP)


class SampledControl(Block):
    """An event stages a pure transition; accepted sampling commits it.

    This hysteresis uses the existing power-threshold controller as an ideal
    thermostat. Outputs remain held through the interval ending at the tick.
    """

    def __init__(self):
        super().__init__()
        self.events = [Schedule(t_start=10, t_period=10, func_act=self.tick)]
        self.reset()

    def __len__(self):
        return 0  # Held output, no instantaneous feedthrough.

    def reset(self):
        super().reset()
        self.on = True
        self.pending = None
        self.transitions = []

    def tick(self, t):
        command = solar_pump_command(
            (340 - self.inputs[0]) * 10000, self.on, 30000, 10000
        )
        self.pending = (t, bool(command))

    def update(self, t):
        self.outputs[0] = 20000.0 if self.on else 0.0

    def sample(self, t, dt):
        if self.pending is not None:
            tick, command = self.pending
            self.transitions.append((tick, command))
            self.on = command
            self.pending = None


class AuditSimulation(Simulation):
    """Observe native decisions and lifecycle order without changing them."""

    def __init__(self, *args, **kwargs):
        self.capture_audits = True
        self.attempts = []
        self.audit = lambda: None
        self.update_calls = self.loop_iterations = 0
        super().__init__(*args, **kwargs)

    def reset(self, time=0.0):
        self.attempts = []
        self.update_calls = self.loop_iterations = 0
        super().reset(time)

    def _update(self, t):
        self.update_calls += 1
        super()._update(t)
        if self.graph.has_loops:
            self.loop_iterations += self._loop_tracker.iterations

    def _assemble_graph(self):
        super()._assemble_graph()
        # Graph assembly clears input registers and loop initial guesses.
        for block in self.blocks:
            if isinstance(block, TemperatureFunction):
                block.inputs[0] = 300.0

    def _timestep(self, dt=None, adaptive=True):
        before = self.audit() if self.capture_audits else None
        outcome = super()._timestep(dt, adaptive)
        after = self.audit() if self.capture_audits else None
        self.attempts.append((bool(outcome[0]), before, after))
        return outcome


def dynamic_feedback(*, compact=False, Solver=RKBS32, reject=False):
    """Example A: pump -> source -> load -> mixed tank, sampled feedback.

    The compact reference eliminates memoryless connections algebraically.
    Both executions use identical native integration and controller events.
    """
    model = MixedWaterTank(0.01, 1000, CP, 0)
    control = SampledControl()

    def rhs(x, u, t):
        flow, loss = model.powers(x[0], ((0.2, u[0]),), 293.15)
        return np.array([(flow - loss) / model.capacity_j_per_k, flow])

    tank = ODE(rhs, np.array([333.15, 0.0]))
    pump = Function(lambda temperature: temperature)
    source = Function(
        lambda inlet, power: heated_outlet(inlet, power, 0.2, CP)
    )
    load = Function(lambda inlet: heated_outlet(inlet, -8000, 0.2, CP))
    scope = AcceptedScope()
    if compact:
        tank = ODE(
            lambda x, u, t: np.array(
                [(u[0] - 8000) / model.capacity_j_per_k, u[0] - 8000]
            ),
            np.array([333.15, 0.0]),
        )
        blocks = [tank, control, scope]
        connections = [Connection(control, tank)]
    else:
        blocks = [tank, pump, source, load, control, scope]
        connections = [
            Connection(tank[0], pump),
            Connection(pump, source[0]),
            Connection(control, source[1]),
            Connection(source, load),
            Connection(load, tank),
        ]
    connections += [Connection(tank[0], control)] + [
        Connection(tank[i], scope[i]) for i in range(2)
    ]
    if reject:
        blocks.append(ODE(lambda x, u, t: -x, 1.0))
    simulation = AuditSimulation(
        blocks,
        connections,
        Solver=Solver,
        dt=17,
        dt_max=17,
        tolerance_lte_abs=1e-8,
        tolerance_lte_rel=1e-8,
        log=False,
    )
    simulation.audit = lambda: (control.on, tuple(control.transitions))
    return simulation, tank, control, scope, model


class TemperatureFunction(Function):
    """Seed algebraic iterations with a physical positive temperature."""

    def reset(self):
        super().reset()
        self.inputs[0] = 300.0
        self.outputs[0] = 300.0


class FlowCommand(Constant):
    """Reset an event-controlled prescribed flow to its scenario value."""

    def __init__(self, value):
        self.scenario_value = value
        super().__init__(value)

    def reset(self):
        super().reset()
        self.value = self.scenario_value


class Header(TemperatureFunction):
    """Native memoryless wrapper of the existing ThermalJunction only."""

    def __init__(self, hot, junction=None):
        self.junction = junction or ThermalJunction("water", WATER)
        self.hot = hot
        self.evaluations = 0
        self.last = None
        self.max_mass_residual = self.max_enthalpy_residual = 0.0
        super().__init__(self.mix)

    def mix(self, upstream, storage, charge, discharge):
        self.evaluations += 1
        c, d = charge, discharge
        net = c - d
        rates = (c, -d, -net) if self.hot else (d, -c, net)
        self.last = self.junction.evaluate(
            tuple(
                JunctionFlow(str(i), "water", rate, temperature)
                for i, (rate, temperature) in enumerate(
                    zip(rates, (upstream, None, storage), strict=True)
                )
            )
        )
        self.max_mass_residual = max(
            self.max_mass_residual, abs(self.last.mass_residual_kg_per_s)
        )
        self.max_enthalpy_residual = max(
            self.max_enthalpy_residual, abs(self.last.enthalpy_residual_w)
        )
        # A finite proxy and separate validity flag transport zero enthalpy.
        valid = self.last.mixed_temperature_k is not None
        return (
            self.last.mixed_temperature_k if valid else 300.0,
            float(valid),
        )

    def reset(self):
        super().reset()
        self.evaluations = 0
        self.last = None
        self.max_mass_residual = self.max_enthalpy_residual = 0.0


def hydraulic_graph(
    charge=3.0,
    discharge=1.0,
    storage_k=333.15,
    *,
    compact=False,
    group=None,
    circuit=None,
):
    """Example B: two independently owned flows, reversible storage boundary.

    Source gives a 12 K lift; consumer returns halfway toward 303.15 K.
    Their inlet dependence closes a real memoryless hot/cold header loop.
    The tank integrates net enthalpy and losses with PathSim, not in headers.
    """
    model = MixedWaterTank(1, 1000, CP, 5)
    circuit = circuit or HeaderCircuit(WATER)
    hot, cold = Header(True, circuit.junction), Header(False, circuit.junction)
    source = TemperatureFunction(circuit.source.evaluate)
    load = TemperatureFunction(circuit.load.evaluate)
    c, d = FlowCommand(charge), FlowCommand(discharge)

    def rhs(x, u, t):
        if compact:
            c, d = u
            reference = header_reference(c, d, x[0])
            upper = reference.hot.mixed_temperature_k or 300.0
            lower = reference.cold.mixed_temperature_k or 300.0
        else:
            upper, lower, c, d = u
        net = c - d
        inlet = upper if net > 0 else lower
        flow, loss = model.powers(x[0], ((abs(net), inlet),), 293.15)
        source = c * CP * (circuit.source.evaluate(lower) - lower)
        load = d * CP * (upper - circuit.load.evaluate(upper))
        mismatch = flow - source + load
        return np.array(
            [
                (flow - loss) / model.capacity_j_per_k,
                flow,
                loss,
                source,
                load,
                mismatch,
                abs(mismatch),
            ]
        )

    tank = ODE(rhs, np.array([storage_k, 0, 0, 0, 0, 0, 0]))
    scope = AcceptedScope()
    connections = [
        Connection(cold[0], source),
        Connection(source, hot[0]),
        Connection(hot[0], load),
        Connection(load, cold[0]),
        Connection(tank[0], hot[1], cold[1]),
        Connection(c, hot[2], cold[2], tank[2]),
        Connection(d, hot[3], cold[3], tank[3]),
        Connection(hot[0], tank[0]),
        Connection(cold[0], tank[1]),
    ]
    blocks = [tank, source, load, hot, cold, c, d, scope]
    if compact:
        blocks = [tank, c, d, scope]
        connections = [Connection(c, tank[0]), Connection(d, tank[1])]
    if group is not None:
        if compact:
            raise ValueError("Select either the C1 reference or a group")

        grouped = AlgebraicGroupBlock(
            group,
            lambda storage, charge, discharge: (
                charge,
                discharge,
                storage,
                storage,
            ),
            [330.0, 310.0],
        )
        blocks = [tank, grouped, c, d, scope]
        connections = [
            Connection(tank[0], grouped[0]),
            Connection(c, grouped[1], tank[2]),
            Connection(d, grouped[2], tank[3]),
            Connection(grouped[0], tank[0]),
            Connection(grouped[1], tank[1]),
        ]
    connections += [Connection(tank[i], scope[i]) for i in range(7)]
    modes = [(3, 1), (1, 3), (2, 2), (0, 0), (3, 0)]

    def switch(t):
        c.value, d.value = modes[int(round(t / 30)) % len(modes)]

    event = Schedule(t_start=30, t_period=30, func_act=switch)
    simulation = AuditSimulation(
        blocks,
        connections,
        events=[event],
        Solver=RKBS32,
        dt=7,
        dt_max=7,
        tolerance_fpi=1e-10,
        tolerance_lte_abs=1e-5,
        tolerance_lte_rel=1e-8,
        iterations_max=1000,
        log=False,
    )
    return simulation, tank, scope, model, hot, cold, c, d


def header_reference(charge, discharge, storage_k):
    """Compact independent linear solution, checked through domain headers."""
    if charge == discharge == 0:
        return two_header_storage(
            ThermalJunction("water", WATER),
            0,
            0,
            300,
            300,
            storage_k,
            storage_k,
        )
    # hot = [c*(cold+12) + max(d-c,0)*storage]/max(c,d)
    # cold = [d*(303.15+.5*(hot-303.15)) + max(c-d,0)*storage]/max(c,d)
    scale = max(charge, discharge)
    a, b = charge / scale, discharge / scale
    hot = (
        a * (b * 151.575 + max(a - b, 0) * storage_k + 12)
        + max(b - a, 0) * storage_k
    ) / (1 - 0.5 * a * b)
    cold = b * (151.575 + 0.5 * hot) + max(a - b, 0) * storage_k
    return two_header_storage(
        ThermalJunction("water", WATER),
        charge,
        discharge,
        cold + 12,
        151.575 + 0.5 * hot,
        storage_k,
        storage_k,
    )


def run_dynamic(compact=False):
    simulation, tank, control, scope, model = dynamic_feedback(compact=compact)
    start = time.perf_counter()
    simulation.run(120, reset=True)
    elapsed = time.perf_counter() - start
    times, data = scope.read()
    residual = float(
        model.capacity_j_per_k * (data[0, -1] - data[0, 0]) - data[1, -1]
    )
    if abs(residual) > 1e-3 + 1e-8 * abs(data[1, -1]):
        raise ValueError("Native dynamic energy gate failed")
    return dict(
        runtime_s=elapsed,
        accepted_intervals=len(times) - 1,
        algebraic_evaluations=simulation.update_calls,
        algebraic_iterations=simulation.loop_iterations,
        balance_residual_j=residual,
        conservation_pass=True,
        times_s=times.tolist(),
        dt_s=scope.step_sizes,
        temperatures_k=data[0].tolist(),
        switches=control.transitions,
    )
