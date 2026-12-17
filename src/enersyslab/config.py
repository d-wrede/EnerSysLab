"""Versioned SI configuration contracts; no simulation or hydraulic solver."""

from dataclasses import dataclass
from math import isclose, isfinite, pi, sqrt
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from enersyslab.result_processing import PlotRequest, ResultExport
from enersyslab.units import quantity

Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# Explicit config fields share the result boundary's unit definitions.
INPUT_UNITS = {}
for _name in (
    "indoor_temperature_deg_c",
    "reference_temperature_deg_c",
    "minimum_temperature_deg_c",
    "heating_limit_deg_c",
    "secondary_return_temperature_deg_c",
    "return_temperature_deg_c",
    "supply_temperature_deg_c",
    "load_supply_temperature_deg_c",
    "load_return_temperature_deg_c",
    "design_outdoor_temperature_deg_c",
    "design_supply_temperature_deg_c",
    "minimum_supply_temperature_deg_c",
    "maximum_temperature_deg_c",
    "charge_target_limit_temperature_deg_c",
    "maximum_charge_temperature_deg_c",
    "maximum_storage_temperature_deg_c",
    "charge_temperature_deg_c",
    "maximum_buffer_temperature_deg_c",
    "buffer_target_temperature_deg_c",
    "temperature_deg_c",
    "temperatures_deg_c",
    "outdoor_temperatures_deg_c",
    "return_temperatures_deg_c",
    "ambient_temperature_deg_c",
    "ground_temperature_deg_c",
    "ground_temperatures_deg_c",
    "far_ground_temperature_deg_c",
    "required_supply_temperature_deg_c",
    "start_energy_kwh",
    "minimum_heat_power_kw",
    "restart_hysteresis_kw",
    "stage_on_hysteresis_kw",
    "low_load_threshold_kw",
    "modulating_threshold_kw",
    "stage_off_hysteresis_kw",
    "nominal_heat_power_kw",
    "network_power_tolerance_kw",
    "interface_power_budget_kw",
    "base_demand_kw",
    "heat_power_kw",
    "heat_demand_kw",
):
    _canonical, _unit = quantity(_name, display=True)
    INPUT_UNITS[_name] = (
        _canonical,
        _unit.factor,
        -_unit.offset * _unit.factor,
    )


def _convert_quantity(value, input_name, scale, offset):
    if isinstance(value, list):
        return [
            _convert_quantity(item, input_name, scale, offset)
            for item in value
        ]
    if type(value) not in (int, float):
        raise ValueError(f"{input_name} requires a valid number")
    return value * scale + offset


def _normalize_quantities(values):
    if not isinstance(values, dict):
        return values
    normalized = dict(values)
    for input_name, (canonical, scale, offset) in INPUT_UNITS.items():
        if canonical in values:
            raise ValueError(
                f"Schema 0.2 requires {input_name} instead of {canonical}; "
                "specify each quantity exactly once"
            )
        if input_name not in values:
            continue

        value = normalized.pop(input_name)
        normalized[canonical] = (
            [
                _convert_quantity(item, input_name, scale, offset)
                for item in value
            ]
            if isinstance(value, list)
            else _convert_quantity(value, input_name, scale, offset)
        )
    return normalized


class VersionedContract(Contract):
    """Accept 0.1 SI or 0.2 display units; serialize canonical 0.1 SI.

    Normalized dumps can be revalidated without applying conversions twice.
    Input-file versions and contents remain available through source hashes.
    """

    schema_version: Literal["0.1"]

    @model_validator(mode="before")
    @classmethod
    def normalize_input_units(cls, data):
        if not isinstance(data, dict) or data.get("schema_version") != "0.2":
            return data
        data = dict(data)
        data["schema_version"] = "0.1"
        components = data.get("components")
        if isinstance(components, dict):
            data["components"] = {
                name: {
                    **component,
                    "parameters": _normalize_quantities(
                        component.get("parameters", {})
                    ),
                }
                if isinstance(component, dict)
                else component
                for name, component in components.items()
            }
        if isinstance(data.get("routing"), dict):
            data["routing"] = _normalize_quantities(data["routing"])
        for section in ("controllers", "initial_state", "inputs"):
            values = data.get(section)
            if isinstance(values, dict):
                data[section] = {
                    name: _normalize_quantities(value)
                    for name, value in values.items()
                }
        return data


class Water(Contract):
    density_kg_per_m3: Positive
    specific_heat_j_per_kg_k: Positive


class TankParameters(Contract):
    volume_m3: Positive
    ua_w_per_k: NonNegative


class GroundParameters(Contract):
    conductivity_w_per_m_k: Positive
    density_kg_per_m3: Positive
    specific_heat_j_per_kg_k: Positive
    thickness_m: Positive
    layers: Annotated[int, Field(ge=1)]

    @property
    def max_dt_s(self) -> float:
        """Explicit RC stability limit; water and ground exchange one flux."""
        cell_width = self.thickness_m / self.layers
        resistance = cell_width / self.conductivity_w_per_m_k
        capacity = (
            self.density_kg_per_m3 * self.specific_heat_j_per_kg_k * cell_width
        )
        return resistance * capacity / (4 if self.layers == 1 else 3)


class StratifiedParameters(Contract):
    geometry: Literal["cylinder", "truncated_pyramid"] = "cylinder"
    volume_m3: Positive | None = None
    height_m: Positive
    top_side_length_m: Positive | None = None
    bottom_side_length_m: Positive | None = None
    layers: Annotated[int, Field(ge=2)]
    charge_in_height_m: NonNegative
    charge_out_height_m: NonNegative
    discharge_in_height_m: NonNegative
    discharge_out_height_m: NonNegative
    loss_model: Literal[
        "constant_ambient", "surface_ambient", "transient_ground"
    ]
    ua_w_per_k: NonNegative | None = None
    u_lid_w_per_m2_k: NonNegative | None = None
    u_side_w_per_m2_k: NonNegative | None = None
    u_floor_w_per_m2_k: NonNegative | None = None
    ground: GroundParameters | None = None
    upper_side_boundary: Literal["ground", "air"] = "ground"
    effective_conductivity_w_per_m_k: NonNegative
    advection_scheme: Literal["upwind"]

    @model_validator(mode="after")
    def geometry_and_losses(self) -> Self:
        top, bottom = self.top_side_length_m, self.bottom_side_length_m
        if self.geometry == "cylinder":
            if self.volume_m3 is None:
                raise ValueError("Cylinder requires volume_m3")
            if top is not None or bottom is not None:
                raise ValueError("Side lengths require truncated_pyramid")
        else:
            if top is None or bottom is None:
                raise ValueError(
                    "Truncated pyramid requires both side lengths"
                )
            if top < bottom:
                raise ValueError(
                    "Top side length must be >= bottom side length"
                )
            volume = (
                self.height_m
                / 3
                * (top * top + top * bottom + bottom * bottom)
            )
            if not isfinite(volume):
                raise ValueError("Derived volume must be finite")
            if self.volume_m3 is not None and not isclose(
                self.volume_m3, volume, rel_tol=1e-10, abs_tol=1e-10
            ):
                raise ValueError(
                    "volume_m3 conflicts with geometry dimensions"
                )
            self.volume_m3 = volume

        coefficients = (
            self.u_lid_w_per_m2_k,
            self.u_side_w_per_m2_k,
            self.u_floor_w_per_m2_k,
        )
        if self.loss_model != "transient_ground" and self.ground is not None:
            raise ValueError("Ground parameters require transient_ground")
        if (
            self.loss_model != "transient_ground"
            and self.upper_side_boundary != "ground"
        ):
            raise ValueError("Upper side boundary requires transient_ground")
        if self.loss_model == "transient_ground":
            if self.ground is None or self.u_lid_w_per_m2_k is None:
                raise ValueError("transient_ground requires ground and lid U")
            if any(
                u is not None
                for u in (
                    self.ua_w_per_k,
                    self.u_side_w_per_m2_k,
                    self.u_floor_w_per_m2_k,
                )
            ):
                raise ValueError("Transient ground has no fixed total/side UA")
        elif self.loss_model == "constant_ambient":
            if self.ua_w_per_k is None:
                raise ValueError("constant_ambient requires ua_w_per_k")
            if any(u is not None for u in coefficients):
                raise ValueError("Surface U-values require surface_ambient")
        else:
            if any(u is None for u in coefficients):
                raise ValueError("surface_ambient requires all three U-values")
            ua = sum(
                u * area
                for u, area in zip(
                    coefficients, self.surface_areas_m2, strict=True
                )
            )
            if not isfinite(ua):
                raise ValueError("Derived UA must be finite")
            if self.ua_w_per_k is not None and not isclose(
                self.ua_w_per_k, ua, rel_tol=1e-10, abs_tol=1e-10
            ):
                raise ValueError("ua_w_per_k conflicts with surface U-values")
            self.ua_w_per_k = ua
        return self

    @property
    def surface_areas_m2(self) -> tuple[float, float, float]:
        """Lid, lateral walls and floor; square frustum or cylinder."""
        if self.geometry == "cylinder":
            cap = self.volume_m3 / self.height_m
            return cap, 2 * sqrt(pi * cap) * self.height_m, cap
        top, bottom = self.top_side_length_m, self.bottom_side_length_m
        slant = sqrt(self.height_m**2 + ((top - bottom) / 2) ** 2)
        return top**2, 2 * (top + bottom) * slant, bottom**2

    @model_validator(mode="after")
    def heights(self) -> Self:
        for name in (
            "charge_in",
            "charge_out",
            "discharge_in",
            "discharge_out",
        ):
            if getattr(self, f"{name}_height_m") > self.height_m:
                raise ValueError("Storage port height exceeds storage height")
        if not (
            self.charge_in_height_m > self.charge_out_height_m
            and self.discharge_out_height_m > self.discharge_in_height_m
        ):
            raise ValueError("Charge/discharge ports must connect top/bottom")
        return self


class FlowParameters(Contract):
    mass_flow_kg_per_s: Positive
    mixing_bypass: bool = False
    minimum_mass_flow_kg_per_s: Positive | None = None
    maximum_mass_flow_kg_per_s: Positive | None = None

    @model_validator(mode="after")
    def operating_limits(self) -> Self:
        low = self.minimum_mass_flow_kg_per_s
        high = self.maximum_mass_flow_kg_per_s
        if (low is None) != (high is None):
            raise ValueError("Specify both pump operating flow limits")
        if low is not None and not low <= high <= self.mass_flow_kg_per_s:
            raise ValueError("Require 0 < minimum <= maximum <= design flow")
        return self


class SourceParameters(Contract):
    nominal_heat_power_w: Positive


class PipeParameters(Contract):
    length_m: NonNegative
    linear_loss_w_per_m_k: NonNegative
    ambient_temperature_k: Positive


class SolarParameters(Contract):
    aperture_area_m2: Positive
    optical_efficiency: Annotated[float, Field(gt=0, le=1)]
    loss_w_per_m2_k: Positive


class QuadraticSolarParameters(Contract):
    # Area and coefficients must refer to this same declared surface.
    reference_area_m2: Positive
    reference_area_basis: Literal["aperture", "gross", "absorber"]
    eta_0: Annotated[float, Field(gt=0, le=1)]
    a1_w_per_m2_k: NonNegative
    a2_w_per_m2_k2: NonNegative
    iam_b0: NonNegative | None = None
    iam_table: (
        list[
            Annotated[
                tuple[
                    Annotated[float, Field(ge=0, le=90, allow_inf_nan=False)],
                    Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)],
                ],
                Field(strict=False),
            ]
        ]
        | None
    ) = Field(default=None, exclude_if=lambda value: value is None)
    iam_diffuse: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = (
        Field(default=1.0, exclude_if=lambda value: value == 1.0)
    )

    @model_validator(mode="after")
    def incidence_curve(self) -> Self:
        if self.iam_table is not None:
            if self.iam_b0 is not None:
                raise ValueError("Choose iam_table or iam_b0, not both")
            points = self.iam_table
            if (
                len(points) < 2
                or points[0] != (0, 1)
                or points[-1] != (90, 0)
                or any(
                    a[0] >= b[0]
                    for a, b in zip(points, points[1:], strict=False)
                )
            ):
                raise ValueError(
                    "IAM table requires ordered angles from (0, 1) to (90, 0)"
                )
        return self


class BoilerParameters(SourceParameters):
    efficiency: Annotated[float, Field(gt=0, le=1)]


class DynamicBoilerParameters(SourceParameters):
    minimum_heat_power_w: Positive
    start_duration_s: Positive
    start_energy_j: NonNegative
    minimum_load_efficiency: Annotated[float, Field(gt=0, le=1)]
    nominal_efficiency: Annotated[float, Field(gt=0, le=1)]

    @model_validator(mode="after")
    def load_range(self) -> Self:
        if self.minimum_heat_power_w >= self.nominal_heat_power_w:
            raise ValueError("Minimum boiler power must be below nominal")
        return self


class PelletCascadeController(Contract):
    model: Literal["pellet_cascade"]
    actuator: Identifier
    follower: Identifier
    maximum_temperature_k: Positive
    enabled: bool = True
    restart_hysteresis_w: NonNegative = 5000.0
    stage_on_hysteresis_w: NonNegative = 10000.0
    stage_off_hysteresis_w: NonNegative = 20000.0


class BufferedCascadeController(PelletCascadeController):
    """Routed boiler-buffer policy; domain quantities use SI."""

    model: Literal["buffer_cascade"]
    active_buffer_charging: bool = False
    load_dependent_dispatch: bool = False
    low_load_threshold_w: NonNegative = 60000.0
    modulating_threshold_w: Positive = 85000.0
    residual_smoothing_s: Positive = 1800.0
    mode_debounce_s: NonNegative = 600.0
    buffer_target_temperature_k: Positive = 343.15
    buffer_kp_w_per_k: NonNegative = 15000.0
    buffer_on_delta_k: NonNegative = 3.0
    buffer_off_delta_k: Positive = 10.0
    charge_temperature_k: Positive = 348.15
    maximum_buffer_temperature_k: Positive = 353.15
    minimum_run_s: NonNegative = 1200.0
    minimum_off_s: NonNegative = 600.0
    stage_on_hysteresis_w: NonNegative = 0.0

    @model_validator(mode="after")
    def buffer_limits(self):
        if self.low_load_threshold_w >= self.modulating_threshold_w:
            raise ValueError("Load mode thresholds must be ordered")
        if self.buffer_on_delta_k >= self.buffer_off_delta_k:
            raise ValueError("Buffer hysteresis thresholds must be ordered")
        if self.charge_temperature_k > self.maximum_temperature_k:
            raise ValueError("Buffer charge source exceeds boiler temperature")
        return self


class DemandParameters(Contract):
    heat_loss_w_per_k: Positive
    indoor_temperature_k: Positive
    heating_limit_k: Positive
    base_demand_w: NonNegative
    return_temperature_k: Positive
    design_outdoor_temperature_k: Positive
    design_supply_temperature_k: Positive
    minimum_supply_temperature_k: Positive

    @model_validator(mode="after")
    def temperatures(self) -> Self:
        if not (
            self.design_outdoor_temperature_k < self.heating_limit_k
            and self.return_temperature_k
            < self.minimum_supply_temperature_k
            <= self.design_supply_temperature_k
        ):
            raise ValueError("Invalid heating curve temperatures")
        return self


class SubstationParameters(DemandParameters):
    # Omit inactive policy fields to preserve archived C3 configuration hashes.
    flow_strategy: Literal["minimum_flow", "return_curve", "return_signal"] = (
        Field(
            default="minimum_flow",
            exclude_if=lambda value: value == "minimum_flow",
        )
    )
    outdoor_temperatures_k: list[Positive] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    return_temperatures_k: list[Positive] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def return_curve(self) -> Self:
        x, y = self.outdoor_temperatures_k, self.return_temperatures_k
        if self.flow_strategy == "return_curve":
            if (
                len(x) < 2
                or len(x) != len(y)
                or any(b <= a for a, b in zip(x, x[1:], strict=False))
            ):
                raise ValueError(
                    "Require matching strictly ordered curve points"
                )
        elif x or y:
            raise ValueError("Curve points require return_curve strategy")
        return self

    ua_w_per_k: Positive
    secondary_return_temperature_k: Positive
    secondary_capacity_rate_w_per_k: Positive


class LocalController(Contract):
    model: Literal["solar_proportional"]
    actuator: Identifier
    maximum_temperature_k: Positive
    proportional_band_k: Positive = 2.0


class BoilerSupplyController(Contract):
    model: Literal["boiler_supply"]
    actuator: Identifier
    maximum_temperature_k: Positive
    enabled: bool = True


class SolarPumpController(Contract):
    model: Literal["solar_pump_hysteresis"]
    actuator: Identifier
    sample_period_s: Positive
    on_power_kw: Positive
    off_power_kw: NonNegative
    on_temperature_difference_k: Positive = 5.0
    off_temperature_difference_k: NonNegative = 2.0

    @model_validator(mode="after")
    def thresholds(self) -> Self:
        if self.off_power_kw >= self.on_power_kw:
            raise ValueError("Pump off threshold must be below on threshold")
        if (
            self.off_temperature_difference_k
            >= self.on_temperature_difference_k
        ):
            raise ValueError(
                "Pump off temperature must be below on temperature"
            )
        return self


class HouseSupplyController(Contract):
    model: Literal["house_supply"]
    actuator: Identifier
    minimum_mass_flow_kg_per_s: NonNegative
    maximum_mass_flow_kg_per_s: Positive

    @model_validator(mode="after")
    def limits(self) -> Self:
        if self.minimum_mass_flow_kg_per_s > self.maximum_mass_flow_kg_per_s:
            raise ValueError("House minimum flow exceeds maximum")
        return self


class SolarFieldFlowControl(Contract):
    minimum_mass_flow_kg_per_s: Positive
    maximum_mass_flow_kg_per_s: Positive

    @model_validator(mode="after")
    def limits(self) -> Self:
        if self.minimum_mass_flow_kg_per_s > self.maximum_mass_flow_kg_per_s:
            raise ValueError("Solar minimum flow exceeds maximum")
        return self


class SolarRoutingControl(Contract):
    """Ideal valve assembly assumptions; absolute limits use SI kelvin."""

    direct_margin_k: NonNegative = 2.0
    charge_difference_k: Positive = 5.0
    discharge_margin_k: NonNegative = 2.0
    maximum_temperature_k: Positive = 363.15
    startup_difference_k: NonNegative = 2.0
    charge_target_limit_temperature_k: Positive | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    maximum_charge_temperature_k: Positive | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    maximum_storage_temperature_k: Positive | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    field_flows: dict[Literal["existing", "new"], SolarFieldFlowControl] = (
        Field(default_factory=dict)
    )

    def charge_target(self, top: float, running: bool) -> float:
        """Minimum inlet temperature with capped startup lift."""
        target = top + self.charge_difference_k
        if not running:
            target += self.startup_difference_k
        if self.charge_target_limit_temperature_k is not None:
            target = min(target, self.charge_target_limit_temperature_k)
        return target


class Controls(VersionedContract):
    routing: SolarRoutingControl | None = None
    controllers: dict[
        Identifier,
        Annotated[
            LocalController
            | BoilerSupplyController
            | PelletCascadeController
            | BufferedCascadeController
            | SolarPumpController
            | HouseSupplyController,
            Field(discriminator="model"),
        ],
    ] = Field(min_length=1)

    def validate_for(self, plant) -> None:
        if plant.solar_routing:
            from enersyslab.solar_routing import validate_routing

            validate_routing(plant, self)
            return
        if any(
            c.model == "pellet_boiler_dynamic"
            for c in plant.components.values()
        ):
            raise ValueError(
                "Dynamic pellet boilers require direct_buffer_ptes routing"
            )
        if self.routing is not None:
            raise ValueError("Routing controls require a routing plant")
        owners = set()
        for control in self.controllers.values():
            if control.actuator in owners:
                raise ValueError("Multiple controllers own one actuator")
            owners.add(control.actuator)
            component = plant.components.get(control.actuator)
            expected = {
                "solar_proportional": "simple_collector",
                "boiler_supply": "biomass_boiler_simple",
                "solar_pump_hysteresis": "prescribed_mass_flow",
                "house_supply": "prescribed_mass_flow",
            }[control.model]
            if component is None or (
                component.model != expected
                and not (
                    expected == "simple_collector"
                    and component.model == "quadratic_collector"
                )
            ):
                raise ValueError("Controller actuator/model mismatch")
        required = {
            name
            for name, component in plant.components.items()
            if component.model
            in (
                "simple_collector",
                "quadratic_collector",
                "biomass_boiler_simple",
            )
        }
        pump_owners = {
            c.actuator
            for c in self.controllers.values()
            if c.model == "solar_pump_hysteresis"
        }
        if pump_owners:
            from enersyslab.thermal import circuit_paths

            _, paths, _ = circuit_paths(plant)
            drivers = {
                name
                for name in paths[0]
                if plant.components[name].model == "prescribed_mass_flow"
            }
            if pump_owners != drivers or len(drivers) != 1:
                raise ValueError(
                    "Solar pump controller must own the sole charge driver"
                )
        house = [
            c for c in self.controllers.values() if c.model == "house_supply"
        ]
        if house:
            from enersyslab.thermal import circuit_paths

            _, paths, _ = circuit_paths(plant)
            if (
                len(house) != 1
                or [
                    "synthetic_heating_demand"
                    if plant.components[n].model == "aggregate_heat_substation"
                    else plant.components[n].model
                    for n in paths[1]
                ]
                != [
                    "prescribed_mass_flow",
                    "biomass_boiler_simple",
                    "synthetic_heating_demand",
                ]
                or house[0].actuator != paths[1][0]
            ):
                raise ValueError(
                    "House supply requires pump, boiler, load in order"
                )
            if not plant.components[house[0].actuator].parameters[
                "mixing_bypass"
            ]:
                raise ValueError(
                    "House supply requires a physical mixing/bypass assembly"
                )
            nominal = plant.components[house[0].actuator].parameters[
                "mass_flow_kg_per_s"
            ]
            if house[0].maximum_mass_flow_kg_per_s > nominal:
                raise ValueError(
                    "House maximum flow exceeds pump nominal flow"
                )
        if owners - pump_owners - {c.actuator for c in house} != required:
            raise ValueError(
                "Every solar/boiler actuator needs one controller"
            )


class WeatherBinding(Contract):
    weather_csv: str
    solar_csv: str


class TankState(Contract):
    temperature_k: Positive


class StratifiedState(Contract):
    temperatures_k: list[Positive] = Field(min_length=2)
    ground_temperature_k: Positive | None = None
    ground_temperatures_k: list[list[Positive]] | None = None


class RestartState(VersionedContract):
    """Saved physical temperatures, without clocks or solver state."""

    initial_state: dict[str, dict] = Field(min_length=1)


class TankInputs(Contract):
    ambient_temperature_k: Positive


class StratifiedInputs(Contract):
    ambient_temperature_source: Literal["constant", "weather"] = "constant"
    ambient_temperature_k: Positive | None = None
    far_ground_temperature_k: Positive | None = None

    @model_validator(mode="after")
    def ambient_binding(self) -> Self:
        if self.ambient_temperature_source == "constant":
            if self.ambient_temperature_k is None:
                raise ValueError("Constant ambient requires a temperature")
        elif self.ambient_temperature_k is not None:
            raise ValueError(
                "Weather ambient cannot specify a fixed temperature"
            )
        return self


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
    Bidirectional ports describe physical connections whose sign is owned by
    a supported assembly, independently of the unidirectional path contract.
    """

    kind: str
    parameters: type[Contract]
    paths: tuple[tuple[str, str], ...]
    state: type[Contract] = Contract
    inputs: type[Contract] = Contract
    bidirectional_ports: tuple[str, ...] = ()

    @property
    def ports(self) -> dict[str, str]:
        return {
            **{
                port: direction
                for inlet, outlet in self.paths
                for port, direction in ((inlet, "inlet"), (outlet, "outlet"))
            },
            **dict.fromkeys(self.bidirectional_ports, "bidirectional"),
        }


MODEL_REGISTRY: dict[str, ModelDefinition] = {}


def register_model(name: str, definition: ModelDefinition) -> None:
    if name in MODEL_REGISTRY:
        raise ValueError(f"Model {name!r} is already registered")
    ports = [port for pair in definition.paths for port in pair]
    ports.extend(definition.bidirectional_ports)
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
    "stratified_water_1d",
    ModelDefinition(
        "thermal_storage",
        StratifiedParameters,
        (("charge_in", "charge_out"), ("discharge_in", "discharge_out")),
        StratifiedState,
        StratifiedInputs,
    ),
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


for model, kind, parameters in (
    ("stationary_thermal_pipe", "thermal_pipe", PipeParameters),
    ("simple_collector", "solar_thermal", SolarParameters),
    ("quadratic_collector", "solar_thermal", QuadraticSolarParameters),
    ("biomass_boiler_simple", "heat_generator", BoilerParameters),
    ("pellet_boiler_dynamic", "heat_generator", DynamicBoilerParameters),
    ("synthetic_heating_demand", "thermal_load", DemandParameters),
    ("aggregate_heat_substation", "thermal_load", SubstationParameters),
):
    register_model(
        model,
        ModelDefinition(kind, parameters, (("inlet", "outlet"),)),
    )


class TwoPortTESParameters(Contract):
    """Audited constant-property, lossless top/bottom point-port subset."""

    volume_m3: Positive
    height_m: Positive
    layers: Annotated[int, Field(ge=2)]
    solver: Literal["explicit", "implicit"]


class PhysicalTwoPortTESParameters(StratifiedParameters):
    """Existing stratified model restricted to coincident endpoint ports."""

    solver: Literal["explicit", "implicit"] = "explicit"

    @model_validator(mode="after")
    def endpoint_ports(self) -> Self:
        if (
            self.charge_in_height_m != self.height_m
            or self.discharge_out_height_m != self.height_m
            or self.charge_out_height_m != 0
            or self.discharge_in_height_m != 0
        ):
            raise ValueError("Two-port storage requires top/bottom endpoints")
        if self.loss_model == "transient_ground" and self.solver != "explicit":
            raise ValueError(
                "Transient ground requires explicit TES integration"
            )
        return self


register_model(
    "tes_1d_storage",
    ModelDefinition(
        "thermal_storage",
        PhysicalTwoPortTESParameters,
        (),
        bidirectional_ports=("upper", "lower"),
    ),
)


register_model(
    "tes_1d_two_port",
    ModelDefinition(
        "thermal_storage",
        TwoPortTESParameters,
        (),
        bidirectional_ports=("upper", "lower"),
    ),
)
register_model(
    "bounded_heat_demand",
    ModelDefinition("thermal_load", Contract, (("inlet", "outlet"),)),
)
register_model(
    "thermal_junction",
    ModelDefinition(
        "junction",
        Contract,
        (),
        bidirectional_ports=("solar", "load", "storage"),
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


class Plant(VersionedContract):
    solar_routing: Literal["direct_buffer_ptes"] | None = None
    media: dict[Identifier, Water] = Field(min_length=1)
    components: dict[Identifier, Component] = Field(min_length=1)
    connections: list[Connection]

    @model_validator(mode="after")
    def topology(self) -> Self:
        ports: dict[str, tuple[str, str]] = {}
        for name, component in self.components.items():
            if (
                component.parameters.get("minimum_mass_flow_kg_per_s")
                is not None
            ) and not (
                self.solar_routing == "direct_buffer_ptes"
                and name in ("load_pump", "network_supply_pump")
                and self.components.get("consumers") is not None
                and self.components["consumers"].model
                == "aggregate_heat_substation"
            ):
                raise ValueError(
                    "Pump operating limits require routed substation load_pump"
                )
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
    """PathSim LTE and independent external TES coupling tolerances."""

    initial_dt_s: Positive = 60.0
    max_dt_s: Positive = 600.0
    absolute_tolerance: Positive = 1e-8
    relative_tolerance: Positive = 1e-8
    coupling_temperature_tolerance_k: Positive = 1e-10
    coupling_enthalpy_tolerance_w: Positive | None = None


class Scenario(VersionedContract):
    result_export: ResultExport = Field(
        default_factory=ResultExport,
        exclude_if=lambda value: value == ResultExport(),
    )
    result_plots: PlotRequest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    _source_files: list[Path] = PrivateAttr(default_factory=list)

    plant: str = Field(min_length=1)
    duration_s: Positive
    controls: str | None = None
    weather: WeatherBinding | None = None
    demand_csv: str | None = None
    solver: SolverOptions = Field(default_factory=SolverOptions)
    initial_state: dict[str, dict] = Field(default_factory=dict)
    inputs: dict[str, dict] = Field(default_factory=dict)

    def validate_for(self, plant: Plant) -> None:
        dynamic = any(
            c.model
            in (
                "simple_collector",
                "quadratic_collector",
                "biomass_boiler_simple",
                "pellet_boiler_dynamic",
                "synthetic_heating_demand",
                "aggregate_heat_substation",
            )
            for c in plant.components.values()
        )
        if dynamic and not plant.solar_routing:
            from enersyslab.thermal import circuit_paths

            circuit_paths(plant)
        if self.demand_csv is not None and not dynamic:
            raise ValueError("Demand CSV requires weather-driven circuits")
        if dynamic and (self.controls is None or self.weather is None):
            raise ValueError(
                "Weather-driven models require controls and weather"
            )
        if self.controls is not None:
            Controls.model_validate(
                read_yaml(Path(self.controls))
            ).validate_for(plant)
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
                    component.model == "stratified_water_1d"
                    and section == "initial_state"
                    and len(validated.temperatures_k)
                    != component.parameters["layers"]
                ):
                    raise ValueError(
                        f"initial_state.{name}: water profile must match "
                        "layer count: got "
                        f"{len(validated.temperatures_k)} layers; expected "
                        f"{component.parameters['layers']}. "
                        + _temperature_profiles(validated)
                    )
                if component.model == "stratified_water_1d":
                    transient = (
                        component.parameters["loss_model"]
                        == "transient_ground"
                    )
                    if section == "initial_state":
                        supplied = sum(
                            value is not None
                            for value in (
                                validated.ground_temperature_k,
                                validated.ground_temperatures_k,
                            )
                        )
                        if supplied != int(transient):
                            raise ValueError(
                                "Exactly one ground initial temperature or "
                                "profile is required for transient_ground only"
                            )
                        if validated.ground_temperatures_k is not None:
                            profile = validated.ground_temperatures_k
                            if len(profile) != component.parameters[
                                "layers"
                            ] or (
                                any(
                                    len(row)
                                    != component.parameters["ground"]["layers"]
                                    for row in profile
                                )
                            ):
                                rows = component.parameters["layers"]
                                cells = component.parameters["ground"][
                                    "layers"
                                ]
                                raise ValueError(
                                    f"initial_state.{name}: Ground profile "
                                    f"shape mismatch: got {len(profile)} rows "
                                    f"with cell counts "
                                    f"{[len(row) for row in profile]}; "
                                    f"expected {rows} rows of {cells} cells. "
                                    + _temperature_profiles(validated)
                                )
                    else:
                        supplied = (
                            validated.far_ground_temperature_k is not None
                        )
                        if supplied != transient:
                            raise ValueError(
                                "Far ground temperature is required only "
                                "for transient_ground"
                            )
                        if (
                            validated.ambient_temperature_source == "weather"
                            and self.weather is None
                        ):
                            raise ValueError(
                                "Weather ambient requires weather"
                            )
                    if transient and section == "inputs":
                        ground = GroundParameters.model_validate(
                            component.parameters["ground"]
                        )
                        if self.solver.max_dt_s > ground.max_dt_s:
                            raise ValueError(
                                "max_dt_s exceeds the ground RC "
                                "stability limit"
                            )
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


def _temperature_profiles(state: StratifiedState) -> str:
    """Include reusable source values when a grid requires interpolation."""
    return yaml.safe_dump(
        {
            "temperatures_deg_c": [t - 273.15 for t in state.temperatures_k],
            "ground_temperatures_deg_c": (
                [
                    [t - 273.15 for t in row]
                    for row in state.ground_temperatures_k
                ]
                if state.ground_temperatures_k is not None
                else None
            ),
        },
        sort_keys=False,
    )


def load_configuration(
    scenario_path: Path, *, initial_state_from: Path | None = None
) -> tuple[Plant, Scenario]:
    """Resolve the plant relative to the scenario, independent of cwd."""
    scenario = Scenario.model_validate(read_yaml(scenario_path))
    plant_path = scenario_path.parent / scenario.plant
    plant = Plant.model_validate(read_yaml(plant_path))
    restart_path = None
    if initial_state_from is not None:
        restart_path = Path(initial_state_from)
        if restart_path.is_dir():
            restart_path /= "restart_state.yaml"
        saved = RestartState.model_validate(read_yaml(restart_path))
        for name in saved.initial_state:
            component = plant.components.get(name)
            if component is None or component.kind != "thermal_storage":
                raise ValueError(f"Restart state: unknown storage {name!r}")
            if component.model not in (
                "stratified_water_1d",
                "mixed_water_tank",
            ):
                raise ValueError(
                    "Restart state: unsupported storage model "
                    f"{component.model}"
                )
        # Replace each complete component state: a ground profile must not
        # coexist with the scenario's uniform ground initialization.
        scenario.initial_state.update(saved.initial_state)
    if scenario.controls is not None:
        scenario.controls = str(
            (scenario_path.parent / scenario.controls).resolve()
        )
    if scenario.weather is not None:
        for key in ("weather_csv", "solar_csv"):
            value = getattr(scenario.weather, key)
            setattr(
                scenario.weather,
                key,
                str((scenario_path.parent / value).resolve()),
            )
    if scenario.demand_csv is not None:
        scenario.demand_csv = str(
            (scenario_path.parent / scenario.demand_csv).resolve()
        )
    scenario._source_files = [scenario_path.resolve(), plant_path.resolve()]
    if restart_path is not None:
        scenario._source_files.append(restart_path.resolve())
    scenario.validate_for(plant)
    if scenario.weather is not None:
        from enersyslab.solar import load_solar
        from enersyslab.weather import WeatherProvider

        weather = WeatherProvider.from_csv(scenario.weather.weather_csv)
        load_solar(
            Path(scenario.weather.solar_csv),
            weather,
            Path(scenario.weather.weather_csv),
        )
        if scenario.demand_csv is not None:
            from enersyslab.demand import load_demand

            load_demand(scenario.demand_csv, len(weather.hours))
        if scenario.duration_s > weather.duration_s:
            raise ValueError("Scenario exceeds weather coverage")
    return plant, scenario
