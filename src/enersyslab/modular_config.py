"""Bounded two-header configuration using the shared model registry."""

from dataclasses import fields
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, TypeAdapter, field_validator, model_validator

from enersyslab.config import (
    MODEL_REGISTRY,
    Component,
    Contract,
    GroundParameters,
    Identifier,
    NonNegative,
    Positive,
    StratifiedInputs,
    StratifiedState,
    VersionedContract,
    Water,
    _normalize_quantities,
)
from enersyslab.solar_control import SampledSolarConfig


class UniqueLoader(yaml.SafeLoader):
    """Reject duplicate YAML keys before a dictionary can hide ownership."""


def _mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ValueError(f"Duplicate YAML key: {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping
)


def read_yaml(path):
    return yaml.load(Path(path).read_text(), Loader=UniqueLoader)


class Link(Contract):
    id: Identifier
    source: str
    target: str


class Layout(Contract):
    hot: Identifier
    cold: Identifier
    storage: Identifier
    buffer: Identifier | None = None
    load: Identifier
    charge_path: list[Identifier] = Field(min_length=4)

    @property
    def stores(self):
        """Storage order from the hot header towards the cold header."""
        return [self.storage] + ([self.buffer] if self.buffer else [])


class Group(Contract):
    id: Identifier
    kind: Literal["algebraic", "interval"]
    strategy: Literal["root", "iterative", "explicit-single"]
    members: list[Identifier] = Field(min_length=1)
    temperature_tolerance_k: Positive | None = None


class Plant(VersionedContract):
    components: dict[Identifier, Component]
    media: dict[Identifier, Water]
    connections: list[Link]
    layout: Layout
    execution_groups: list[Group]

    @model_validator(mode="after")
    def supported_graph(self):
        c, a = self.components, self.layout
        roles = [a.hot, a.cold, *a.stores, a.load, *a.charge_path]
        if len(set(roles)) != len(roles) or set(roles) != set(c):
            raise ValueError(
                "Every component must have exactly one layout role"
            )
        expected = {
            a.hot: "thermal_junction",
            a.cold: "thermal_junction",
            a.load: "bounded_heat_demand",
            a.charge_path[0]: "prescribed_mass_flow",
        }
        for name, model in expected.items():
            if c[name].model != model:
                raise ValueError(f"Role {name} requires model {model}")
        for name in a.stores:
            if c[name].model not in ("tes_1d_two_port", "tes_1d_storage"):
                raise ValueError(
                    f"Role {name} requires model tes_1d_two_port "
                    "or tes_1d_storage"
                )
        models = [c[n].model for n in a.charge_path[1:]]
        # One return pipe; one collector; one or two supply pipes.
        if models not in (
            [
                "stationary_thermal_pipe",
                "quadratic_collector",
                "stationary_thermal_pipe",
            ],
            [
                "stationary_thermal_pipe",
                "quadratic_collector",
                "stationary_thermal_pipe",
                "stationary_thermal_pipe",
            ],
        ):
            raise ValueError(
                "Unsupported charge path: pump, return pipe, "
                "collector, supply pipe, optional supply pipe"
            )
        supply_ambients = {
            c[name].parameters["ambient_temperature_k"]
            for name in a.charge_path[3:]
        }
        if len(supply_ambients) != 1:
            raise ValueError(
                "Series supply pipes require equal ambient temperatures"
            )
        media = {item.medium for item in c.values()}
        if len(media) != 1 or not media <= self.media.keys():
            raise ValueError(
                "All connected components require one declared medium"
            )
        ports = {
            f"{name}.{port}"
            for name, item in c.items()
            for port in MODEL_REGISTRY[item.model].ports
        }
        links = [(f"{a.cold}.solar", f"{a.charge_path[0]}.inlet")]
        links.extend(
            (f"{left}.outlet", f"{right}.inlet")
            for left, right in zip(
                a.charge_path, a.charge_path[1:], strict=False
            )
        )
        links.extend(
            [
                (f"{a.charge_path[-1]}.outlet", f"{a.hot}.solar"),
                (f"{a.hot}.load", f"{a.load}.inlet"),
                (f"{a.load}.outlet", f"{a.cold}.load"),
                (f"{a.hot}.storage", f"{a.storage}.upper"),
                (f"{a.stores[-1]}.lower", f"{a.cold}.storage"),
            ]
        )
        links.extend(
            (f"{left}.lower", f"{right}.upper")
            for left, right in zip(a.stores, a.stores[1:], strict=False)
        )
        actual = [(link.source, link.target) for link in self.connections]
        ids = [link.id for link in self.connections]
        if len(set(ids)) != len(ids):
            raise ValueError("Connection interface IDs must be unique")
        if any(endpoint not in ports for pair in actual for endpoint in pair):
            raise ValueError("Unknown physical port in connection")
        if len(actual) != len(links) or set(actual) != set(links):
            raise ValueError(
                "Unsupported topology or flow orientation; complete "
                "charge/load return paths and two storage links required"
            )
        groups = self.execution_groups
        if len(groups) != 2 or len({g.id for g in groups}) != 2:
            raise ValueError(
                "Exactly two uniquely identified execution groups required"
            )
        owned = [name for group in groups for name in group.members]
        if len(owned) != len(set(owned)) or set(owned) != set(c):
            raise ValueError(
                "Execution groups must own every component exactly once"
            )
        algebraic = [g for g in groups if g.kind == "algebraic"]
        interval = [g for g in groups if g.kind == "interval"]
        if (
            len(algebraic) != 1
            or len(interval) != 1
            or algebraic[0].strategy != "root"
            or set(algebraic[0].members) != set(c) - set(a.stores)
            or interval[0].members != a.stores
            or interval[0].strategy not in ("iterative", "explicit-single")
        ):
            raise ValueError(
                "Supported groups: root algebraic circuit and one TES interval"
            )
        if interval[0].strategy == "explicit-single" and any(
            c[name].parameters["solver"] != "explicit"
            or c[name].parameters.get("loss_model") == "transient_ground"
            for name in a.stores
        ):
            raise ValueError(
                "Explicit-single requires the explicit TES adapter "
                "without transient ground"
            )
        return self


class Controls(VersionedContract):
    @model_validator(mode="before")
    @classmethod
    def input_units(cls, data):
        if isinstance(data, dict) and data.get("schema_version") == "0.2":
            return {**_normalize_quantities(data), "schema_version": "0.1"}
        return data

    variant: Literal["A", "C"]
    pump: Identifier
    sample_period_s: Positive
    solar: SampledSolarConfig = Field(default_factory=SampledSolarConfig)
    maximum_temperature_k: Positive

    @field_validator("solar", mode="before")
    @classmethod
    def solar_parameters(cls, value):
        if isinstance(value, dict) and value.keys() - {
            f.name for f in fields(SampledSolarConfig)
        }:
            raise ValueError("Unknown solar controller parameter")
        return TypeAdapter(SampledSolarConfig).validate_python(value)


class Forcing(Contract):
    time_s: NonNegative
    irradiance_w_per_m2: NonNegative
    ambient_temperature_k: Positive
    required_supply_temperature_k: Positive
    charge_enabled: bool
    demand_mass_flow_kg_per_s: NonNegative
    heat_demand_w: NonNegative
    load_supply_temperature_k: Positive
    load_return_temperature_k: Positive

    @model_validator(mode="after")
    def load_temperatures(self):
        if self.load_supply_temperature_k <= self.load_return_temperature_k:
            raise ValueError("Load supply must exceed return temperature")
        return self


class InitialState(StratifiedState):
    """Existing water and optional ground initial profiles, per owner."""


class Scenario(VersionedContract):
    @model_validator(mode="before")
    @classmethod
    def input_units(cls, data):
        if isinstance(data, dict) and data.get("schema_version") == "0.2":
            data = dict(data)
            data["storage_inputs"] = {
                name: _normalize_quantities(value)
                for name, value in data.get("storage_inputs", {}).items()
            }
            data["inputs"] = [
                _normalize_quantities(value)
                for value in data.get("inputs", [])
            ]
        return data

    duration_s: Positive
    max_dt_s: Positive
    initial_state: dict[Identifier, InitialState]
    storage_inputs: dict[Identifier, StratifiedInputs] = Field(
        default_factory=dict
    )
    inputs: list[Forcing] = Field(min_length=1)


class Reference(Contract):
    modular_version: Literal["1"]
    plant: str
    controls: str
    scenario: Scenario


class Configuration(Contract):
    plant: Plant
    controls: Controls
    scenario: Scenario

    @model_validator(mode="after")
    def cross_references(self):
        p, control, s = self.plant, self.controls, self.scenario
        a = p.layout
        if control.pump != a.charge_path[0]:
            raise ValueError("Solar controller must own the sole charge pump")
        pump = p.components[control.pump].parameters
        if pump["mixing_bypass"]:
            raise ValueError(
                "Stationary circuit does not support a pump bypass"
            )
        if not (
            pump["minimum_mass_flow_kg_per_s"] is not None
            and pump["minimum_mass_flow_kg_per_s"]
            <= control.solar.minimum_flow_kg_per_s
            <= control.solar.maximum_flow_kg_per_s
            <= pump["maximum_mass_flow_kg_per_s"]
        ):
            raise ValueError(
                "Controller flow bounds must lie inside explicit pump bounds"
            )
        if set(s.initial_state) != set(a.stores):
            raise ValueError(
                "Initial state must belong only to the TES state owner"
            )
        physical = {
            name
            for name in a.stores
            if p.components[name].model == "tes_1d_storage"
        }
        if set(s.storage_inputs) != physical:
            raise ValueError(
                "Storage inputs must belong to physical TES owners"
            )
        for name in a.stores:
            state = s.initial_state[name]
            params = p.components[name].parameters
            if len(state.temperatures_k) != params["layers"]:
                raise ValueError("Initial TES temperatures must match layers")
            transient = params.get("loss_model") == "transient_ground"
            supplied = sum(
                value is not None
                for value in (
                    state.ground_temperature_k,
                    state.ground_temperatures_k,
                )
            )
            if supplied != int(transient):
                raise ValueError(
                    "Exactly one ground initial temperature or "
                    "profile required for transient ground only"
                )
            if state.ground_temperatures_k is not None and (
                len(state.ground_temperatures_k) != params["layers"]
                or any(
                    len(row) != params["ground"]["layers"]
                    for row in state.ground_temperatures_k
                )
            ):
                raise ValueError(
                    "Ground profile must match water/ground layers"
                )
            if name in physical:
                boundary = s.storage_inputs[name]
                if (
                    boundary.ambient_temperature_source != "constant"
                    or boundary.ambient_temperature_k is None
                ):
                    raise ValueError(
                        "Modular storage requires constant ambient"
                    )
                if (
                    boundary.far_ground_temperature_k is not None
                ) != transient:
                    raise ValueError(
                        "Far ground temperature required only "
                        "for transient ground"
                    )
            if (
                transient
                and s.max_dt_s
                > GroundParameters.model_validate(params["ground"]).max_dt_s
            ):
                raise ValueError(
                    "max_dt_s exceeds the ground RC stability limit"
                )
        epochs = [f.time_s for f in s.inputs]
        if epochs[0] != 0 or any(
            y <= x for x, y in zip(epochs, epochs[1:], strict=False)
        ):
            raise ValueError(
                "Input epochs must start at zero and strictly increase"
            )
        if epochs[-1] >= s.duration_s:
            raise ValueError("Input change must precede scenario end")
        if any(
            f.required_supply_temperature_k + control.solar.target_reserve_k
            >= control.maximum_temperature_k
            for f in s.inputs
        ):
            raise ValueError(
                "Required solar temperature must be below source cap"
            )
        return self


def load_modular(path):
    """Resolve plant/control paths relative to the YAML entry point."""
    path = Path(path).resolve()
    raw = read_yaml(path)
    if isinstance(raw, dict) and raw.get("modular_version") == "heat-supply-1":
        from enersyslab.heat_supply_config import (
            SupplyConfiguration,
            SupplyControls,
            SupplyPlant,
            SupplyReference,
        )

        entry = SupplyReference.model_validate(raw)
        return SupplyConfiguration(
            plant=SupplyPlant.model_validate(
                read_yaml(path.parent / entry.plant)
            ),
            controls=SupplyControls.model_validate(
                read_yaml(path.parent / entry.controls)
            ),
            scenario=entry.scenario,
        )
    entry = Reference.model_validate(raw)
    return Configuration(
        plant=Plant.model_validate(read_yaml(path.parent / entry.plant)),
        controls=Controls.model_validate(
            read_yaml(path.parent / entry.controls)
        ),
        scenario=entry.scenario,
    )
