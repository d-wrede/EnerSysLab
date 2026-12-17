"""Bounded numerical composition of existing routing and storage components.

This contribution uses the shared plant graph, interval coordinator and
acceptance barrier. It owns neither a simulation clock nor physical equations.
"""

from bisect import bisect_right
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from enersyslab.analytic_buffer import AnalyticBuffer, BufferBoundary
from enersyslab.buffer_cascade import BufferCascadeState, BufferObservation
from enersyslab.demand import load_demand
from enersyslab.experiments.interval_contract import (
    AssemblyEvaluation,
    GroupBoundary,
)
from enersyslab.experiments.interval_group import IntervalGroup
from enersyslab.experiments.interval_pathsim import IntervalCoordinator
from enersyslab.experiments.storage_interfaces import (
    IndependentStorageAssembly,
    StorageEnvironment,
    StorageStreams,
)
from enersyslab.heat_origin import ORIGINS, origin_interval
from enersyslab.heat_supply_runtime import _gate
from enersyslab.input_events import input_events
from enersyslab.junctions import ThermalJunction
from enersyslab.models import MixedWaterTank
from enersyslab.modular_results import storage_observations
from enersyslab.modular_runtime import Runtime
from enersyslab.pellet import BoilerState
from enersyslab.plant_runtime import AssemblyRuntime
from enersyslab.routed_config import cascade_control, routing_components
from enersyslab.routing_supervisor import (
    RoutingLimits,
    RoutingObservations,
    RoutingRequirements,
    RoutingState,
    RoutingSupervisor,
)
from enersyslab.solar import load_solar, sha256
from enersyslab.substation import circulation_command, substation
from enersyslab.weather import WeatherProvider


def load_sources(source, duration):
    weather = WeatherProvider.from_csv(source.weather_csv)
    solar = load_solar(Path(source.solar_csv), weather, source.weather_csv)
    demand = load_demand(source.demand_csv, len(weather.hours))
    if source.time_offset_s + duration > weather.duration_s:
        raise ValueError("Routed scenario exceeds prepared data coverage")
    return weather, solar, demand


class RoutedAssembly:
    """Four header unknowns couple independent gross circuits to net ports."""

    def __init__(self, config, name, external):
        self.config, self.name, self.external = config, name, external
        self.layout = config.plant.assemblies[name]
        self.controls = config.controls.assemblies[name]
        roles = routing_components(config, name)
        self.cp = roles.specific_heat_j_per_kg_k
        self.supervisor = RoutingSupervisor(
            roles,
            self.controls.routing,
            cascade_control(config, name),
            config.scenario.routed_numerics,
        )
        component = config.plant.components[self.layout.storage]
        self.water = config.plant.media[component.medium]
        junction = ThermalJunction(component.medium, self.water)
        self.junctions = (junction, junction)
        self.source = config.scenario.sources.get(name)
        self.data = (
            load_sources(self.source, config.scenario.duration_s)
            if self.source
            else None
        )
        self.environments = tuple(
            StorageEnvironment(
                ambient_temperature_k=config.scenario.storage_inputs[
                    n
                ].ambient_temperature_k
                or 293.15,
                weather=self.data[0]
                if config.scenario.storage_inputs[n].ambient_temperature_source
                == "weather"
                else None,
                weather_offset_s=self.source.time_offset_s
                if self.source
                else 0,
            )
            for n in self.layout.stores
        )
        self.buffered = self.layout.buffer_charge_source == "pellet"
        self.mixed_buffer = isinstance(external.members[1], AnalyticBuffer)
        self.unknown_indices = (0, 1) if self.mixed_buffer else (0, 1, 2, 3)
        self.charge_attempted = False
        self.blocked = False

    def hold(self, time_s, dt, states, routing_state):
        self.dt, self.states, self.routing_state = dt, states, routing_state
        inputs = self.config.scenario.inputs[self.name]
        forcing = inputs[
            bisect_right([f.time_s for f in inputs], time_s + 1e-9) - 1
        ]
        ambient, irradiance = (
            forcing.ambient_temperature_k,
            forcing.irradiance_w_per_m2,
        )
        demand, supply, returned = (
            forcing.heat_demand_w,
            forcing.supply_temperature_k,
            forcing.return_temperature_k,
        )
        if self.data:
            time = time_s + self.source.time_offset_s
            weather, solar, demands = self.data
            ambient = weather.at(time).temperature_k
            irradiance = solar[int(time // 3600)]
            row = demands[int(time // 3600)]
            demand, supply, returned = (
                row.demand_power_w,
                row.supply_temperature_k,
                row.return_temperature_k,
            )
        self.ambient, self.irradiance = ambient, irradiance
        self.requirements = RoutingRequirements(demand, supply, returned)
        self.air = tuple(e.at(time_s) for e in self.environments)
        self.enabled = forcing.charge_enabled
        self.committed = self.external.observe()
        buffer = self.external.members[1]
        self.buffer_capacity = (
            buffer.design.volume_m3 * self.water.density_kg_per_m3 * self.cp
        )
        self.buffer_mean = float(
            np.average(
                buffer.state.temperatures + 273.15,
                weights=buffer.model.config.geometry.V_nodes(
                    buffer.design.layers
                ),
            )
        )
        self.buffer_observation = None
        if self.buffered:
            control = self.supervisor._cascade
            temperature = self.buffer_mean
            setpoint = self.requirements.supply_temperature_k
            upper = min(
                setpoint + control.buffer_off_delta_k,
                control.charge_temperature_k,
                control.maximum_buffer_temperature_k,
            )
            # Bound losses throughout the admissible trajectory.
            loss = buffer.model.tank.ua_w_per_k * max(
                0.0, max(upper, temperature) - self.air[1]
            )
            reserve = max(
                0.0,
                self.buffer_capacity * (temperature - setpoint) - loss * dt,
            )
            components = self.config.plant.components
            charge_flow = components[
                self.layout.buffer_charge_pump
            ].parameters["mass_flow_kg_per_s"]
            discharge_flow = components[
                self.layout.buffer_discharge_pump
            ].parameters["mass_flow_kg_per_s"]
            station = substation(components[self.layout.load])
            pump = components[self.layout.network_pump].parameters
            parameters = components[self.layout.load].parameters
            if (
                parameters.get("flow_strategy", "minimum_flow")
                == "minimum_flow"
            ):
                network_flow = station.operating_flow(
                    setpoint,
                    self.cp,
                    demand,
                    pump["minimum_mass_flow_kg_per_s"],
                    pump["maximum_mass_flow_kg_per_s"],
                )
            else:
                network_flow = circulation_command(
                    parameters,
                    setpoint,
                    self.cp,
                    demand,
                    pump["minimum_mass_flow_kg_per_s"],
                    pump["maximum_mass_flow_kg_per_s"],
                    outdoor=ambient,
                    return_reference=returned
                    if parameters.get("flow_strategy") == "return_signal"
                    else None,
                ).mass_flow_kg_per_s
            returned_at_setpoint = station.evaluate(
                setpoint,
                network_flow,
                self.cp,
                demand,
            )[0]
            tank = buffer.model.tank
            passive = tank.constant_power_temperature(
                dt, temperature, 0.0, self.air[1]
            )
            response = (
                tank.constant_power_temperature(
                    dt, temperature, 1.0, self.air[1]
                )
                - passive
            )
            charge_flow_limit = (
                charge_flow
                * self.cp
                * max(0.0, control.charge_temperature_k - passive)
                / (1.0 + charge_flow * self.cp * response)
            )
            self.buffer_observation = BufferObservation(
                setpoint,
                temperature,
                min(
                    self.buffer_capacity * max(0.0, upper - temperature) / dt,
                    charge_flow_limit,
                ),
                min(
                    reserve / dt,
                    discharge_flow
                    * self.cp
                    * max(0.0, setpoint - returned_at_setpoint),
                ),
                reserve,
                charge_progress_temperature_k=temperature,
            )
        self.charge_attempted = self.blocked = False
        self._route_key = None

    def __call__(self, interface, withdrawal):
        hot, cold, buffer_hot, buffer_cold = interface
        limits = RoutingLimits(
            self.buffer_capacity / self.dt,
            buffer_charge_power_w=self.buffer_capacity
            * max(
                0,
                self.controls.routing.maximum_temperature_k - self.buffer_mean,
            )
            / self.dt,
            ptes_charge_enabled=self.enabled and not self.blocked,
            buffer_observation=self.buffer_observation,
        )
        key = (*interface, self.blocked)
        if key == self._route_key:
            route = self._route
        else:
            self.routing_evaluations += 1
            route = self.supervisor.network_interval(
                RoutingObservations(
                    cold,
                    hot,
                    self.committed[0],
                    buffer_hot,
                    buffer_cold,
                    self.committed[2],
                    self.ambient,
                    self.irradiance,
                ),
                self.requirements,
                self.routing_state,
                limits,
                self.states,
                self.dt,
            )
            self._route_key, self._route = key, route
        r = route.rates
        ptes = StorageStreams(*route.ptes_streams[0], *route.ptes_streams[1])
        self.charge_attempted |= ptes.charge_mass_flow_kg_per_s > 0
        inlet, returned = (
            r["existing_charge_outlet_temperature_k"],
            r["buffer_return_temperature_k"],
        )
        charge = (
            r["existing_charge"] / (self.cp * (inlet - buffer_cold))
            if r["existing_charge"]
            else 0
        )
        discharge = (
            r["buffer_discharge"] / (self.cp * (buffer_hot - returned))
            if r["buffer_discharge"]
            else 0
        )
        buffer = StorageStreams(charge, inlet, discharge, returned)
        streams = (ptes, buffer)
        physical = IndependentStorageAssembly(
            self.junctions[:1] if self.mixed_buffer else self.junctions,
            streams[:1] if self.mixed_buffer else streams,
            self.air[:1] if self.mixed_buffer else self.air,
        )(
            interface[:2] if self.mixed_buffer else interface,
            withdrawal[:2] if self.mixed_buffer else withdrawal,
        )
        if self.mixed_buffer:
            physical = AssemblyEvaluation(
                GroupBoundary(
                    (
                        *physical.boundary.members,
                        BufferBoundary(
                            r["existing_charge"],
                            r["buffer_discharge"],
                            self.air[1],
                        ),
                    )
                ),
                (*physical.interface_k, *self.committed[2:]),
                (),
                (),
            )
        claims = (
            r["new_charge"],
            -r["ptes_discharge"],
            r["existing_charge"],
            -r["buffer_discharge"],
        )
        # TES header powers independently check the supervisor's claims.
        # Ideal mixed-buffer exchangers impose their shared power directly;
        # the analytic adapter independently checks loss and inventory change.
        actual = []
        for i, stream in enumerate(streams):
            if self.mixed_buffer and i == 1:
                actual.extend(claims[2:])
                continue
            result = stream.evaluate(
                self.junctions[i], withdrawal[2 * i : 2 * i + 2]
            )
            actual.extend((result.charge_power_w, -result.discharge_power_w))
        self.last = route, streams, tuple(physical.interface_k)
        return AssemblyEvaluation(
            physical.boundary,
            physical.interface_k,
            claims,
            tuple(a - b for a, b in zip(actual, claims, strict=True)),
            (claims[0] + claims[1], claims[2] + claims[3]),
        )


class RoutedCoordinator(IntervalCoordinator):
    """Prepare TES, cascade, routing flags and ledgers in one participant."""

    def __init__(
        self,
        external,
        assembly,
        tolerance,
        nonlinear_solver="hybr",
        strategy="iterative",
    ):
        self.config, self.name = assembly.config, assembly.name
        super().__init__(
            external,
            assembly,
            strategy,
            tolerance_k=tolerance,
            nonlinear_solver=nonlinear_solver,
        )
        s = self.config.scenario
        epochs = [f.time_s for f in s.inputs[self.name][1:]]
        if assembly.source:
            offset = assembly.source.time_offset_s
            epochs += list(np.arange(3600 - offset % 3600, s.duration_s, 3600))
        # PathSim owns anticipation, localization, resolution and reset. One
        # indexed native list supports both hourly and irregular forcing grids.
        self.events = input_events(epochs)
        if assembly.buffered:
            from pathsim.events import ZeroCrossing

            # Observe the existing boiler deadline. Native PathSim detection
            # localizes completion before accepting water heat.
            def completion(t):
                remaining = [
                    state.start_remaining_s
                    for state in self.states
                    if state.mode == 1
                ]
                return t - self.time_s - min(remaining) if remaining else -1.0

            self.events.append(
                ZeroCrossing(func_evt=completion, tolerance=1e-8)
            )

    def reset(self):
        super().reset()
        a, s = self.config.plant.assemblies[self.name], self.config.scenario
        self.interface_power_budget_w = (
            s.routed_numerics.interface_power_budget_w
        )
        self.states = tuple(
            BoilerState(**s.initial_state[n].model_dump()) for n in a.boilers
        )
        state = None
        if self.assembly.buffered:
            control = cascade_control(self.config, self.name)
            state = BufferCascadeState(
                False,
                (0.0,) * len(a.boilers),
                (control.minimum_off_s,) * len(a.boilers),
            )
        self.routing_state = RoutingState(cascade_state=state)
        self.time_s = 0.0
        from enersyslab.result_processing import AcceptedJournal

        previous = getattr(self, "rows", None)
        if isinstance(previous, AcceptedJournal):
            previous.close()
        self.rows = (
            []
            if self.config.scenario.result_export.profile == "full"
            else AcceptedJournal()
        )
        self.energies = {}
        self.routing_pending = None
        self.initial_energies = tuple(
            m.model.get_stored_energy(m.state) for m in self.external.members
        )
        self.origin_inventories = tuple(
            (0.0, 0.0, value) for value in self.initial_energies
        )
        self.initial_observations = {
            name: storage_observations(member)
            for name, member in zip(
                a.stores, self.external.members, strict=True
            )
        }
        self.active_set_retries = 0
        self.assembly.routing_evaluations = 0
        self.assembly.supervisor.work.clear()

    def step(self, t, dt):
        if self.pending is not None:
            return True, 0.0, None
        self.assembly.hold(self.time_s, dt, self.states, self.routing_state)
        try:
            result = super().step(t, dt)
        except ValueError as exc:
            # Same bounded charge-active-set recovery as production. Never
            # swallow model, conservation or configuration failures.
            if (
                str(exc) != "Interval interface did not converge"
                or not self.assembly.charge_attempted
            ):
                raise
            self.assembly.blocked = True
            self.active_set_retries += 1
            result = super().step(t, dt)
        self.routing_pending = self.assembly.last
        return result

    def discard_pending(self):
        super().discard_pending()
        self.routing_pending = None

    def buffer(self, dt):
        super().buffer(dt)
        self.routing_pending = None

    def prepare_sample(self, t, dt):
        if self.pending is None:
            return None
        candidate = self.pending[0]
        route, streams, headers = self.routing_pending
        physical = super().prepare_sample(t, dt)
        o, cascade, r = route.network, route.cascade, route.rates
        storage_limit = (
            self.assembly.controls.routing.maximum_storage_temperature_k
        )
        if (
            storage_limit is not None
            and max(candidate.members[0].result.state.temperatures + 273.15)
            > storage_limit + 1e-8
        ):
            raise ValueError("Thermal storage exceeds maximum temperature")
        _gate(
            dt * (o.demand_power_w - o.delivered_power_w - o.unmet_power_w),
            dt * o.demand_power_w,
            "routed demand",
        )
        _gate(
            dt
            * (
                o.mass_flow_kg_per_s
                * self.assembly.cp
                * (o.supply_temperature_k - o.return_temperature_k)
                - o.delivered_power_w
            ),
            dt * o.delivered_power_w,
            "routed station",
        )
        station = substation(
            self.config.plant.components[self.assembly.layout.load]
        )
        duty = station.evaluate(
            o.supply_temperature_k,
            o.mass_flow_kg_per_s,
            self.assembly.cp,
            o.demand_power_w,
        )
        _gate(
            dt * (duty[1] - o.delivered_power_w),
            dt * o.delivered_power_w,
            "station law",
            numerical_budget_j=(
                dt
                * (
                    self.config.scenario.routed_numerics.network_power_tolerance_w
                )
            ),
        )
        direct = r["existing_direct"] + r["new_direct"]
        _gate(
            dt
            * (
                direct
                + r["buffer_discharge"]
                + r["ptes_discharge"]
                + r.get("pellet_direct", cascade.heat_power_w)
                - o.delivered_power_w
            ),
            dt * o.delivered_power_w,
            "network",
        )
        collector = r.get("new_collector", 0)
        pipe_loss = r.get("solar_supply_pipe_loss", 0) + r.get(
            "solar_return_pipe_loss", 0
        )
        solar = (
            direct
            + r["new_charge"]
            + (0.0 if self.assembly.buffered else r["existing_charge"])
        )
        _gate(
            dt * (collector - pipe_loss - solar),
            dt * collector,
            "collector and pipes",
        )
        for previous, state, power in zip(
            self.states, cascade.states, cascade.powers_w, strict=True
        ):
            _gate(
                state.useful_energy_j - previous.useful_energy_j - dt * power,
                dt * power,
                "boiler water",
            )
            _gate(
                state.fuel_energy_j
                - state.useful_energy_j
                - state.start_loss_energy_j
                - state.combustion_loss_energy_j,
                state.fuel_energy_j,
                "boiler fuel",
            )
        if self.assembly.buffered:
            _gate(
                dt
                * (
                    cascade.heat_power_w
                    - r["pellet_direct"]
                    - r["pellet_charge"]
                ),
                dt * cascade.heat_power_w,
                "boiler allocation",
            )
            end_temperature = candidate.members[1].endpoint_observations_k[0]
            control = self.assembly.supervisor._cascade
            if end_temperature > control.maximum_buffer_temperature_k + 1e-8:
                raise ValueError("Pellet buffer exceeds maximum temperature")
            if (
                r["buffer_discharge"]
                and end_temperature < o.supply_setpoint_temperature_k - 1e-8
            ):
                raise ValueError(
                    "Pellet buffer discharge below network setpoint"
                )
        powers = dict(
            solar=solar,
            collector=collector,
            pipe_loss=pipe_loss,
            direct=direct,
            buffer_charge=r["existing_charge"],
            ptes_charge=r["new_charge"],
            buffer_discharge=r["buffer_discharge"],
            ptes_discharge=r["ptes_discharge"],
            delivered=o.delivered_power_w,
            unmet=o.unmet_power_w,
            demand=o.demand_power_w,
            pellet=cascade.heat_power_w,
        )
        origins = self.origin_inventories
        if self.assembly.buffered:
            origins, origin_delivery, origin_losses = self.prepare_origins(
                candidate, r, dt
            )
            for i, origin in enumerate(ORIGINS):
                r = dict(r)
                r[f"{origin}_network"] = (
                    origin_delivery[0][i] + origin_delivery[1][i]
                ) / dt
            r["solar_storage_loss"] = sum(v[0] for v in origin_losses) / dt
            r["solar_network"] += direct
            r["pellet_network"] += r["pellet_direct"]
            _gate(
                dt
                * (
                    sum(r[f"{origin}_network"] for origin in ORIGINS)
                    - o.delivered_power_w
                ),
                dt * o.delivered_power_w,
                "network origin allocation",
            )
            powers.update(
                {
                    f"{origin}_network": r[f"{origin}_network"]
                    for origin in ORIGINS
                }
            )
            powers.update(
                pellet_direct=r["pellet_direct"],
                pellet_charge=r["pellet_charge"],
                pellet_buffer_delivery=r["pellet_buffer_delivery"],
            )
        energies = {
            k: self.energies.get(k, 0) + dt * v for k, v in powers.items()
        }
        inlet = o.return_temperature_k
        capacity_rate = o.mass_flow_kg_per_s * self.assembly.cp
        if capacity_rate:
            inlet += (
                direct + r["buffer_discharge"] + r["ptes_discharge"]
            ) / capacity_rate
        boilers = {}
        direct_remaining = r.get("pellet_direct", cascade.heat_power_w)
        for name, state, command, power in zip(
            self.assembly.layout.boilers,
            cascade.states,
            cascade.commands_w,
            cascade.powers_w,
            strict=True,
        ):
            network_power = min(power, direct_remaining)
            direct_remaining -= network_power
            outlet = (
                inlet + network_power / capacity_rate
                if capacity_rate
                else inlet
            )
            boilers[name] = dict(
                **asdict(state),
                command_power_w=command,
                heat_power_w=power,
                inlet_temperature_k=inlet,
                outlet_temperature_k=outlet,
            )
            if self.assembly.buffered:
                boilers[name].update(
                    network_heat_power_w=network_power,
                    buffer_charge_power_w=power - network_power,
                    charge_supply_temperature_k=self.assembly.supervisor._cascade.charge_temperature_k,
                )
            inlet = outlet
        row = dict(
            time_s=t,
            dt_s=dt,
            ambient_temperature_k=self.assembly.ambient,
            irradiance_w_per_m2=self.assembly.irradiance,
            diagnostics=dict(
                coupling_evaluations=self.evaluations,
                coupling_iterations=self.iterations,
                maximum_temperature_residual_k=self.maximum_temperature_residual_k,
                interface_signed_energy_j=self.interface_signed_j
                + self.pending[1],
                interface_absolute_energy_j=self.interface_absolute_j
                + abs(self.pending[1]),
                tes_copies=sum(m.copies for m in self.external.members),
                tes_advances=sum(m.advances for m in self.external.members),
            ),
            network=asdict(o),
            routing=dict(r),
            routing_state={
                key: value
                for key, value in asdict(route.state).items()
                if value is not None
            },
            boilers=boilers,
            storages={
                n: dict(
                    **asdict(stream),
                    observations=dict(
                        storage_observations(member, candidate=c),
                        **(
                            {
                                f"{origin}_inventory_energy_j": origins[i][j]
                                for j, origin in enumerate(ORIGINS)
                            }
                            if self.assembly.buffered
                            else {}
                        ),
                    ),
                    upper_header_temperature_k=headers[2 * i],
                    lower_header_temperature_k=headers[2 * i + 1],
                    withdrawal_means_k=list(c.withdrawal_means_k),
                    routing_observations_k=list(
                        self.assembly.committed[2 * i : 2 * i + 2]
                    ),
                    internal_substeps=c.substeps,
                    temperatures_k=(
                        c.result.state.temperatures + 273.15
                    ).tolist(),
                    endpoint_observations_k=list(c.endpoint_observations_k),
                    ambient_temperature_k=c.boundary.ambient_temperature_k,
                    net_mass_flow_kg_per_s=c.boundary.net_mass_flow_kg_per_s,
                    port_energy_j=list(c.exchange.enthalpy_j),
                    loss_energy_j=c.exchange.loss_j,
                )
                for i, (n, stream, c, member) in enumerate(
                    zip(
                        self.assembly.layout.stores,
                        streams,
                        candidate.members,
                        self.external.members,
                        strict=True,
                    )
                )
            },
        )
        from enersyslab.result_processing import AcceptedJournal

        if isinstance(self.rows, AcceptedJournal):
            row = self.rows.stage(row)
        return physical, cascade.states, route.state, energies, row, t, origins

    def prepare_origins(self, candidate, rates, dt):
        inventories, delivered, losses = [], [], []
        for index, (charge, discharge, label) in enumerate(
            (
                ("new_charge", "ptes_discharge", 0),
                ("existing_charge", "buffer_discharge", 1),
            )
        ):
            incoming = tuple(
                dt * rates[charge] if i == label else 0.0 for i in range(3)
            )
            member = candidate.members[index]
            inventory, delivery, loss = origin_interval(
                self.origin_inventories[index],
                incoming,
                dt * rates[discharge],
                member.exchange.loss_j,
            )
            actual = member.model.get_stored_energy(member.result.state)
            _gate(sum(inventory) - actual, actual, "origin inventory")
            inventories.append(inventory)
            delivered.append(delivery)
            losses.append(loss)
        return tuple(inventories), tuple(delivered), tuple(losses)

    def install_sample(self, ready):
        if ready is None:
            return
        (
            physical,
            self.states,
            self.routing_state,
            self.energies,
            row,
            self.time_s,
            self.origin_inventories,
        ) = ready
        super().install_sample(physical)
        from enersyslab.result_processing import AcceptedJournal

        if isinstance(self.rows, AcceptedJournal):
            self.rows.commit(row)
        else:
            self.rows.append(row)
        self.routing_pending = None

    def fingerprint(self):
        return (
            self.external.fingerprint(),
            self.states,
            self.routing_state,
            self.origin_inventories,
            self.time_s,
            tuple(self.energies.items()),
            self.interface_signed_j,
            self.interface_absolute_j,
            tuple(self.circuit_interface_signed_j),
            tuple(self.circuit_interface_absolute_j),
            self.mass_residual_kg,
            len(self.rows),
            repr(self.rows[-1]) if self.rows else None,
        )


@dataclass
class RoutedRuntime:
    config: object
    name: str
    coordinator: RoutedCoordinator
    simulation: object = None

    def result(self):
        b = self.coordinator
        stores = {
            n: Runtime.storage_result(m, initial)
            for n, m, initial in zip(
                b.assembly.layout.stores,
                b.external.members,
                b.initial_energies,
                strict=True,
            )
        }
        e = b.energies
        change = sum(
            s["final_energy_j"] - s["initial_energy_j"]
            for s in stores.values()
        )
        losses = sum(s["loss_energy_j"] for s in stores.values())
        useful = sum(s.useful_energy_j for s in b.states)
        fuel = sum(s.fuel_energy_j for s in b.states)
        boiler_loss = sum(
            s.start_loss_energy_j + s.combustion_loss_energy_j
            for s in b.states
        )
        balances = {
            "water_system": _gate(
                e["solar"] + useful - e["delivered"] - change - losses,
                max(
                    e["solar"] + useful,
                    e["delivered"],
                    abs(change),
                    abs(losses),
                ),
                "routed water total",
                numerical_budget_j=4 * b.time_s * b.interface_power_budget_w,
            ),
            "fuel_system": _gate(
                e["collector"]
                + fuel
                - e["pipe_loss"]
                - e["delivered"]
                - change
                - losses
                - boiler_loss,
                max(
                    e["collector"] + fuel,
                    e["delivered"],
                    abs(change),
                    abs(losses),
                ),
                "routed fuel total",
                numerical_budget_j=4 * b.time_s * b.interface_power_budget_w,
            ),
        }
        balances["pellet"] = _gate(
            useful - e["pellet"], useful, "pellet total"
        )
        balances["demand"] = _gate(
            e["demand"] - e["delivered"] - e["unmet"],
            e["demand"],
            "demand total",
        )
        for name, state in zip(
            b.assembly.layout.boilers, b.states, strict=True
        ):
            balances[f"{name}.fuel"] = _gate(
                state.fuel_energy_j
                - state.useful_energy_j
                - state.start_loss_energy_j
                - state.combustion_loss_energy_j,
                state.fuel_energy_j,
                name,
            )
        for name, role in zip(
            b.assembly.layout.stores, ("ptes", "buffer"), strict=True
        ):
            net = e[f"{role}_charge"] - e[f"{role}_discharge"]
            balances[f"{name}.circuits"] = _gate(
                stores[name]["port_energy_j"] - net,
                max(e[f"{role}_charge"], e[f"{role}_discharge"]),
                name,
                numerical_budget_j=2 * b.time_s * b.interface_power_budget_w,
            )
        for name, store in stores.items():
            balances[name] = _gate(
                store["water_residual_j"],
                abs(store["port_energy_j"]) + abs(store["loss_energy_j"]),
                name,
            )
        return dict(
            passed=True,
            accepted_intervals=len(b.rows),
            duration_s=b.time_s,
            energies_j=e.copy(),
            storages=stores,
            balances=balances,
            interface_signed_j=b.interface_signed_j,
            interface_absolute_j=b.interface_absolute_j,
            circuit_interface_signed_j=b.circuit_interface_signed_j.tolist(),
            circuit_interface_absolute_j=b.circuit_interface_absolute_j.tolist(),
            maximum_temperature_residual_k=b.maximum_temperature_residual_k,
            evaluations=b.evaluations,
            active_set_retries=b.active_set_retries,
            routing_evaluations=b.assembly.routing_evaluations,
            boilers={
                n: asdict(s)
                for n, s in zip(
                    b.assembly.layout.boilers, b.states, strict=True
                )
            },
            timing=(
                "interval_end; powers and withdrawals are interval means; "
                "modes and layers are endpoint states"
            ),
            units="SI",
            source_time_offset_s=b.assembly.source.time_offset_s
            if b.assembly.source
            else 0,
            source_timestamp_convention=(
                "fixed MEZ; seconds since January 1; hourly interval mean "
                "irradiance, centre-linear air temperature"
            ),
            channel_semantics=dict(
                routing_power_unit="W",
                temperature_unit="K",
                mass_flow_unit="kg/s",
                energy_unit="J",
                time_unit="s",
                port_energy_sign="positive into water; upper then lower",
                circuit_energy_sign="charge/discharge positive magnitudes",
                routing_power_channels=(
                    [
                        "pellet_direct",
                        "pellet_charge",
                        "pellet_buffer_delivery",
                        "solar_network",
                        "pellet_network",
                        "unknown_network",
                        "solar_storage_loss",
                    ]
                    if b.assembly.buffered
                    else []
                )
                + [
                    "existing_direct",
                    "new_direct",
                    "existing_charge",
                    "new_charge",
                    "buffer_discharge",
                    "ptes_discharge",
                    "pellet",
                    "demand",
                    "delivered",
                    "unmet",
                    "new_collector",
                    "solar_supply_pipe_loss",
                    "solar_return_pipe_loss",
                ],
            ),
            initial_time_s=0,
            **(
                {"intervals": b.rows.copy()}
                if self.config.scenario.result_export.profile == "full"
                else {"interval_history": "temporary accepted journal"}
            ),
            provenance={
                field: dict(
                    path=getattr(b.assembly.source, field),
                    sha256=sha256(Path(getattr(b.assembly.source, field))),
                )
                for field in ("weather_csv", "solar_csv", "demand_csv")
            }
            if b.assembly.source
            else {},
        )


def build_routed_assembly(config, name):
    from enersyslab.experiments.external_interval import Design, ExternalTES

    a, s, p = config.plant.assemblies[name], config.scenario, config.plant
    members = []
    for n in a.stores:
        params, state, boundary = (
            p.components[n].parameters,
            s.initial_state[n],
            s.storage_inputs[n],
        )
        water = p.media[p.components[n].medium]
        if p.components[n].model == "mixed_water_tank":
            members.append(
                AnalyticBuffer(
                    MixedWaterTank(
                        volume_m3=params["volume_m3"],
                        ua_w_per_k=params["ua_w_per_k"],
                        density_kg_per_m3=water.density_kg_per_m3,
                        specific_heat_j_per_kg_k=water.specific_heat_j_per_kg_k,
                    ),
                    state.temperature_k,
                )
            )
            continue
        members.append(
            ExternalTES(
                Design(
                    volume_m3=params["volume_m3"],
                    height_m=params["height_m"],
                    layers=params["layers"],
                    parameters=dict(params),
                    solver=params.get("solver", "explicit"),
                    density_kg_per_m3=water.density_kg_per_m3,
                    cp_j_per_kg_k=water.specific_heat_j_per_kg_k,
                    initial_temperatures_k=tuple(state.temperatures_k),
                    ambient_temperature_k=boundary.ambient_temperature_k
                    or 293.15,
                    ground_temperature_k=state.ground_temperature_k,
                    ground_temperatures_k=tuple(
                        tuple(row) for row in state.ground_temperatures_k
                    )
                    if state.ground_temperatures_k is not None
                    else None,
                    far_ground_temperature_k=boundary.far_ground_temperature_k,
                )
            )
        )
    external = IntervalGroup(members)
    assembly = RoutedAssembly(config, name, external)
    group = next(g for g in p.execution_groups if g.members == a.stores)
    coordinator = RoutedCoordinator(
        external,
        assembly,
        group.temperature_tolerance_k or 1e-10,
        group.nonlinear_solver,
        group.strategy,
    )
    return AssemblyRuntime(
        RoutedRuntime(config, name, coordinator),
        [coordinator],
        [],
        (coordinator,),
        coordinator.fingerprint,
    )
