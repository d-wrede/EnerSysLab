"""Versioned SI configuration contracts; no simulation or hydraulic solver."""

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Water(Contract):
    density_kg_per_m3: Positive
    specific_heat_j_per_kg_k: Positive


class TankParameters(Contract):
    volume_m3: Positive
    ua_w_per_k: NonNegative


class FlowParameters(Contract):
    mass_flow_kg_per_s: Positive


class SourceParameters(Contract):
    nominal_heat_power_w: Positive


class TankState(Contract):
    temperature_k: Positive


class TankInputs(Contract):
    ambient_temperature_k: Positive


class SourceInputs(Contract):
    heat_power_w: NonNegative


class LoadInputs(Contract):
    heat_demand_w: NonNegative
    required_supply_temperature_k: Positive


@dataclass(frozen=True)
class ModelDefinition:
    """Registered configuration contract, not a physics implementation.

    Port pairs describe independent inlet/outlet paths through a component.
    All ports carry water with mass flow in kg/s and temperature in K.
    """

    kind: str
    parameters: type[Contract]
    paths: tuple[tuple[str, str], ...]
    state: type[Contract] = Contract
    inputs: type[Contract] = Contract

    @property
    def ports(self) -> dict[str, str]:
        return {
            port: direction
            for inlet, outlet in self.paths
            for port, direction in ((inlet, "inlet"), (outlet, "outlet"))
        }


MODEL_REGISTRY: dict[str, ModelDefinition] = {}


def register_model(name: str, definition: ModelDefinition) -> None:
    if name in MODEL_REGISTRY:
        raise ValueError(f"Model {name!r} is already registered")
    ports = [port for pair in definition.paths for port in pair]
    if not ports or len(ports) != len(set(ports)):
        raise ValueError(f"Model {name!r} needs unique inlet/outlet ports")
    MODEL_REGISTRY[name] = definition


register_model(
    "mixed_water_tank",
    ModelDefinition(
        "thermal_storage",
        TankParameters,
        (("charge_in", "charge_out"), ("discharge_in", "discharge_out")),
        TankState,
        TankInputs,
    ),
)
register_model(
    "prescribed_mass_flow",
    ModelDefinition("pump", FlowParameters, (("inlet", "outlet"),)),
)
register_model(
    "ideal_heat_source",
    ModelDefinition(
        "heat_generator",
        SourceParameters,
        (("inlet", "outlet"),),
        inputs=SourceInputs,
    ),
)
register_model(
    "prescribed_heat_demand",
    ModelDefinition(
        "thermal_load",
        Contract,
        (("inlet", "outlet"),),
        inputs=LoadInputs,
    ),
)


class Component(Contract):
    kind: str
    model: str
    medium: str
    parameters: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def registered_model(self) -> Self:
        definition = MODEL_REGISTRY.get(self.model)
        if definition is None:
            raise ValueError(
                f"Unknown model {self.model!r}; registered models: "
                + ", ".join(sorted(MODEL_REGISTRY))
            )
        if self.kind != definition.kind:
            raise ValueError(
                f"Model {self.model!r} requires kind {definition.kind!r}"
            )
        self.parameters = definition.parameters.model_validate(
            self.parameters
        ).model_dump()
        return self


class Connection(Contract):
    source: str = Field(alias="from", pattern=r"^[a-z][a-z0-9_]*\.[a-z_]+$")
    target: str = Field(alias="to", pattern=r"^[a-z][a-z0-9_]*\.[a-z_]+$")


class Plant(Contract):
    schema_version: Literal["0.1"]
    media: dict[Identifier, Water] = Field(min_length=1)
    components: dict[Identifier, Component] = Field(min_length=1)
    connections: list[Connection]

    @model_validator(mode="after")
    def topology(self) -> Self:
        ports: dict[str, tuple[str, str]] = {}
        for name, component in self.components.items():
            if component.medium not in self.media:
                raise ValueError(
                    f"Component {name!r}: unknown medium {component.medium!r}"
                )
            for port, direction in MODEL_REGISTRY[
                component.model
            ].ports.items():
                ports[f"{name}.{port}"] = (direction, component.medium)

        used: set[str] = set()
        for connection in self.connections:
            for endpoint, direction in (
                (connection.source, "outlet"),
                (connection.target, "inlet"),
            ):
                if endpoint not in ports:
                    raise ValueError(f"Unknown port {endpoint!r}")
                if ports[endpoint][0] != direction:
                    raise ValueError(
                        f"Port {endpoint!r} must be an {direction}"
                    )
                if endpoint in used:
                    raise ValueError(f"Port {endpoint!r} is connected twice")
                used.add(endpoint)
            if ports[connection.source][1] != ports[connection.target][1]:
                raise ValueError(
                    f"Incompatible media: {connection.source} -> "
                    f"{connection.target}"
                )
        missing = sorted(ports.keys() - used)
        if missing:
            raise ValueError(
                "Open circuit (missing supply/return connection); "
                "unconnected required ports: " + ", ".join(missing)
            )
        self._check_flows()
        return self

    def _check_flows(self) -> None:
        """Each closed path needs a driver and a consistent prescribed flow."""
        successors = {c.source: c.target for c in self.connections}
        for name, component in self.components.items():
            for inlet, outlet in MODEL_REGISTRY[component.model].paths:
                successors[f"{name}.{inlet}"] = f"{name}.{outlet}"
        remaining = set(successors)
        while remaining:
            start = min(remaining)
            endpoint = start
            cycle: set[str] = set()
            while endpoint not in cycle:
                cycle.add(endpoint)
                endpoint = successors[endpoint]
            remaining -= cycle
            drivers = {
                port.split(".")[0]
                for port in cycle
                if self.components[port.split(".")[0]].model
                == "prescribed_mass_flow"
            }
            if not drivers:
                raise ValueError(
                    f"Circuit at {start!r} has no prescribed flow"
                )
            flows = {
                self.components[name].parameters["mass_flow_kg_per_s"]
                for name in drivers
            }
            if len(flows) != 1:
                raise ValueError(
                    f"Conflicting prescribed mass flows in {sorted(drivers)}"
                )


class SolverOptions(Contract):
    """Adaptive RKBS32 tolerances (state units and relative error)."""

    initial_dt_s: Positive = 60.0
    max_dt_s: Positive = 600.0
    absolute_tolerance: Positive = 1e-8
    relative_tolerance: Positive = 1e-8


class Scenario(Contract):
    schema_version: Literal["0.1"]
    plant: str = Field(min_length=1)
    duration_s: Positive
    solver: SolverOptions = Field(default_factory=SolverOptions)
    initial_state: dict[str, dict] = Field(default_factory=dict)
    inputs: dict[str, dict] = Field(default_factory=dict)

    def validate_for(self, plant: Plant) -> None:
        for section in ("initial_state", "inputs"):
            values = getattr(self, section)
            unknown = values.keys() - plant.components.keys()
            if unknown:
                raise ValueError(
                    f"{section}: unknown components {sorted(unknown)}"
                )
            for name, component in plant.components.items():
                definition = MODEL_REGISTRY[component.model]
                schema = (
                    definition.state
                    if section == "initial_state"
                    else definition.inputs
                )
                try:
                    validated = schema.model_validate(values.get(name, {}))
                except ValueError as exc:
                    raise ValueError(f"{section}.{name}: {exc}") from exc
                if (
                    component.model == "ideal_heat_source"
                    and section == "inputs"
                    and validated.model_dump()["heat_power_w"]
                    > component.parameters["nominal_heat_power_w"]
                ):
                    raise ValueError(
                        f"inputs.{name}.heat_power_w exceeds nominal power"
                    )


def read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def load_configuration(scenario_path: Path) -> tuple[Plant, Scenario]:
    """Resolve the plant relative to the scenario, independent of cwd."""
    scenario = Scenario.model_validate(read_yaml(scenario_path))
    plant_path = scenario_path.parent / scenario.plant
    plant = Plant.model_validate(read_yaml(plant_path))
    scenario.validate_for(plant)
    return plant, scenario
