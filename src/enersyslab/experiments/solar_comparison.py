"""D2 common reference assembly; PathSim owns time, events and integration.

This isolated assembly has an ideal unlimited receiver at a prescribed return,
or a native mixed receiver with no withdrawal. It is not a Tempelhof runtime.
"""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
from pathsim import Connection
from pathsim.blocks import ODE, Block
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.experiments.native_pathsim import AuditSimulation
from enersyslab.simulation import AcceptedScope
from enersyslab.solar_control import (
    SampledSolarController,
    SampledSolarState,
    SolarObservation,
)
from enersyslab.solar_operating_point import OperatingInputs
from enersyslab.solar_routing import PIPE_NAMES, piped_operating_point
from enersyslab.solar_search import native_piped_operating_point


class SolarODE(ODE):
    """Reset work diagnostics together with the native physical state."""

    def __init__(self, rhs, initial, counters):
        self.counters = counters
        super().__init__(rhs, initial)

    def reset(self):
        for key in self.counters:
            self.counters[key] = 0
        super().reset()


class SolarTick(Block):
    """Stage event candidates and commit only at native accepted sampling."""

    _samples_outputs = True

    def __init__(self, controller, period_s, observe):
        super().__init__()
        self.initial_value = 0.0  # Opt into native buffer/revert lifecycle.
        self.controller, self.period_s, self.observe = (
            controller,
            period_s,
            observe,
        )
        self.events = [
            Schedule(t_start=0, t_period=period_s, func_act=self.tick)
        ]
        self.reset()

    def __len__(self):
        return 0

    def reset(self):
        super().reset()
        self.committed_state = SampledSolarState()
        self.pending = None
        self.transitions = []
        self.calls = 0

    def tick(self, t):
        self.calls += 1
        self.pending = (
            t,
            self.controller.decide(
                self.observe(t, self.inputs.to_array(), self.committed_state),
                self.committed_state,
                self.period_s,
            ),
        )

    def buffer(self, dt):
        super().buffer(dt)
        self.pending = None

    def revert(self):
        super().revert()
        self.pending = None

    def sample(self, t, dt):
        if self.pending is not None:
            epoch, state = self.pending
            if abs(epoch - t) > 1e-8:
                raise ValueError("Stale sampled solar command")
            self.transitions.append((t, state))
            self.committed_state = state
            self.pending = None


class HourlyForcing(Block):
    """Hold hourly irradiation through the interval-ending RK stages.

    Ambient temperature remains the provider's interpolated instantaneous
    value. Irradiation changes after accepted hourly Schedule events only.
    """

    _samples_outputs = True

    def __init__(self, provider):
        super().__init__()
        self.initial_value = 0.0
        self.provider = provider
        self.events = [
            Schedule(t_start=3600, t_period=3600, func_act=self.tick)
        ]
        self.reset()

    def __len__(self):
        return 0

    def reset(self):
        super().reset()
        self.irradiance = self.provider(0).irradiance_w_per_m2
        self.pending = None

    def tick(self, t):
        self.pending = self.provider(t).irradiance_w_per_m2

    def sample(self, t, dt):
        if self.pending is not None:
            self.irradiance, self.pending = self.pending, None

    def buffer(self, dt):
        super().buffer(dt)
        self.pending = None

    def revert(self):
        super().revert()
        self.pending = None

    def at(self, t):
        return replace(self.provider(t), irradiance_w_per_m2=self.irradiance)


def reference_plant(circuit):
    """Adapt to the unchanged production reference without altering it."""
    return SimpleNamespace(
        components={
            "collectors": SimpleNamespace(
                parameters=circuit.collector.parameters
            ),
            **{
                name: SimpleNamespace(parameters=vars(pipe))
                for name, pipe in zip(
                    PIPE_NAMES,
                    (circuit.supply_pipe, circuit.return_pipe),
                    strict=True,
                )
            },
        }
    )


def stationary_point(circuit, inputs, flow):
    """One physical evaluation at held flow; strict receiver admission."""
    if flow <= 0:
        return None
    return circuit.solve(
        replace(
            inputs,
            minimum_mass_flow_kg_per_s=flow,
            maximum_mass_flow_kg_per_s=flow,
        )
    )


def build_comparison(
    variant,
    circuit,
    dynamic,
    provider,
    *,
    period_s=75.0,
    max_dt_s=75.0,
    controller=None,
    initial_temperature_k=313.15,
    receiver_capacity_j_per_k=None,
    permitted=lambda t: True,
    tolerance=1e-7,
):
    """Build A/B/C/D with identical forcing, receiver and actuator bounds.

    Integrated channels after temperatures: incident, collector/source,
    collector loss, pipe loss, delivered, bypass pipe loss, collector fluid
    extraction. Bypass loss is a subset of pipe loss, never subtracted twice.
    For stationary variants collector/source is actual useful collector heat;
    for D it is absorbed optical heat, with signed collector loss explicit.
    """
    if variant not in "ABCD" or len(variant) != 1:
        raise ValueError("Unknown variant")
    if min(period_s, max_dt_s, tolerance, initial_temperature_k) <= 0:
        raise ValueError("Invalid execution settings")
    if receiver_capacity_j_per_k is not None and (
        not np.isfinite(receiver_capacity_j_per_k)
        or receiver_capacity_j_per_k <= 0
    ):
        raise ValueError("Receiver capacity must be positive and finite")
    controller = controller or SampledSolarController()
    is_dynamic = variant == "D"
    n = len(dynamic.capacities) if is_dynamic else 0
    nt = n + int(receiver_capacity_j_per_k is not None)
    # One physical receiver temperature is used even for an infinite receiver;
    # its zero derivative records the fixed return without synthetic capacity.
    if nt == 0:
        nt = 1
    initial = np.zeros(nt + 7)
    initial[:nt] = initial_temperature_k
    counters = dict(
        collector=0,
        pipe=0,
        inner_root_iterations=0,
        scalar_residual_evaluations=0,
        physical_rhs=0,
        unsafe_delivery=0,
    )
    forcing = HourlyForcing(provider)
    area = dynamic.collector.area_m2

    def inputs_at(t, x, *, physical=False):
        i = forcing.at(t) if physical else provider(t)
        if receiver_capacity_j_per_k is not None:
            i = replace(i, return_temperature_k=float(x[n]))
        return i

    def observe(t, x, state):
        i = inputs_at(t, x)
        c = controller.config
        target = i.required_temperature_k + c.target_reserve_k
        delta = (i.return_temperature_k + target) / 2 - (
            i.ambient_temperature_k
        )
        p = dynamic.collector
        # Explicit approximate heat estimate; no inverse operating-point solve.
        estimate = max(
            0.0,
            p.area_m2
            * (
                p.eta_0 * i.irradiance_w_per_m2
                - p.a1_w_per_m2_k * delta
                - p.a2_w_per_m2_k2 * delta**2
            ),
        )
        if is_dynamic:
            supply = float(x[n - 1])
        else:
            observed_circuit = replace(
                circuit,
                supply_pipe=replace(
                    circuit.supply_pipe,
                    ambient_temperature_k=i.ambient_temperature_k,
                ),
                return_pipe=replace(
                    circuit.return_pipe,
                    ambient_temperature_k=i.ambient_temperature_k,
                ),
            )
            point = stationary_point(
                observed_circuit,
                replace(
                    i,
                    required_temperature_k=1.0,
                ),
                state.mass_flow_kg_per_s or c.minimum_flow_kg_per_s,
            )
            if point:
                counters["collector"] += (
                    point.diagnostics.collector_evaluations
                )
                counters["pipe"] += point.diagnostics.pipe_evaluations
            supply = (
                point.delivered_temperature_k
                if (point and point.feasible)
                else i.return_temperature_k
            )
        return SolarObservation(
            float(i.irradiance_w_per_m2),
            estimate,
            i.return_temperature_k,
            supply,
            i.required_temperature_k,
            permitted(t),
        )

    control = SolarTick(controller, period_s, observe)

    def rhs(x, u, t):
        counters["physical_rhs"] += 1
        i = inputs_at(t, x, physical=True)
        live = replace(
            circuit,
            supply_pipe=replace(
                circuit.supply_pipe,
                ambient_temperature_k=i.ambient_temperature_k,
            ),
            return_pipe=replace(
                circuit.return_pipe,
                ambient_temperature_k=i.ambient_temperature_k,
            ),
        )
        result = np.zeros_like(x)
        incident = area * float(i.irradiance_w_per_m2)
        if is_dynamic:
            derivative, powers = dynamic.evaluate(
                x[:n], i, control.committed_state, permitted=permitted(t)
            )
            supply = x[n - 1]
            result[:n] = derivative
            absorbed, loss, pipe_loss, delivered, bypass, extracted = powers
            counters["collector"] += 1
            counters["pipe"] += 2
            result[nt:] = (
                incident,
                absorbed,
                loss,
                pipe_loss,
                delivered,
                bypass,
                extracted,
            )
        else:
            if variant == "A":
                point = (
                    piped_operating_point(
                        reference_plant(live),
                        i,
                        i.irradiance_w_per_m2,
                        i.ambient_temperature_k,
                        i.return_temperature_k,
                        i.required_temperature_k,
                        i.specific_heat_j_per_kg_k,
                        i.maximum_mass_flow_kg_per_s,
                        i,
                    )
                    if permitted(t)
                    else None
                )
                if point and point[0]:
                    flow, supply, delivered, details = point
                    outlet, _, _, inlet, ls, lr = details
                    power = (
                        flow * i.specific_heat_j_per_kg_k * (outlet - inlet)
                    )
                    pipe_loss = ls + lr
                else:
                    power = pipe_loss = delivered = 0.0
            else:
                point = (
                    (
                        native_piped_operating_point(live, i)
                        if variant == "B"
                        else stationary_point(
                            live,
                            i,
                            control.committed_state.mass_flow_kg_per_s,
                        )
                    )
                    if permitted(t)
                    else None
                )
                if point is not None:
                    counters["collector"] += (
                        point.diagnostics.collector_evaluations
                    )
                    counters["pipe"] += point.diagnostics.pipe_evaluations
                    counters["scalar_residual_evaluations"] += (
                        point.diagnostics.scalar_residual_evaluations
                    )
                    counters["inner_root_iterations"] += (
                        point.diagnostics.root_iterations
                    )
                power = point.collector_power_w if point else 0.0
                delivered = point.delivered_power_w if point else 0.0
                supply = point.delivered_temperature_k if point else None
                pipe_loss = (
                    point.return_pipe_loss_w + point.supply_pipe_loss_w
                    if point
                    else 0.0
                )
            result[nt:] = incident, power, 0, pipe_loss, delivered, 0, power
        if delivered > 0 and (
            supply is None
            or supply < i.required_temperature_k
            or not permitted(t)
        ):
            counters["unsafe_delivery"] += 1
            raise ValueError("Unsafe solar delivery")
        if receiver_capacity_j_per_k is not None:
            result[n] = result[nt + 4] / receiver_capacity_j_per_k
        return result

    physical = SolarODE(rhs, initial, counters)
    scope = AcceptedScope()
    blocks = [physical, forcing, scope]
    connections = [
        Connection(physical[j], scope[j]) for j in range(len(initial))
    ]
    if variant in "CD":
        blocks.insert(1, control)
        connections += [Connection(physical[j], control[j]) for j in range(nt)]
    simulation = AuditSimulation(
        blocks,
        connections,
        Solver=RKBS32,
        dt=max_dt_s,
        dt_max=max_dt_s,
        tolerance_lte_abs=tolerance,
        tolerance_lte_rel=tolerance,
        log=False,
    )
    simulation.audit = lambda: (
        control.committed_state,
        tuple(control.transitions),
    )
    return SimpleNamespace(
        simulation=simulation,
        physical=physical,
        control=control,
        scope=scope,
        counters=counters,
        temperature_count=nt,
        dynamic=dynamic if is_dynamic else None,
        initial=initial,
        receiver_capacity=receiver_capacity_j_per_k,
    )


def summarize(run):
    """Independent inventory and actual-energy conservation gate."""
    times, data = run.scope.read()
    nt = run.temperature_count
    energies = data[nt:, -1]
    incident, source, loss, pipe_loss, delivered, bypass, extracted = energies
    inventory = (
        float(
            run.dynamic.capacities
            @ (
                data[: len(run.dynamic.capacities), -1]
                - run.initial[: len(run.dynamic.capacities)]
            )
        )
        if run.dynamic
        else 0.0
    )
    residual = inventory - source + loss + pipe_loss + delivered
    tolerance = 1e-3 + 1e-8 * max(
        abs(x) for x in (inventory, source, loss, pipe_loss, delivered)
    )
    if abs(residual) > tolerance:
        raise ValueError(f"Solar conservation gate failed: {residual} J")
    receiver_residual = 0.0
    if run.receiver_capacity is not None:
        index = len(run.dynamic.capacities) if run.dynamic else 0
        receiver_residual = (
            run.receiver_capacity * (data[index, -1] - run.initial[index])
            - delivered
        )
        if abs(receiver_residual) > 1e-3 + 1e-8 * abs(delivered):
            raise ValueError("Receiver conservation gate failed")
    steps = np.diff(times)
    modes = [s.mode for _, s in run.control.transitions]
    return dict(
        maximum_recorded_temperature_k=float(np.max(data[:nt])),
        incident_j=float(incident),
        source_j=float(source),
        collector_loss_j=float(loss),
        pipe_loss_j=float(pipe_loss),
        delivered_j=float(delivered),
        bypass_pipe_loss_j=float(bypass),
        collector_fluid_extraction_j=float(extracted),
        inventory_change_j=inventory,
        balance_residual_j=float(residual),
        receiver_balance_residual_j=float(receiver_residual),
        balance_tolerance_j=float(tolerance),
        accepted_steps=len(steps),
        rejected_steps=sum(not ok for ok, *_ in run.simulation.attempts),
        minimum_dt_s=float(min(steps)),
        maximum_dt_s=float(max(steps)),
        controller_calls=run.control.calls,
        switches=sum(
            a != b
            for a, b in zip(
                (["OFF", *modes[:-1]] if modes else []), modes, strict=True
            )
        ),
        **run.counters,
    )


def synthetic_provider(t):
    """Small public hourly fixture; no weather preparation at runtime."""
    irradiance = (0, 300, 800, 450, 200, 0)[min(int(t // 3600), 5)]
    return OperatingInputs(
        irradiance, 293.15, 313.15, 343.15, 0.01, 2.0, 393.15
    )
