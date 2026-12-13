"""Reusable bounded YAML assembly; native PathSim owns every time decision."""

import json
from bisect import bisect_right
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from pathsim import Connection
from pathsim.blocks import Block
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.experiments.execution_groups import AlgebraicGroup
from enersyslab.experiments.native_pathsim import AuditSimulation
from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import ThermalJunction
from enersyslab.models import delivered_heat, heated_outlet
from enersyslab.modular_config import Configuration
from enersyslab.pipes import ThermalPipe
from enersyslab.simulation import AcceptedScope
from enersyslab.solar_control import (
    SampledSolarController,
    SampledSolarState,
    SolarObservation,
)
from enersyslab.solar_operating_point import (
    NativeCollector,
    OperatingInputs,
    SolarCircuit,
)
from enersyslab.units import convert_document


@dataclass(frozen=True)
class PipeSeries:
    """Compose existing stationary pipes, with no additional physical law."""

    pipes: tuple[ThermalPipe, ...]

    @property
    def length_m(self):
        return sum(p.length_m for p in self.pipes)

    @property
    def linear_loss_w_per_m_k(self):
        return sum(
            p.length_m * p.linear_loss_w_per_m_k for p in self.pipes
        ) / (self.length_m or 1.0)

    @property
    def ambient_temperature_k(self):
        return self.pipes[0].ambient_temperature_k

    def evaluate(self, inlet, flow, cp):
        loss = 0.0
        for pipe in self.pipes:
            inlet, power = pipe.evaluate(inlet, flow, cp)
            loss += power
        return inlet, loss


class Assembly:
    """Logical two-header circuit and independent component power claims."""

    def __init__(self, config, external):
        self.config, self.external = config, external
        p, a = config.plant, config.plant.layout
        self.water = p.media[p.components[a.storage].medium]
        self.cp = self.water.specific_heat_j_per_kg_k
        self.junction = ThermalJunction(p.components[a.hot].medium, self.water)
        self.collector = NativeCollector(
            p.components[a.charge_path[2]].parameters
        )
        self.pipe_ids = [a.charge_path[1], *a.charge_path[3:]]
        self.claim_ids = [
            f"{a.charge_path[2]}.heat",
            *[f"{name}.loss" for name in self.pipe_ids],
            f"{a.load}.heat",
            f"{a.storage}.net",
        ]
        if a.buffer:
            self.claim_ids.append(
                next(
                    f"{link.id}.exchange"
                    for link in p.connections
                    if link.source == f"{a.storage}.lower"
                    and link.target == f"{a.buffer}.upper"
                )
            )
        self.group = AlgebraicGroup(
            lambda x, withdrawal: np.asarray(self.raw(x, withdrawal)[0]) - x,
            None,
            "root",
            tolerance_k=next(
                g.temperature_tolerance_k or 1e-10
                for g in p.execution_groups
                if g.kind == "algebraic"
            ),
            alternative_starts=[
                np.array([hot, cold]) + 273.15
                for hot, cold in ((70, 50), (90, 60), (60, 40))
            ],
            reuse_solution=True,
        )
        self.forcing = config.scenario.inputs[0]
        self.command = SampledSolarState()
        self._charge_branch = None
        self.curtailed_solves = 0

    def circuit(self, forcing):
        p = self.config.plant
        pipes = tuple(
            ThermalPipe(
                p.components[name].parameters["length_m"],
                p.components[name].parameters["linear_loss_w_per_m_k"],
                p.components[name].parameters["ambient_temperature_k"],
            )
            for name in self.pipe_ids
        )
        return SolarCircuit(self.collector, PipeSeries(pipes[1:]), pipes[0])

    def inputs(self, forcing, cold):
        control = self.config.controls
        return OperatingInputs(
            forcing.irradiance_w_per_m2,
            forcing.ambient_temperature_k,
            float(cold),
            forcing.required_supply_temperature_k,
            control.solar.minimum_flow_kg_per_s,
            control.solar.maximum_flow_kg_per_s,
            control.maximum_temperature_k,
            self.cp,
        )

    def raw(self, interface, withdrawal):
        hot, cold = interface
        f, cp = self.forcing, self.cp
        circuit = self.circuit(f)
        flow = self.command.mass_flow_kg_per_s if f.charge_enabled else 0.0
        if self._charge_branch is False:
            flow = 0.0
        if flow:
            from enersyslab.experiments.solar_comparison import (
                stationary_point,
            )

            inputs = self.inputs(f, cold)
            if self._charge_branch is True:
                # Solve the heating branch before applying receiver admission.
                inputs = replace(inputs, required_temperature_k=1.0)
            point = stationary_point(circuit, inputs, flow)
            if not point.feasible:
                flow = 0.0
        losses, errors = [], []
        supply, source = cold, 0.0
        if flow:
            supply = point.delivered_temperature_k
            source = point.collector_power_w
            errors.append(
                flow
                * cp
                * (
                    point.collector_outlet_temperature_k
                    - point.collector_inlet_temperature_k
                )
                - source
            )
            inlet = cold
            for pipe in (circuit.return_pipe,):
                outlet, loss = pipe.evaluate(inlet, flow, cp)
                losses.append(loss)
                errors.append(flow * cp * (inlet - outlet) - loss)
            inlet = point.collector_outlet_temperature_k
            for pipe in circuit.supply_pipe.pipes:
                outlet, loss = pipe.evaluate(inlet, flow, cp)
                losses.append(loss)
                errors.append(flow * cp * (inlet - outlet) - loss)
                inlet = outlet
        else:
            losses = [0.0] * len(self.pipe_ids)
            errors = [0.0] * (1 + len(self.pipe_ids))
        demand_flow = f.demand_mass_flow_kg_per_s
        load = delivered_heat(
            f.heat_demand_w,
            hot,
            f.load_supply_temperature_k,
            f.load_return_temperature_k,
            demand_flow,
            cp,
        )
        back = (
            heated_outlet(hot, -load, demand_flow, cp) if demand_flow else hot
        )
        result = two_header_storage(
            self.junction,
            flow,
            demand_flow,
            supply,
            back,
            *withdrawal,
        )
        # Gate each component and the total TES boundary independently.
        errors.append(demand_flow * cp * (hot - back) - load)
        errors.append(result.storage_power_w - source + sum(losses) + load)
        powers = [source, *[-v for v in losses], -load, 0.0]
        interfaces = (
            result.hot.mixed_temperature_k or withdrawal[0],
            result.cold.mixed_temperature_k or withdrawal[1],
        )
        return interfaces, result, powers, errors

    def solve_headers(self, withdrawal):
        """Solve delivery separately; a closed valve is the bounded fallback.

        Curtailed potential enters neither TES nor collector inventory.
        Every delivery root is rechecked against the original requirement.
        The branch flag is evaluation-local and cannot survive an exception.
        """
        self._charge_branch = True
        try:
            try:
                solved = self.group.solve(withdrawal, withdrawal)
            except ValueError as exc:
                if str(exc) != "Algebraic group did not converge":
                    raise
            else:
                self._charge_branch = None
                temperatures, result, powers, errors = self.raw(
                    solved, withdrawal
                )
                if (
                    max(abs(np.asarray(temperatures) - solved))
                    <= self.group.tolerance_k
                ):
                    return solved, (temperatures, result, powers, errors)
            # No admissible full-flow delivery solution: close the solar valve.
            self.curtailed_solves += int(
                self.forcing.charge_enabled
                and self.command.mass_flow_kg_per_s > 0
            )
            self._charge_branch = False
            solved = self.group.solve(withdrawal, withdrawal)
            return solved, self.raw(solved, withdrawal)
        finally:
            self._charge_branch = None

    def __call__(self, interface, withdrawal):
        from enersyslab.experiments.interval_contract import (
            AssemblyEvaluation,
            GroupBoundary,
            HeldBoundary,
        )

        a = self.config.plant.layout
        _, (headers, result, powers, errors) = self.solve_headers(
            (withdrawal[0], withdrawal[-1])
        )
        net = result.storage_mass_flow_kg_per_s
        interfaces = []
        boundaries = []
        member_powers = []
        for i, _ in enumerate(a.stores):
            upper = headers[0] if i == 0 else withdrawal[2 * i - 1]
            lower = (
                headers[1] if i == len(a.stores) - 1 else withdrawal[2 * i + 2]
            )
            interfaces.extend((upper, lower))
            boundaries.append(
                HeldBoundary(
                    net, float(interface[2 * i if net > 0 else 2 * i + 1])
                )
            )
            member_powers.append(
                net
                * self.cp
                * (
                    upper - withdrawal[2 * i + 1]
                    if net > 0
                    else withdrawal[2 * i] - lower
                )
            )
        if a.buffer:
            powers.append(0.0)
            # Independently gate the shared connection, without cancellation
            # against either external circuit or storage inventory.
            errors.append(
                net
                * self.cp
                * (
                    interface[2] - withdrawal[1]
                    if net > 0
                    else withdrawal[2] - interface[1]
                )
            )
        return AssemblyEvaluation(
            GroupBoundary(tuple(boundaries)) if a.buffer else boundaries[0],
            tuple(interfaces),
            tuple(powers),
            tuple(errors),
            tuple(member_powers),
        )


class Control(Block):
    """Sample both exogenous inputs and solar actions at accepted events."""

    _samples_outputs = True

    def __init__(self, assembly):
        super().__init__()
        self.initial_value = 0.0
        self.assembly = assembly
        c, s = assembly.config.controls, assembly.config.scenario
        self.controller = SampledSolarController(c.solar)
        self.events = [
            Schedule(
                t_start=c.sample_period_s,
                t_period=c.sample_period_s,
                func_act=self.tick,
            )
        ]
        self.events.extend(
            Schedule(
                t_start=f.time_s,
                t_end=f.time_s,
                t_period=s.duration_s + 1,
                func_act=self.tick,
            )
            for f in s.inputs[1:]
            if abs(
                f.time_s / c.sample_period_s
                - round(f.time_s / c.sample_period_s)
            )
            > 1e-10
        )
        self.reset()

    def __len__(self):
        return 0

    def decide(self, t, state):
        a, c = self.assembly, self.assembly.config.controls
        inputs = a.config.scenario.inputs
        forcing = inputs[
            bisect_right([f.time_s for f in inputs], t + 1e-10) - 1
        ]
        lower = a.external.observe()[-1]
        i = a.inputs(forcing, lower)
        circuit = a.circuit(forcing)
        if c.variant == "A":
            from enersyslab.solar_routing import (
                PIPE_NAMES,
                piped_operating_point,
            )

            # Equal-ambient stationary series have exactly additive UA.
            supply = circuit.supply_pipe
            plant = SimpleNamespace(
                components={
                    "collectors": SimpleNamespace(
                        parameters=a.collector.parameters
                    ),
                    PIPE_NAMES[0]: SimpleNamespace(
                        parameters={
                            "length_m": supply.length_m,
                            "linear_loss_w_per_m_k": (
                                supply.linear_loss_w_per_m_k
                            ),
                            "ambient_temperature_k": (
                                supply.ambient_temperature_k
                            ),
                        }
                    ),
                    PIPE_NAMES[1]: SimpleNamespace(
                        parameters=vars(circuit.return_pipe)
                    ),
                }
            )
            point = (
                piped_operating_point(
                    plant,
                    i,
                    i.irradiance_w_per_m2,
                    i.ambient_temperature_k,
                    lower,
                    i.required_temperature_k + c.solar.target_reserve_k,
                    a.cp,
                    i.maximum_mass_flow_kg_per_s,
                    i,
                )
                if forcing.charge_enabled
                else None
            )
            command = SampledSolarState(
                "DELIVERY" if point and point[0] else "OFF",
                0.0,
                point[0] if point else 0.0,
            )
        else:
            from enersyslab.experiments.solar_comparison import (
                stationary_point,
            )

            point = stationary_point(
                circuit,
                i,
                state.mass_flow_kg_per_s or c.solar.minimum_flow_kg_per_s,
            )
            estimate = a.collector.evaluate(
                i.irradiance_w_per_m2,
                lower,
                i.ambient_temperature_k,
                1.0,
                a.cp,
            )[1]
            observation = SolarObservation(
                i.irradiance_w_per_m2,
                estimate,
                lower,
                point.delivered_temperature_k if point.feasible else lower,
                i.required_temperature_k,
                forcing.charge_enabled,
            )
            command = self.controller.decide(
                observation, state, c.sample_period_s, a.cp
            )
        return forcing, command

    def reset(self):
        super().reset()
        self.assembly.group.reset()
        self.assembly.curtailed_solves = 0
        self.pending = None
        self.transitions = []
        self.assembly.forcing, self.assembly.command = self.decide(
            0, SampledSolarState()
        )

    def tick(self, t):
        self.pending = (t, *self.decide(t, self.assembly.command))

    def sample(self, t, dt):
        if self.pending is not None:
            epoch, forcing, command = self.pending
            if abs(t - epoch) > 1e-8:
                raise ValueError("Stale modular controller candidate")
            self.assembly.forcing, self.assembly.command = forcing, command
            self.transitions.append((t, command))
            self.pending = None

    def buffer(self, dt):
        super().buffer(dt)
        self.pending = None

    def revert(self):
        super().revert()
        self.pending = None


def build_modular(configuration):
    """Build the explicitly validated groups and coupling method."""
    from enersyslab.heat_supply_config import SupplyConfiguration

    if isinstance(configuration, SupplyConfiguration):
        from enersyslab.heat_supply_runtime import build_heat_supply

        return build_heat_supply(configuration)

    from enersyslab.experiments.external_interval import Design, ExternalTES
    from enersyslab.experiments.interval_pathsim import IntervalCoordinator

    config = Configuration.model_validate(configuration.model_dump())
    p, s = config.plant, config.scenario
    from enersyslab.experiments.interval_group import IntervalGroup

    members = []
    for store in p.layout.stores:
        component = p.components[store]
        water = p.media[component.medium]
        parameters = dict(component.parameters)
        state = s.initial_state[store]
        boundary = s.storage_inputs.get(store)
        physical = component.model == "tes_1d_storage"
        members.append(
            ExternalTES(
                Design(
                    volume_m3=parameters["volume_m3"],
                    height_m=parameters["height_m"],
                    layers=parameters["layers"],
                    solver=parameters["solver"],
                    parameters=parameters if physical else None,
                    density_kg_per_m3=water.density_kg_per_m3,
                    cp_j_per_kg_k=water.specific_heat_j_per_kg_k,
                    initial_temperatures_k=tuple(state.temperatures_k),
                    ambient_temperature_k=(
                        boundary.ambient_temperature_k if boundary else 293.15
                    ),
                    ground_temperature_k=state.ground_temperature_k,
                    ground_temperatures_k=(
                        tuple(
                            tuple(row) for row in state.ground_temperatures_k
                        )
                        if state.ground_temperatures_k is not None
                        else None
                    ),
                    far_ground_temperature_k=(
                        boundary.far_ground_temperature_k if boundary else None
                    ),
                )
            )
        )
    external = IntervalGroup(members) if p.layout.buffer else members[0]
    assembly = Assembly(config, external)
    control = Control(assembly)

    class Recorder(IntervalCoordinator):
        def reset(self):
            super().reset()
            self.energies = np.zeros(len(assembly.claim_ids))

        def sample(self, t, dt):
            powers = None
            if self.pending is not None:
                candidate = self.pending[0]
                powers = assembly(
                    candidate.endpoint_observations_k,
                    candidate.withdrawal_means_k,
                ).powers_w
            super().sample(t, dt)
            if powers is not None:
                self.energies += dt * np.asarray(powers)

    strategy = next(
        g.strategy for g in p.execution_groups if g.kind == "interval"
    )
    interval_group = next(
        g for g in p.execution_groups if g.kind == "interval"
    )
    coordinator = Recorder(
        external,
        assembly,
        strategy,
        tolerance_k=interval_group.temperature_tolerance_k or 1e-10,
    )
    scope = AcceptedScope()
    simulation = AuditSimulation(
        [coordinator, scope, control],
        [
            Connection(coordinator[i], scope[i])
            for i in range(2 * len(members) + 2)
        ],
        Solver=RKBS32,
        dt=s.max_dt_s,
        dt_max=s.max_dt_s,
        tolerance_lte_abs=1e-8,
        tolerance_lte_rel=1e-8,
        log=False,
    )
    simulation.audit = lambda: (
        external.fingerprint(),
        tuple(coordinator.accepted),
        assembly.command,
        tuple(assembly.forcing.model_dump().items()),
        tuple(control.transitions),
        tuple(coordinator.energies),
    )
    return Runtime(
        config, simulation, external, assembly, control, coordinator, scope
    )


@dataclass
class Runtime:
    config: Configuration
    simulation: AuditSimulation
    external: object
    assembly: Assembly
    control: Control
    coordinator: object
    scope: AcceptedScope

    def run(self):
        self.simulation.reset()
        members = getattr(self.external, "members", (self.external,))
        initial_members = [m.model.get_stored_energy(m.state) for m in members]
        initial = sum(initial_members)
        self.simulation.run(self.config.scenario.duration_s, reset=False)
        e, b = self.external, self.coordinator
        final = sum(m.model.get_stored_energy(m.state) for m in members)
        delta = final - initial
        residual = delta - sum(b.energies) + e.loss_j
        tolerance = 1e-3 + 1e-8 * max(abs(delta), b.throughput_j)
        if abs(residual) > tolerance:
            raise ValueError("Modular total energy balance failed")
        times, data = self.scope.read()
        return dict(
            result_version="2.0",
            passed=True,
            balance_residual_j=float(residual),
            tolerance_j=float(tolerance),
            interface_signed_j=b.interface_signed_j,
            interface_absolute_j=b.interface_absolute_j,
            storage_exchange_signed_j=e.energy_j,
            storage_exchange_absolute_j=b.storage_throughput_j,
            interface_absolute_relative=(
                b.interface_absolute_j / b.storage_throughput_j
                if b.storage_throughput_j
                else None
            ),
            initial_storage_energy_j=initial,
            final_storage_energy_j=final,
            algebraic_temperature_residual_k=self.assembly.group.max_residual_k,
            algebraic_retries=self.assembly.group.retries,
            curtailed_solves=self.assembly.curtailed_solves,
            component_interface_absolute_j=dict(
                zip(
                    self.assembly.claim_ids,
                    b.circuit_interface_absolute_j.tolist(),
                    strict=True,
                )
            ),
            component_energy_j=dict(
                zip(self.assembly.claim_ids, b.energies.tolist(), strict=True)
            ),
            mass_residual_kg=b.mass_residual_kg,
            time_s=times.tolist(),
            dt_s=self.scope.step_sizes,
            upper_temperature_k=data[0].tolist(),
            lower_temperature_k=data[2 * len(members) - 1].tolist(),
            final_temperatures_k=(
                members[0].state.temperatures + 273.15
            ).tolist(),
            storages={
                name: dict(
                    self.storage_result(member, energy),
                    upper_temperature_k=data[2 * i].tolist(),
                    lower_temperature_k=data[2 * i + 1].tolist(),
                )
                for i, (name, member, energy) in enumerate(
                    zip(
                        self.config.plant.layout.stores,
                        members,
                        initial_members,
                        strict=True,
                    )
                )
            },
            accepted_intervals=len(b.accepted),
            rejected_attempts=sum(not a[0] for a in self.simulation.attempts),
            external_advances=e.advances,
            external_copies=e.copies,
            accepted_internal_substeps=sum(a[2] for a in b.accepted),
            all_trial_internal_substeps=e.internal_substeps,
            algebraic_residual_evaluations=self.assembly.group.evaluations,
            interval_evaluations=b.evaluations,
            native_loop_iterations=self.simulation.loop_iterations,
            group_solves=self.assembly.group.solves,
            temperature_residual_k=b.maximum_temperature_residual_k,
            transitions_s=[t for t, _ in self.control.transitions],
        )

    @staticmethod
    def storage_result(member, initial):
        """Independent water inventory and existing ground observations."""
        final = member.model.get_stored_energy(member.state)
        result = dict(
            initial_energy_j=initial,
            final_energy_j=final,
            port_energy_j=member.energy_j,
            loss_energy_j=member.loss_j,
            water_residual_j=final - initial - member.energy_j + member.loss_j,
            final_temperatures_k=(member.state.temperatures + 273.15).tolist(),
            time_s=member.state.time,
        )
        if (member.design.parameters or {}).get(
            "loss_model"
        ) == "transient_ground":
            observations = member.model.config.loss_model.observations(
                member.state.loss_state, member.loss_j
            )
            air, transfer, stored, far = observations[:4]
            residual = transfer - stored - far
            if abs(residual) > 1e-3 + 1e-8 * max(
                abs(transfer), abs(stored), abs(far)
            ):
                raise ValueError("Modular ground energy balance failed")
            result.update(
                air_loss_energy_j=air,
                ground_transfer_energy_j=transfer,
                ground_stored_energy_j=stored,
                ground_far_energy_j=far,
                ground_residual_j=residual,
                final_ground_temperatures_k=(
                    member.state.loss_state[1:, :-1] + 273.15
                ).tolist(),
            )
        return result

    def export(self, output):
        result = self.run()
        path = Path(output)
        path.mkdir(parents=True, exist_ok=True)
        snapshot = convert_document(self.config.model_dump(exclude_none=True))
        for section in ("plant", "controls", "scenario"):
            snapshot[section]["schema_version"] = "0.2"
        (path / "modular_configuration.json").write_text(
            json.dumps(snapshot, indent=2) + "\n"
        )
        portable = dict(result)
        for field, magnitude in (
            ("component_energy_j", "energy_j"),
            ("component_interface_absolute_j", "residual_j"),
        ):
            portable[field.removesuffix("_j")] = {
                claim: {magnitude: value}
                for claim, value in portable.pop(field).items()
            }
        (path / "modular_result.json").write_text(
            json.dumps(convert_document(portable), indent=2) + "\n"
        )
        return result
