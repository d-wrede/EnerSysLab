"""Reusable Solar-70 coordination over the unchanged production routing laws.

Explicit roles contain validated canonical components, never installation IDs.
All temperatures are K, powers W, times s and heat capacities J/K. Results are
private immutable candidates; the caller owns acceptance with storage states.
"""

from collections.abc import Mapping
from dataclasses import dataclass, fields
from math import isfinite
from types import MappingProxyType, SimpleNamespace

from enersyslab.buffer_cascade import (
    BufferCascadeState,
    BufferObservation,
    buffer_cascade_interval,
)
from enersyslab.config import (
    Component,
    PelletCascadeController,
    SolarRoutingControl,
)
from enersyslab.heat_supply import (
    CascadeCandidate,
    NetworkObservation,
    cascade_interval,
)
from enersyslab.pellet import BoilerState
from enersyslab.solar_routing import route_heat, route_substation_network


@dataclass(frozen=True)
class RoutingComponents:
    """Explicit assembly roles, resolved by the caller from its own topology.

    Without buffer_collector, solar_collector is the common piped field.
    With buffer_collector, the existing independent two-field strategy applies;
    pipes on the solar field are then optional. Storage physics stays external.
    """

    solar_collector: Component
    solar_pump: Component
    buffer_charge_pump: Component
    buffer_discharge_pump: Component
    network_pump: Component
    station: Component
    boilers: tuple[Component, Component]
    specific_heat_j_per_kg_k: float
    supply_pipe: Component | None = None
    return_pipe: Component | None = None
    buffer_collector: Component | None = None

    def __post_init__(self):
        for component in (
            self.solar_pump,
            self.buffer_charge_pump,
            self.buffer_discharge_pump,
            self.network_pump,
        ):
            if component.model != "prescribed_mass_flow":
                raise ValueError("Routing pumps require prescribed mass flow")
        for component in (self.solar_collector, self.buffer_collector):
            if component is not None and component.model not in (
                "simple_collector",
                "quadratic_collector",
            ):
                raise ValueError("Unsupported stationary collector model")
        for component in (self.supply_pipe, self.return_pipe):
            if (
                component is not None
                and component.model != "stationary_thermal_pipe"
            ):
                raise ValueError("Routing requires stationary solar pipes")
        media = {
            c.medium
            for value in vars(self).values()
            for c in (value if isinstance(value, tuple) else (value,))
            if isinstance(c, Component)
        }
        if len(media) != 1:
            raise ValueError("Routing components require one common medium")
        if bool(self.supply_pipe) != bool(self.return_pipe):
            raise ValueError("Both common solar pipes must be supplied")
        if self.buffer_collector is None and self.supply_pipe is None:
            raise ValueError("The common solar field requires both pipes")
        if len(self.boilers) != 2 or any(
            c.model != "pellet_boiler_dynamic" for c in self.boilers
        ):
            raise ValueError("Exactly two dynamic pellet boilers are required")
        if self.station.model != "aggregate_heat_substation":
            raise ValueError("An aggregate heat substation is required")
        if not (
            isfinite(self.specific_heat_j_per_kg_k)
            and self.specific_heat_j_per_kg_k > 0
        ):
            raise ValueError("Specific heat must be finite and positive")

    def _production_view(self):
        # Private compatibility vocabulary for existing equations. These keys
        # are role labels, never lookups into the caller's installation IDs.
        components = dict(
            solar_pump=self.solar_pump,
            existing_pump=self.buffer_charge_pump,
            buffer_load_pump=self.buffer_discharge_pump,
            load_pump=self.network_pump,
            consumers=self.station,
            boiler=self.boilers[0],
        )
        if self.buffer_collector is None:
            components["collectors"] = self.solar_collector
        else:
            components["new_collectors"] = self.solar_collector
            components["existing_collectors"] = self.buffer_collector
        if self.supply_pipe is not None:
            components["solar_supply_pipe"] = self.supply_pipe
            components["solar_return_pipe"] = self.return_pipe
        return SimpleNamespace(
            components={
                k: v.model_copy(deep=True) for k, v in components.items()
            },
            media={
                "fluid": SimpleNamespace(
                    specific_heat_j_per_kg_k=self.specific_heat_j_per_kg_k
                )
            },
        )


@dataclass(frozen=True)
class RoutingObservations:
    """Caller chooses committed or interval-mean storage observations.

    Charge returns and discharge withdrawals must match the candidate physical
    interval. Admission observes the charge inlet layer separately. A mixed
    buffer supplies the same temperature for all three buffer observations.
    """

    ptes_charge_return_temperature_k: float
    ptes_discharge_temperature_k: float
    ptes_receiving_temperature_k: float
    buffer_discharge_temperature_k: float
    buffer_charge_return_temperature_k: float
    buffer_receiving_temperature_k: float
    ambient_temperature_k: float
    irradiance_w_per_m2: float

    def __post_init__(self):
        if not all(
            isfinite(v) and v > 0
            for v in (*self.temperatures, self.ambient_temperature_k)
        ):
            raise ValueError(
                "Observed temperatures must be finite and positive"
            )
        if not (
            isfinite(self.irradiance_w_per_m2)
            and self.irradiance_w_per_m2 >= 0
        ):
            raise ValueError("Irradiance must be finite and nonnegative")

    @property
    def temperatures(self):
        return (
            self.ptes_charge_return_temperature_k,
            self.ptes_discharge_temperature_k,
            self.ptes_receiving_temperature_k,
            self.buffer_discharge_temperature_k,
            self.buffer_charge_return_temperature_k,
            self.buffer_receiving_temperature_k,
        )


@dataclass(frozen=True)
class RoutingRequirements:
    heat_demand_w: float
    supply_temperature_k: float
    return_temperature_k: float

    def __post_init__(self):
        if not (isfinite(self.heat_demand_w) and self.heat_demand_w >= 0):
            raise ValueError("Heat demand must be finite and nonnegative")
        if not all(
            isfinite(v) and v > 0
            for v in (self.supply_temperature_k, self.return_temperature_k)
        ):
            raise ValueError(
                "Required temperatures must be finite and positive"
            )


@dataclass(frozen=True)
class RoutingLimits:
    """Physical interval inventory/flow permissions supplied by TES owners.

    buffer_capacity_per_second is C_buffer/dt (W/K), as in production. The
    network calculation additionally recomputes its return-dependent discharge
    cap. Power limits can further restrict those existing production bounds.
    """

    buffer_capacity_per_second: float
    buffer_charge_power_w: float = float("inf")
    buffer_discharge_power_w: float = float("inf")
    ptes_discharge_power_w: float = float("inf")
    ptes_charge_enabled: bool = True
    buffer_observation: BufferObservation | None = None

    def __post_init__(self):
        if not (
            isfinite(self.buffer_capacity_per_second)
            and self.buffer_capacity_per_second >= 0
        ):
            raise ValueError(
                "Buffer capacity rate must be finite and nonnegative"
            )
        for value in (
            self.buffer_charge_power_w,
            self.buffer_discharge_power_w,
            self.ptes_discharge_power_w,
        ):
            if value != value or value < 0:
                raise ValueError("Storage power limits must be nonnegative")

    def _options(self):
        return dict(
            buffer_charge_limit=self.buffer_charge_power_w,
            buffer_discharge_limit=self.buffer_discharge_power_w,
            ptes_discharge_limit=self.ptes_discharge_power_w,
            ptes_charge_enabled=self.ptes_charge_enabled,
        )


@dataclass(frozen=True)
class RoutingState:
    buffer_direct: bool = False
    buffer_charge: bool = False
    solar_direct: bool = False
    solar_charge: bool = False
    cascade_state: BufferCascadeState | None = None

    def _running(self):
        return dict(
            existing_direct=self.buffer_direct,
            existing_charge=self.buffer_charge,
            new_direct=self.solar_direct,
            new_charge=self.solar_charge,
        )


@dataclass(frozen=True)
class RoutingCandidate:
    """Receiver powers, PTES streams, and candidate control/boiler states.

    rates retains the production quantity vocabulary: existing_charge denotes
    buffer charging and new_charge PTES charging, also for the common field.
    network is present only for the closed finite-UA station calculation.
    """

    rates: Mapping[str, float]
    ptes_streams: tuple[tuple[float, float], tuple[float, float]]
    state: RoutingState
    remaining_power_w: float
    cascade: CascadeCandidate | None = None
    network: NetworkObservation | None = None


def _candidate(rates, streams, remaining, cascade=None):
    return RoutingCandidate(
        MappingProxyType(dict(rates)),
        tuple(tuple(stream) for stream in streams),
        RoutingState(
            *(
                bool(rates[key] > 0)
                for key in (
                    "existing_direct",
                    "existing_charge",
                    "new_direct",
                    "new_charge",
                )
            )
        ),
        remaining,
        cascade,
        NetworkObservation(
            **{
                f.name: rates[f"network_{f.name}"]
                for f in fields(NetworkObservation)
            }
        )
        if cascade is not None
        else None,
    )


class RoutingSupervisor:
    """Pure candidate evaluation; no clock, TES advancement or commit method.

    Snapshot validated design/control at construction. Public control actuator
    IDs are irrelevant here: ownership and topology validation belong to C3c.4.
    The private role view adapts the existing production function contract.
    """

    def __init__(
        self,
        components: RoutingComponents,
        routing: SolarRoutingControl,
        cascade: PelletCascadeController,
        numerics=None,
    ):
        from enersyslab.numerical_options import RoutedNumerics

        if components.supply_pipe is None and (
            routing.maximum_charge_temperature_k is not None
            or routing.maximum_storage_temperature_k is not None
        ):
            raise ValueError(
                "Separate solar thermal limits require the piped field"
            )
        self._plant = components._production_view()
        self._plant.numerics = (numerics or RoutedNumerics()).model_copy(
            deep=True
        )
        self.work = {}
        self._plant.numerical_work = self.work
        self._routing = routing.model_copy(deep=True)
        for name, pump in (
            ("new", components.solar_pump),
            ("existing", components.buffer_charge_pump),
        ):
            if name == "existing" and components.buffer_collector is None:
                continue
            limits = self._routing.field_flows.get(name)
            if (
                limits
                and limits.maximum_mass_flow_kg_per_s
                > pump.parameters["mass_flow_kg_per_s"]
            ):
                raise ValueError("Solar flow control exceeds design flow")
        self._cascade = cascade.model_copy(deep=True)
        self._plant.prefer_direct_solar = cascade.model == "buffer_cascade"
        self._parameters = tuple(
            dict(c.parameters) for c in components.boilers
        )
        owner = cascade.model_copy(update={"actuator": "boiler"}, deep=True)
        self._controls = SimpleNamespace(
            routing=self._routing, controllers={"cascade": owner}
        )

    def route(
        self,
        observations: RoutingObservations,
        requirements: RoutingRequirements,
        state: RoutingState,
        limits: RoutingLimits,
    ) -> RoutingCandidate:
        """Allocate solar and storage heat at a prescribed network return.

        Remaining duty is a request for downstream auxiliary heat, not actual
        delivery. Use network_interval for the coupled finite-UA station.
        """
        if (
            requirements.supply_temperature_k
            <= requirements.return_temperature_k
        ):
            raise ValueError(
                "Prescribed supply must exceed return temperature"
            )
        rates, streams, remaining = route_heat(
            self._plant,
            self._routing,
            observations.temperatures,
            observations.ambient_temperature_k,
            observations.irradiance_w_per_m2,
            requirements.heat_demand_w,
            requirements.supply_temperature_k,
            requirements.return_temperature_k,
            running=state._running(),
            **limits._options(),
        )
        return _candidate(rates, streams, remaining)

    def network_interval(
        self,
        observations: RoutingObservations,
        requirements: RoutingRequirements,
        state: RoutingState,
        limits: RoutingLimits,
        boiler_states: tuple[BoilerState, BoilerState],
        dt_s: float,
    ) -> RoutingCandidate:
        """Close actual station duty after preheat and a held cascade request.

        requirements.return_temperature_k supplies the optional return_signal
        policy; the station always determines actual return. dt_s is the
        attempted physical interval, including on rejected/retried evaluations.
        """
        cascade = None
        buffered = self._cascade.model == "buffer_cascade"
        dispatch = None

        def pellet_supply(request):
            nonlocal dispatch
            if buffered:
                # Setpoint subtraction can leave roundoff after complete
                # upstream coverage. Reuse the declared station tolerance;
                # every physically positive request above it still starts.
                if request <= self._plant.numerics.network_power_tolerance_w:
                    request = 0.0
                if (
                    limits.buffer_observation is None
                    or state.cascade_state is None
                ):
                    raise ValueError(
                        "Buffered cascade requires committed buffer "
                        "capabilities/state"
                    )
                dispatch = buffer_cascade_interval(
                    self._parameters,
                    boiler_states,
                    state.cascade_state,
                    request,
                    limits.buffer_observation,
                    (True, True),
                    self._cascade,
                    dt_s,
                )
                return (
                    dispatch.boiler_to_network_w + dispatch.buffer_to_network_w
                )

            nonlocal cascade
            cascade = cascade_interval(
                self._parameters, boiler_states, request, self._cascade, dt_s
            )
            return cascade.heat_power_w

        rates, streams = route_substation_network(
            self._plant,
            self._controls,
            observations.temperatures,
            observations.ambient_temperature_k,
            observations.irradiance_w_per_m2,
            requirements.heat_demand_w,
            requirements.supply_temperature_k,
            buffer_capacity_per_second=limits.buffer_capacity_per_second,
            pellet_supply=pellet_supply,
            return_reference_temperature_k=(
                requirements.return_temperature_k
                if self._plant.components["consumers"].parameters.get(
                    "flow_strategy"
                )
                == "return_signal"
                else None
            ),
            running=state._running(),
            **(
                dict(
                    limits._options(),
                    buffer_charge_limit=0.0,
                    buffer_discharge_limit=0.0,
                )
                if buffered
                else limits._options()
            ),
        )
        if buffered:
            from dataclasses import replace

            cascade = CascadeCandidate(
                dispatch.boiler_states,
                dispatch.commands_w,
                tuple(
                    (new.useful_energy_j - old.useful_energy_j) / dt_s
                    for old, new in zip(
                        boiler_states, dispatch.boiler_states, strict=True
                    )
                ),
            )
            rates.update(
                existing_charge=dispatch.boiler_to_buffer_w,
                existing_charge_outlet_temperature_k=self._cascade.charge_temperature_k,
                buffer_discharge=dispatch.buffer_to_network_w,
                pellet=dispatch.boiler_power_w,
                pellet_direct=dispatch.boiler_to_network_w,
                pellet_charge=dispatch.boiler_to_buffer_w,
                pellet_buffer_delivery=dispatch.buffer_to_network_w,
                network_boiler_heat_power_w=dispatch.boiler_to_network_w,
                boiler_dispatch=dict(
                    operating_mode=dispatch.state.operating_mode,
                    mode_reason=dispatch.mode_reason,
                    residual_w=dispatch.residual_w,
                    smoothed_residual_w=dispatch.state.smoothed_residual_w,
                    target_temperature_k=self._cascade.buffer_target_temperature_k,
                    temperature_error_k=dispatch.temperature_error_k,
                    correction_w=dispatch.correction_w,
                    requested_power_w=dispatch.requested_power_w,
                    actual_power_w=dispatch.boiler_power_w,
                    buffer_charge_limit_w=limits.buffer_observation.charge_limit_w,
                    buffer_discharge_limit_w=limits.buffer_observation.discharge_limit_w,
                    absorption_limited=bool(dispatch.safety_stopped),
                    boiler_reasons=dispatch.boiler_reasons,
                    usable_reserve_j=limits.buffer_observation.usable_reserve_j,
                ),
            )
            result = _candidate(rates, streams, rates["unmet"], cascade)
            return replace(
                result,
                state=replace(result.state, cascade_state=dispatch.state),
            )
        return _candidate(rates, streams, rates["unmet"], cascade)
