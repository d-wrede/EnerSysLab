"""Build the prescribed-flow water graph from validated SI configuration."""

import csv
import json
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import numpy as np
from pathsim import Connection, Simulation
from pathsim.blocks import ODE, Function, Scope
from pathsim.solvers import RKBS32

from enersyslab.config import (
    MODEL_REGISTRY,
    Plant,
    Scenario,
    load_configuration,
)
from enersyslab.models import MixedWaterTank, heated_outlet
from enersyslab.results import result_metadata, write_manifest, write_trace


class AcceptedScope(Scope):
    """Default Scope sampling plus actual dt; initial condition has dt=0."""

    def __init__(self):
        super().__init__()
        self.step_sizes = []

    def reset(self):
        super().reset()
        self.step_sizes = []

    def sample(self, t, dt):
        super().sample(t, dt)
        self.step_sizes.append(0.0 if t == 0 else float(dt))


@dataclass
class Runtime:
    simulation: Simulation
    scopes: dict[str, AcceptedScope]
    models: dict[str, MixedWaterTank]
    scenario: Scenario
    component_scopes: dict
    manifest: dict
    constants: dict

    def run(self):
        self.simulation.run(self.scenario.duration_s, reset=True)
        return self

    def export(self, directory: Path) -> dict:
        directory.mkdir(parents=True, exist_ok=True)
        balances = {}
        for name, scope in self.scopes.items():
            times, data = scope.read()
            rows = zip(times, scope.step_sizes, *data, strict=True)
            with (directory / f"{name}.csv").open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(
                    [
                        "time_s",
                        "dt_s",
                        "mean_temperature_k",
                        "flow_energy_j",
                        "loss_energy_j",
                    ]
                )
                writer.writerows(rows)
            delta = self.models[name].capacity_j_per_k * (
                data[0, -1] - data[0, 0]
            )
            flow, loss = data[1, -1], data[2, -1]
            residual = delta - flow + loss
            tolerance = 1e-3 + 1e-8 * max(abs(delta), abs(flow), abs(loss))
            balances[name] = {
                "stored_energy_change_j": float(delta),
                "flow_energy_j": float(flow),
                "loss_energy_j": float(loss),
                "residual_j": float(residual),
                "tolerance_j": float(tolerance),
                "within_tolerance": bool(abs(residual) <= tolerance),
            }
        (directory / "energy_balance.json").write_text(
            json.dumps(balances, indent=2) + "\n", encoding="utf-8"
        )
        for name, scope in self.component_scopes.items():
            times, data = scope.read()
            constants = self.constants[name]
            channels = ["inlet_temperature_k", "outlet_temperature_k"]
            channels += list(constants)
            values = [
                *data,
                *[np.full(len(times), value) for value in constants.values()],
            ]
            write_trace(
                directory / f"{name}.csv",
                times,
                scope.step_sizes,
                channels,
                values,
            )
        write_manifest(directory, self.manifest)
        return balances


def _flows(plant):
    """Propagate prescribed flow around each validated, unbranched path."""
    successors = {c.source: c.target for c in plant.connections}
    for name, component in plant.components.items():
        for inlet, outlet in MODEL_REGISTRY[component.model].paths:
            successors[f"{name}.{inlet}"] = f"{name}.{outlet}"
    flows = {}
    for name, component in plant.components.items():
        if component.model != "prescribed_mass_flow":
            continue
        endpoint = start = f"{name}.inlet"
        while True:
            flows[endpoint] = component.parameters["mass_flow_kg_per_s"]
            endpoint = successors[endpoint]
            if endpoint == start:
                break
    return flows


def _tank_rhs(model, flows, ambient, state, inputs, time):
    streams = tuple(zip(flows, inputs, strict=True))
    flow, loss = model.powers(state[0], streams, ambient)
    return np.array([(flow - loss) / model.capacity_j_per_k, flow, loss])


def build_simulation(plant: Plant, scenario: Scenario) -> Runtime:
    # Revalidate even programmatically assembled/modified contracts.
    plant = Plant.model_validate(plant.model_dump(by_alias=True))
    source_files = scenario._source_files
    scenario = Scenario.model_validate(scenario.model_dump())
    scenario._source_files = source_files
    scenario.validate_for(plant)
    if plant.solar_routing:
        from enersyslab.routing_simulation import build_routing_simulation

        return build_routing_simulation(plant, scenario)
    if scenario.weather is not None:
        from enersyslab.try_simulation import build_try_simulation

        return build_try_simulation(plant, scenario)
    flows = _flows(plant)
    blocks, connections = [], []
    ports, scopes, models = {}, {}, {}
    for name, component in plant.components.items():
        cp = plant.media[component.medium].specific_heat_j_per_kg_k
        paths = MODEL_REGISTRY[component.model].paths
        if component.model == "mixed_water_tank":
            water = plant.media[component.medium]
            model = MixedWaterTank(
                **component.parameters, **water.model_dump()
            )
            models[name] = model
            rhs = partial(
                _tank_rhs,
                model,
                tuple(flows[f"{name}.{inlet}"] for inlet, _ in paths),
                scenario.inputs[name]["ambient_temperature_k"],
            )
            block = ODE(
                rhs,
                np.array(
                    [
                        scenario.initial_state[name]["temperature_k"],
                        0.0,
                        0.0,
                    ]
                ),
            )
            scope = AcceptedScope()
            scopes[name] = scope
            blocks.append(scope)
            for channel in range(3):
                connections.append(Connection(block[channel], scope[channel]))
        elif component.model == "prescribed_mass_flow":
            block = Function(lambda temperature: temperature)
        elif component.model in (
            "ideal_heat_source",
            "prescribed_heat_demand",
        ):
            power = (
                scenario.inputs[name]["heat_power_w"]
                if component.model == "ideal_heat_source"
                else -scenario.inputs[name]["heat_demand_w"]
            )
            block = Function(
                partial(
                    heated_outlet,
                    heat_power_w=power,
                    mass_flow_kg_per_s=flows[f"{name}.inlet"],
                    cp=cp,
                )
            )
        else:
            raise ValueError(f"No runtime adapter for {component.model!r}")
        block.diagnostic_identity = (name, component.model)
        blocks.append(block)
        for index, (inlet, outlet) in enumerate(paths):
            ports[f"{name}.{inlet}"] = block[index]
            ports[f"{name}.{outlet}"] = block[0]
    for connection in plant.connections:
        connections.append(
            Connection(ports[connection.source], ports[connection.target])
        )
    options = scenario.solver
    component_scopes, constants = {}, {}
    channels = {
        name: ["mean_temperature_k", "flow_energy_j", "loss_energy_j"]
        for name in scopes
    }
    upstream = {c.target: c.source for c in plant.connections}
    for name, component in plant.components.items():
        if name in scopes:
            continue
        scope = AcceptedScope()
        component_scopes[name] = scope
        blocks.append(scope)
        connections.extend(
            [
                Connection(ports[upstream[f"{name}.inlet"]], scope[0]),
                Connection(ports[f"{name}.outlet"], scope[1]),
            ]
        )
        constants[name] = {"mass_flow_kg_per_s": flows[f"{name}.inlet"]}
        if component.model == "prescribed_mass_flow":
            constants[name]["mass_flow_command"] = flows[f"{name}.inlet"]
        else:
            inputs = scenario.inputs[name]
            constants[name]["heat_power_w"] = (
                inputs["heat_power_w"]
                if component.model == "ideal_heat_source"
                else -inputs["heat_demand_w"]
            )
        channels[name] = ["inlet_temperature_k", "outlet_temperature_k"]
        channels[name] += list(constants[name])
    simulation = Simulation(
        blocks,
        connections,
        Solver=RKBS32,
        log=False,
        dt=min(options.initial_dt_s, options.max_dt_s, scenario.duration_s),
        dt_max=min(options.max_dt_s, scenario.duration_s),
        tolerance_lte_abs=options.absolute_tolerance,
        tolerance_lte_rel=options.relative_tolerance,
    )
    manifest = result_metadata(plant.components, channels)
    manifest.update(
        plant=plant.model_dump(by_alias=True), scenario=scenario.model_dump()
    )
    return Runtime(
        simulation,
        scopes,
        models,
        scenario,
        component_scopes,
        manifest,
        constants,
    )


def simulate(scenario_path: Path) -> Runtime:
    return build_simulation(*load_configuration(scenario_path)).run()
