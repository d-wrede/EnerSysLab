"""Explicit bounded modular heat-supply layout using shared model contracts."""

from typing import Literal

from pydantic import Field, model_validator

from enersyslab.config import (
    Component,
    Contract,
    Identifier,
    NonNegative,
    PelletCascadeController,
    Positive,
    VersionedContract,
    Water,
    _normalize_quantities,
)
from enersyslab.modular_config import Link


class SupplyLayout(Contract):
    pump: Identifier
    boilers: list[Identifier] = Field(min_length=2, max_length=2)
    load: Identifier


class SupplyGroup(Contract):
    id: Identifier
    kind: Literal["interval"]
    strategy: Literal["analytic"]
    members: list[Identifier]


class SupplyPlant(VersionedContract):
    components: dict[Identifier, Component]
    media: dict[Identifier, Water]
    connections: list[Link]
    layout: SupplyLayout
    execution_groups: list[SupplyGroup] = Field(min_length=1, max_length=1)

    @model_validator(mode="after")
    def bounded_graph(self):
        a, c = self.layout, self.components
        order = [a.pump, *a.boilers, a.load]
        if len(set(order)) != len(order) or set(order) != set(c):
            raise ValueError(
                "Every component requires one distinct layout role"
            )
        expected = [
            "prescribed_mass_flow",
            "pellet_boiler_dynamic",
            "pellet_boiler_dynamic",
            "aggregate_heat_substation",
        ]
        for name, model in zip(order, expected, strict=True):
            if c[name].model != model:
                raise ValueError(f"Role {name} requires model {model}")
        media = {item.medium for item in c.values()}
        if len(media) != 1 or not media <= self.media.keys():
            raise ValueError(
                "All connected components require one declared medium"
            )
        pump = c[a.pump].parameters
        if pump["mixing_bypass"] or pump["minimum_mass_flow_kg_per_s"] is None:
            raise ValueError(
                "Network pump requires explicit flow bounds and no bypass"
            )
        links = [
            (f"{x}.outlet", f"{y}.inlet")
            for x, y in zip(order, [*order[1:], order[0]], strict=True)
        ]
        actual = [(link.source, link.target) for link in self.connections]
        if len(actual) != len(links) or set(actual) != set(links):
            raise ValueError(
                "Complete oriented pump/boiler/substation loop required"
            )
        if len({link.id for link in self.connections}) != len(links):
            raise ValueError("Connection interface IDs must be unique")
        members = self.execution_groups[0].members
        if len(members) != len(set(members)) or set(members) != set(c):
            raise ValueError(
                "Execution group must own each component exactly once"
            )
        return self


class SupplyControls(VersionedContract):
    @model_validator(mode="before")
    @classmethod
    def input_units(cls, data):
        if isinstance(data, dict) and data.get("schema_version") == "0.2":
            data = {
                **data,
                "cascade": _normalize_quantities(data.get("cascade", {})),
            }
        return data

    pump: Identifier
    cascade: PelletCascadeController


class SupplyForcing(Contract):
    time_s: NonNegative
    heat_demand_w: NonNegative
    required_supply_temperature_k: Positive


class SupplyInitial(Contract):
    mode: Literal[0, 1, 2] = 0
    start_remaining_s: NonNegative = 0.0


class SupplyScenario(VersionedContract):
    @model_validator(mode="before")
    @classmethod
    def input_units(cls, data):
        if isinstance(data, dict) and data.get("schema_version") == "0.2":
            data = {
                **data,
                "inputs": [
                    _normalize_quantities(value)
                    for value in data.get("inputs", [])
                ],
            }
        return data

    duration_s: Positive
    max_dt_s: Positive
    initial_state: dict[Identifier, SupplyInitial]
    inputs: list[SupplyForcing] = Field(min_length=1)


class SupplyReference(Contract):
    modular_version: Literal["heat-supply-1"]
    plant: str
    controls: str
    scenario: SupplyScenario


class SupplyConfiguration(Contract):
    plant: SupplyPlant
    controls: SupplyControls
    scenario: SupplyScenario

    @model_validator(mode="after")
    def references(self):
        a, controls, s = self.plant.layout, self.controls, self.scenario
        cascade = controls.cascade
        if (cascade.actuator, cascade.follower) != tuple(a.boilers):
            raise ValueError("Cascade must own the ordered layout boilers")
        if controls.pump != a.pump:
            raise ValueError("Flow controller must own the layout pump")
        if set(s.initial_state) != set(a.boilers):
            raise ValueError(
                "Initial state must name exactly the boiler state owners"
            )
        for name, initial in s.initial_state.items():
            duration = self.plant.components[name].parameters[
                "start_duration_s"
            ]
            if (
                initial.mode == 1
                and not 0 < initial.start_remaining_s <= duration
            ) or (initial.mode != 1 and initial.start_remaining_s != 0):
                raise ValueError(
                    "Startup time must match boiler mode and duration"
                )
        epochs = [f.time_s for f in s.inputs]
        if (
            epochs[0] != 0
            or any(y <= x for x, y in zip(epochs, epochs[1:], strict=False))
            or epochs[-1] >= s.duration_s
        ):
            raise ValueError(
                "Input epochs must increase from zero before scenario end"
            )
        return self
