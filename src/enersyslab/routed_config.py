"""Validation of the demonstrated independent-store routing assembly."""

from enersyslab.config import GroundParameters, TankState
from enersyslab.modular_config import (
    InitialState,
    RoutedForcing,
    SupplyInitial,
    layout_members,
)
from enersyslab.routing_supervisor import RoutingComponents, RoutingSupervisor


def routing_components(config, name):
    p = config.plant
    a = p.assemblies[name]
    c = p.components
    return RoutingComponents(
        **{
            role: c[getattr(a, role)]
            for role in (
                "solar_collector",
                "solar_pump",
                "supply_pipe",
                "return_pipe",
                "buffer_charge_pump",
                "buffer_discharge_pump",
            )
        },
        network_pump=c[a.network_pump],
        station=c[a.load],
        boilers=tuple(c[n] for n in a.boilers),
        specific_heat_j_per_kg_k=p.media[
            c[a.load].medium
        ].specific_heat_j_per_kg_k,
    )


def cascade_control(config, name):
    return next(
        c
        for c in config.controls.assemblies[name].controllers.values()
        if c.model in ("pellet_cascade", "buffer_cascade")
    )


def validate_routed(config, name):
    p, s = config.plant, config.scenario
    a = p.assemblies[name]
    members = set(layout_members(a))
    control = config.controls.assemblies[name]
    if len(layout_members(a)) != len(members):
        raise ValueError("Routing roles must have distinct owners")
    if len({p.components[n].medium for n in members}) != 1:
        raise ValueError("Routed components require one common medium")
    if control.routing is None or len(control.controllers) != 2:
        raise ValueError("Routing and exactly solar/cascade controls required")
    cascade = [
        c
        for c in control.controllers.values()
        if c.model in ("pellet_cascade", "buffer_cascade")
    ]
    solar = [
        c
        for c in control.controllers.values()
        if c.model == "solar_proportional"
    ]
    if (
        len(cascade) != 1
        or len(solar) != 1
        or cascade[0].actuator != a.boilers[0]
        or cascade[0].follower != a.boilers[1]
        or solar[0].actuator != a.solar_collector
        or solar[0].maximum_temperature_k
        != control.routing.maximum_temperature_k
    ):
        raise ValueError(
            "Routed controller ownership or temperature cap differs"
        )
    if (a.buffer_charge_source == "pellet") != (
        cascade[0].model == "buffer_cascade"
    ):
        raise ValueError(
            "Pellet-buffer topology and buffered cascade "
            "must be selected together"
        )
    if cascade[0].model == "buffer_cascade" and (
        p.components[a.buffer].model != "mixed_water_tank"
        or next(
            g for g in p.execution_groups if a.buffer in g.members
        ).strategy
        != "explicit"
    ):
        raise ValueError(
            "Buffered cascade requires explicit mixed-buffer routing"
        )
    if cascade[0].model == "buffer_cascade":
        if s.max_dt_s > min(
            p.components[n].parameters["start_duration_s"] for n in a.boilers
        ):
            raise ValueError(
                "Buffered cascade step must not exceed startup duration"
            )
        if (
            s.initial_state[a.buffer].temperature_k
            > cascade[0].maximum_buffer_temperature_k
        ):
            raise ValueError(
                "Initial pellet buffer exceeds maximum temperature"
            )
    storage_limit = control.routing.maximum_storage_temperature_k
    initial_temperatures = s.initial_state[a.storage].temperatures_k
    if (
        storage_limit is not None
        and initial_temperatures is not None
        and max(initial_temperatures) > storage_limit
    ):
        raise ValueError("Initial storage exceeds maximum temperature")
    RoutingSupervisor(
        routing_components(config, name), control.routing, cascade[0]
    )
    # These are explicit ideal exchanger circuits, including bypass paths
    # inside this bounded assembly. Each store's coincident physical ports
    # reduce to one external upper/lower net boundary at runtime.
    links = [
        (f"{a.storage}.charge_out", f"{a.solar_pump}.inlet"),
        (f"{a.solar_pump}.outlet", f"{a.return_pipe}.inlet"),
        (f"{a.return_pipe}.outlet", f"{a.solar_collector}.inlet"),
        (f"{a.solar_collector}.outlet", f"{a.supply_pipe}.inlet"),
        (f"{a.supply_pipe}.outlet", f"{a.storage}.charge_in"),
        (f"{a.buffer}.charge_out", f"{a.buffer_charge_pump}.inlet"),
        (f"{a.buffer_charge_pump}.outlet", f"{a.buffer}.charge_in"),
        (f"{a.storage}.discharge_out", f"{a.network_pump}.inlet"),
        (f"{a.network_pump}.outlet", f"{a.boilers[0]}.inlet"),
        (f"{a.boilers[0]}.outlet", f"{a.boilers[1]}.inlet"),
        (f"{a.boilers[1]}.outlet", f"{a.load}.inlet"),
        (f"{a.load}.outlet", f"{a.storage}.discharge_in"),
        (f"{a.buffer}.discharge_out", f"{a.buffer_discharge_pump}.inlet"),
        (f"{a.buffer_discharge_pump}.outlet", f"{a.buffer}.discharge_in"),
    ]
    actual = [
        (link.source, link.target)
        for link in p.connections
        if link.source.split(".")[0] in members
    ]
    if len(actual) != len(links) or set(actual) != set(links):
        raise ValueError("Incomplete routed charge/discharge/return topology")
    groups = [g for g in p.execution_groups if set(g.members) <= members]
    interval = [g for g in groups if g.kind == "interval"]
    algebraic = [g for g in groups if g.kind == "algebraic"]
    if (
        len(groups) != 2
        or len(interval) != 1
        or len(algebraic) != 1
        or interval[0].members != a.stores
        or interval[0].strategy not in ("iterative", "explicit")
        or algebraic[0].strategy != "root"
        or set(algebraic[0].members) != members - set(a.stores)
    ):
        raise ValueError(
            "Routing requires joint iterative stores and root circuit"
        )
    if interval[0].strategy == "explicit" and (
        interval[0].nonlinear_solver != "production"
        or p.components[a.buffer].model != "mixed_water_tank"
    ):
        raise ValueError(
            "Explicit routing requires production solver and mixed buffer"
        )
    if not set(a.stores) <= s.storage_inputs.keys():
        raise ValueError(
            "Every routed store requires an environmental boundary"
        )
    for boiler in a.boilers:
        initial = s.initial_state[boiler]
        duration = p.components[boiler].parameters["start_duration_s"]
        if not isinstance(initial, SupplyInitial) or (
            (
                initial.mode == 1
                and not 0 < initial.start_remaining_s <= duration
            )
            or (initial.mode != 1 and initial.start_remaining_s != 0)
        ):
            raise ValueError(
                "Startup time must match boiler mode and duration"
            )
    for store in a.stores:
        component = p.components[store]
        if store == a.buffer and component.model == "mixed_water_tank":
            boundary = s.storage_inputs[store]
            if not isinstance(s.initial_state[store], TankState) or (
                boundary.ambient_temperature_source != "constant"
                or boundary.far_ground_temperature_k is not None
            ):
                raise ValueError(
                    "Mixed buffer requires scalar state and constant air"
                )
            continue
        if component.model != "stratified_water_1d":
            raise ValueError("Routed stores require stratified endpoint ports")
        params, state = component.parameters, s.initial_state[store]
        if not isinstance(state, InitialState):
            raise ValueError("Storage requires an initial water profile")
        if any(
            params[key] != value
            for key, value in (
                ("charge_in_height_m", params["height_m"]),
                ("charge_out_height_m", 0),
                ("discharge_in_height_m", 0),
                ("discharge_out_height_m", params["height_m"]),
            )
        ):
            raise ValueError(
                "Routed storage requires coincident endpoint ports"
            )
        if len(state.temperatures_k) != params["layers"]:
            raise ValueError("Storage initial profile must match layer count")
        transient = params["loss_model"] == "transient_ground"
        supplied = sum(
            v is not None
            for v in (state.ground_temperature_k, state.ground_temperatures_k)
        )
        if supplied != int(transient):
            raise ValueError("Ground initial state must match loss model")
        if state.ground_temperatures_k is not None and (
            len(state.ground_temperatures_k) != params["layers"]
            or any(
                len(row) != params["ground"]["layers"]
                for row in state.ground_temperatures_k
            )
        ):
            raise ValueError("Ground profile dimensions differ")
        boundary = s.storage_inputs[store]
        if (boundary.far_ground_temperature_k is not None) != transient:
            raise ValueError(
                "Separate far ground required only with transient soil"
            )
        if (
            boundary.ambient_temperature_source == "weather"
            and name not in s.sources
        ):
            raise ValueError(
                "Weather storage boundary requires prepared sources"
            )
        if transient and (
            params.get("solver", "explicit") != "explicit"
            or s.max_dt_s
            > GroundParameters.model_validate(params["ground"]).max_dt_s
        ):
            raise ValueError(
                "Transient ground requires stable explicit TES steps"
            )
    forcing = s.inputs[name]
    if not forcing or not all(isinstance(f, RoutedForcing) for f in forcing):
        raise ValueError("Routed forcing required")
    epochs = [f.time_s for f in forcing]
    if (
        epochs[0] != 0
        or epochs[-1] >= s.duration_s
        or any(y <= x for x, y in zip(epochs, epochs[1:], strict=False))
    ):
        raise ValueError("Forcing epochs must increase from zero before end")
    if name in s.sources:
        from enersyslab.routed_assembly import load_sources

        load_sources(s.sources[name], s.duration_s)

    return config
