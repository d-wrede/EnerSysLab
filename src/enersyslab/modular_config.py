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
    PelletCascadeController,
    Positive,
    StratifiedInputs,
    StratifiedState,
    TankState,
    VersionedContract,
    Water,
    _normalize_quantities,
)
from enersyslab.config import (
    Controls as RoutingControls,
)
from enersyslab.numerical_options import RoutedNumerics
from enersyslab.result_processing import PlotRequest, ResultExport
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


class ComponentPlant(VersionedContract):
    """Shared registered components, media and physical interface namespace."""

    components: dict[Identifier, Component]
    media: dict[Identifier, Water]
    connections: list[Link]

    @model_validator(mode="after")
    def physical_interfaces(self):
        ids = [link.id for link in self.connections]
        if len(ids) != len(set(ids)):
            raise ValueError("Connection interface IDs must be unique")
        if any(c.medium not in self.media for c in self.components.values()):
            raise ValueError("Every component requires a declared medium")
        return self

    def validate_ports(self):
        ports = {
            f"{name}.{port}"
            for name, item in self.components.items()
            for port in MODEL_REGISTRY[item.model].ports
        }
        if any(
            endpoint not in ports
            for link in self.connections
            for endpoint in (link.source, link.target)
        ):
            raise ValueError("Unknown physical port in connection")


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
    strategy: Literal[
        "root", "iterative", "explicit-single", "explicit", "analytic"
    ]
    members: list[Identifier] = Field(min_length=1)
    temperature_tolerance_k: Positive | None = None
    nonlinear_solver: Literal["hybr", "production"] = "hybr"


class Plant(ComponentPlant):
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
        self.validate_ports()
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
    result_export: ResultExport = Field(
        default_factory=ResultExport,
        exclude_if=lambda value: value == ResultExport(),
    )
    result_plots: PlotRequest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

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


class SupplyLayout(Contract):
    pump: Identifier
    boilers: list[Identifier] = Field(min_length=2, max_length=2)
    load: Identifier


class SupplyGroup(Contract):
    id: Identifier
    kind: Literal["interval"]
    strategy: Literal["analytic"]
    members: list[Identifier]


class SupplyPlant(ComponentPlant):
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
        self.validate_ports()
        links = [
            (f"{x}.outlet", f"{y}.inlet")
            for x, y in zip(order, [*order[1:], order[0]], strict=True)
        ]
        actual = [(link.source, link.target) for link in self.connections]
        if len(actual) != len(links) or set(actual) != set(links):
            raise ValueError(
                "Complete oriented pump/boiler/substation loop required"
            )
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
    result_export: ResultExport = Field(
        default_factory=ResultExport,
        exclude_if=lambda value: value == ResultExport(),
    )
    result_plots: PlotRequest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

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


class RoutedLayout(Contract):
    """Independent storage circuits and a preheated network."""

    solar_collector: Identifier
    solar_pump: Identifier
    supply_pipe: Identifier
    return_pipe: Identifier
    storage: Identifier
    buffer: Identifier
    buffer_charge_pump: Identifier
    buffer_discharge_pump: Identifier
    network_pump: Identifier
    boilers: list[Identifier] = Field(min_length=2, max_length=2)
    load: Identifier

    # Omit the inactive selector to preserve archived C3 configuration hashes.
    buffer_charge_source: Literal["solar", "pellet"] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @property
    def stores(self):
        return [self.storage, self.buffer]


class RoutedForcing(Contract):
    time_s: NonNegative = 0
    irradiance_w_per_m2: NonNegative = 0
    ambient_temperature_k: Positive = 293.15
    heat_demand_w: NonNegative = 0
    supply_temperature_k: Positive = 333.15
    return_temperature_k: Positive = 318.15
    charge_enabled: bool = True


class RoutedSources(Contract):
    weather_csv: str
    solar_csv: str
    demand_csv: str
    time_offset_s: NonNegative = 0


class PlantConfiguration(ComponentPlant):
    """One registry-backed plant with explicitly bounded assembly layouts."""

    assemblies: dict[Identifier, Layout | SupplyLayout | RoutedLayout] = Field(
        min_length=1
    )
    execution_groups: list[Group] = Field(min_length=1)


class PlantControls(VersionedContract):
    assemblies: dict[Identifier, Controls | SupplyControls | RoutingControls]


class ThermalDiagnostics(Contract):
    network_component: Identifier | None = None
    reference_temperature_k: Positive = 273.15
    ambient_temperature_k: Positive = 283.15
    supply_temperature_k: Positive = 333.15
    return_temperature_k: Positive = 318.15
    minimum_temperature_k: Positive = 283.15
    maximum_temperature_k: Positive = 363.15
    thresholds_k: list[Positive] = Field(
        default_factory=lambda: [283.15, 313.15, 333.15, 353.15]
    )

    @model_validator(mode="after")
    def temperature_order(self):
        if self.supply_temperature_k < self.return_temperature_k:
            raise ValueError(
                "Diagnostic supply must be at least return temperature"
            )
        if self.maximum_temperature_k <= self.minimum_temperature_k:
            raise ValueError(
                "Diagnostic maximum must exceed minimum temperature"
            )
        return self


class PlantScenario(VersionedContract):
    result_plots: PlotRequest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    result_export: ResultExport = Field(
        default_factory=ResultExport,
        exclude_if=lambda value: value == ResultExport(),
    )
    thermal_metric_display: dict[Identifier, list[str]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    thermal_diagnostics: dict[Identifier, ThermalDiagnostics] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    routed_numerics: RoutedNumerics = Field(default_factory=RoutedNumerics)
    numerical_profile: (
        Literal["detailed", "engineering", "screening"] | None
    ) = None
    duration_s: Positive
    max_dt_s: Positive
    initial_state: dict[Identifier, InitialState | SupplyInitial | TankState]
    storage_inputs: dict[Identifier, StratifiedInputs] = Field(
        default_factory=dict
    )
    inputs: dict[
        Identifier, list[Forcing] | list[SupplyForcing] | list[RoutedForcing]
    ]
    sources: dict[Identifier, RoutedSources] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def numerical_defaults(cls, data):
        """Resolve only missing numerical values; never select physics."""
        steps = {"detailed": 75, "engineering": 300, "screening": 900}
        if (
            isinstance(data, dict)
            and isinstance(data.get("numerical_profile"), str)
            and data["numerical_profile"] in steps
        ):
            data = dict(data)
            data.setdefault("max_dt_s", steps[data["numerical_profile"]])
        return data

    @model_validator(mode="before")
    @classmethod
    def input_units(cls, data):
        if isinstance(data, dict) and data.get("schema_version") == "0.2":
            data = dict(data)
            if "routed_numerics" in data:
                data["routed_numerics"] = _normalize_quantities(
                    data["routed_numerics"]
                )
            data["thermal_diagnostics"] = {
                name: _normalize_quantities(value)
                for name, value in data.get("thermal_diagnostics", {}).items()
            }
            data["storage_inputs"] = {
                name: _normalize_quantities(value)
                for name, value in data.get("storage_inputs", {}).items()
            }
            data["inputs"] = {
                name: [_normalize_quantities(value) for value in values]
                for name, values in data.get("inputs", {}).items()
            }
        return data


class PlantReference(Contract):
    modular_version: Literal["plant-1"]
    plant: str
    controls: str
    scenario: PlantScenario


def layout_members(layout):
    """Physical ownership for the two demonstrated assembly capabilities."""
    if isinstance(layout, RoutedLayout):
        return [
            v
            for k, v in layout.model_dump().items()
            if k not in ("boilers", "buffer_charge_source")
        ] + list(layout.boilers)
    if isinstance(layout, Layout):
        return [
            layout.hot,
            layout.cold,
            *layout.stores,
            layout.load,
            *layout.charge_path,
        ]
    return [layout.pump, *layout.boilers, layout.load]


class ModularConfiguration(Contract):
    """Shared component, port, controller and state ownership namespace.

    Existing bounded validators validate each numerical subproblem. Assemblies
    currently have separate physical circuits; cross-assembly routing requires
    an explicit assembly capability, never an inferred topology.
    """

    plant: PlantConfiguration
    controls: PlantControls
    scenario: PlantScenario

    @model_validator(mode="after")
    def diagnostic_components(self):
        components = self.plant.components
        for name, settings in self.scenario.thermal_diagnostics.items():
            network = settings.network_component
            if network is not None and (
                network not in components
                or components[network].kind != "thermal_load"
            ):
                raise ValueError(
                    f"Diagnostic network requires a thermal load: {network}"
                )
            if (
                name not in components
                or components[name].kind != "thermal_storage"
            ):
                raise ValueError(
                    f"Thermal diagnostics require a storage: {name}"
                )
        unknown = set(self.scenario.thermal_metric_display) - set(components)
        if unknown:
            raise ValueError(
                f"Unknown metric display components: {sorted(unknown)}"
            )
        return self

    def assembly_configuration(self, name):
        p, s = self.plant, self.scenario
        layout = p.assemblies[name]
        if isinstance(layout, RoutedLayout):
            from enersyslab.routed_config import validate_routed

            return validate_routed(self, name)
        members = set(layout_members(layout))
        stores = set(layout.stores) if isinstance(layout, Layout) else set()
        states = stores if stores else set(layout.boilers)
        plant = dict(
            schema_version="0.1",
            components={n: p.components[n] for n in members},
            media=p.media,
            connections=[
                link
                for link in p.connections
                if link.source.split(".")[0] in members
            ],
            layout=layout,
            execution_groups=[
                g.model_dump(exclude_none=True)
                for g in p.execution_groups
                if set(g.members) <= members
            ],
        )
        scenario = dict(
            schema_version="0.1",
            duration_s=s.duration_s,
            max_dt_s=s.max_dt_s,
            initial_state={n: s.initial_state[n] for n in states},
            inputs=s.inputs[name],
            result_export=s.result_export,
            result_plots=s.result_plots,
        )
        if stores:
            scenario["storage_inputs"] = {
                n: value
                for n, value in s.storage_inputs.items()
                if n in stores
            }
            return Configuration(
                plant=plant,
                controls=self.controls.assemblies[name],
                scenario=scenario,
            )
        # Supply groups deliberately have no TES temperature tolerance.
        for group in plant["execution_groups"]:
            if group.pop("nonlinear_solver", "hybr") != "hybr":
                raise ValueError("Analytic supply has no nonlinear solver")
            if group.get("temperature_tolerance_k") is not None:
                raise ValueError(
                    "Analytic supply has no temperature tolerance"
                )
            group.pop("temperature_tolerance_k", None)
        return SupplyConfiguration(
            plant=plant,
            controls=self.controls.assemblies[name],
            scenario=scenario,
        )

    @model_validator(mode="after")
    def ownership(self):
        p, s = self.plant, self.scenario
        p.validate_ports()
        names = set(p.assemblies)
        if names != set(self.controls.assemblies) or names != set(s.inputs):
            raise ValueError("Controls and inputs must name every assembly")
        roles = [
            n
            for layout in p.assemblies.values()
            for n in layout_members(layout)
        ]
        if len(roles) != len(set(roles)) or set(roles) != set(p.components):
            raise ValueError("Each component requires one assembly owner")
        groups = p.execution_groups
        if len({g.id for g in groups}) != len(groups):
            raise ValueError("Execution group IDs must be unique")
        owned = [n for g in groups for n in g.members]
        if len(owned) != len(set(owned)) or set(owned) != set(p.components):
            raise ValueError("Groups must own every component exactly once")
        stores = {
            n
            for a in p.assemblies.values()
            if isinstance(a, (Layout, RoutedLayout))
            for n in a.stores
        }
        boilers = {
            n
            for a in p.assemblies.values()
            if isinstance(a, (SupplyLayout, RoutedLayout))
            for n in a.boilers
        }
        if set(s.initial_state) != stores | boilers:
            raise ValueError(
                "Initial state must name exactly all state owners"
            )
        if not set(s.storage_inputs) <= stores:
            raise ValueError("Storage inputs require a storage owner")
        if not set(s.sources) <= names or any(
            not isinstance(p.assemblies[n], RoutedLayout) for n in s.sources
        ):
            raise ValueError("Data sources require a routed assembly owner")
        # Projection validates models, media, links, ordered group membership,
        # actuator ownership, state profiles, forcing epochs and SI limits.
        for name in p.assemblies:
            self.assembly_configuration(name)
        return self


def _load_modular(path):
    """Resolve plant/control paths relative to the YAML entry point."""
    path = Path(path).resolve()
    raw = read_yaml(path)
    if isinstance(raw, dict) and raw.get("modular_version") == "heat-supply-1":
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
    if isinstance(raw, dict) and raw.get("modular_version") == "plant-1":
        entry = PlantReference.model_validate(raw)
        for source in entry.scenario.sources.values():
            for field in ("weather_csv", "solar_csv", "demand_csv"):
                setattr(
                    source,
                    field,
                    str((path.parent / getattr(source, field)).resolve()),
                )
        return ModularConfiguration(
            plant=PlantConfiguration.model_validate(
                read_yaml(path.parent / entry.plant)
            ),
            controls=PlantControls.model_validate(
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


def load_modular(path, *, initial_state_from=None, duration_s=None):
    """Load and revalidate physical restart and short-run overrides."""
    from enersyslab.config import RestartState

    config = _load_modular(path)
    data = config.model_dump()
    if initial_state_from is not None:
        restart = Path(initial_state_from)
        if restart.is_dir():
            restart /= "restart_state.yaml"
        saved = RestartState.model_validate(read_yaml(restart))
        for name, state in saved.initial_state.items():
            component = config.plant.components.get(name)
            if component is None or component.kind != "thermal_storage":
                raise ValueError(f"Restart state: unknown storage {name!r}")
            if name not in config.scenario.initial_state:
                raise ValueError(f"Restart state: unowned storage {name!r}")
            # RestartState has already normalized each payload to SI.
            state_type = (
                TankState
                if component.model == "mixed_water_tank"
                else InitialState
            )
            data["scenario"]["initial_state"][name] = state_type(
                **state
            ).model_dump()
    if duration_s is not None:
        if duration_s > config.scenario.duration_s:
            raise ValueError(
                "Duration override must not exceed configured duration"
            )
        data["scenario"]["duration_s"] = duration_s
        inputs = data["scenario"]["inputs"]
        schedules = inputs.values() if isinstance(inputs, dict) else [inputs]
        for schedule in schedules:
            schedule[:] = [f for f in schedule if f["time_s"] < duration_s]
    return type(config).model_validate(data)
