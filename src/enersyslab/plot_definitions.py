"""Component-owned plot semantics and source-independent diagram selection.

Providers yield one native SI Trace at a time; only prepared display curves are
retained across components. Calendar reports must be computed before reduction.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Protocol

import numpy as np

from enersyslab.results import channel_metadata, signal_metadata
from enersyslab.thermal_plots import GROUPS

PROFILES = ("overview", "detailed", "debug")
OVERVIEW = {
    "energy_balance",
    "storage_energy",
    "storage_temperatures",
    "solar",
    "heat_supply",
    "losses",
}


class ResultSource(Protocol):
    """Native SI provider; no CSV or complete archive requirement.

    Iteration may release each component after preparation. Reduced providers
    must supply native-interval calendar accounting and extrema separately;
    reduced endpoint powers are never a substitute for integrated exchanges.
    """

    manifest: dict
    balances: dict

    def iter_traces(self) -> Iterable: ...


@dataclass
class TraceSource:
    """Adapt simulation arrays, selective results or saved runs."""

    manifest: dict
    balances: dict
    traces: Iterable

    def iter_traces(self):
        return iter(self.traces)


@dataclass(frozen=True)
class SignalDefinition:
    group: str
    profile: str = "detailed"
    role: str | None = None
    temporal: str | None = None
    alias_of: str | None = None
    related_group: str | None = None
    priority: int = 50
    preserve_events: bool | None = None


@dataclass
class ComponentPlots:
    """Own kind/model overrides independently of plant selection."""

    signals: dict = field(default_factory=dict)
    aliases: dict = field(default_factory=dict)


COMPONENT_PLOTS = {
    kind: ComponentPlots()
    for kind in (
        "thermal_storage",
        "solar_thermal",
        "thermal_load",
        "heat_generator",
        "pipe",
        "thermal_pipe",
        "pump",
        "solver_diagnostics",
    )
}
# Routed outlet is after the supply pipe. The collector outlet is upstream;
# diagnostic outlets mask idle samples and therefore are NOT aliases.
for model in ("quadratic_collector", "dynamic_quadratic_collector"):
    COMPONENT_PLOTS[model] = ComponentPlots(
        aliases={
            "charge_actual_temperature_k": "outlet_temperature_k",
            "direct_outlet_temperature_k": "outlet_temperature_k",
            "charge_outlet_temperature_k": "outlet_temperature_k",
        }
    )

COMPONENT_PLOTS["mixed_water_tank"] = ComponentPlots(
    aliases={
        "temperature_k": "mean_temperature_k",
        "top_temperature_k": "mean_temperature_k",
        "bottom_temperature_k": "mean_temperature_k",
        "layer_0_temperature_k": "mean_temperature_k",
    }
)

# Shared channel names acquire their meaning from their component owner.
COMPONENT_PLOTS["thermal_storage"].signals.update(
    {
        name: SignalDefinition("storage_temperatures", "overview")
        for name in (
            "mean_temperature_k",
            "temperature_k",
            "top_temperature_k",
            "bottom_temperature_k",
        )
    }
)
for kind in (
    "thermal_storage",
    "heat_generator",
    "thermal_load",
    "solar_thermal",
    "thermal_pipe",
):
    owner = COMPONENT_PLOTS[kind]
    owner.signals.update(
        {
            name: SignalDefinition(
                "storage_exchanges", "detailed", temporal="continuous_state"
            )
            for name in (
                "stored_energy_j",
                "ground_stored_energy_j",
                "solar_inventory_energy_j",
                "pellet_inventory_energy_j",
                "unknown_inventory_energy_j",
            )
        }
    )
    owner.signals.update(
        {
            name: SignalDefinition("losses", "detailed")
            for name in (
                "air_loss_energy_j",
                "ground_transfer_energy_j",
                "ground_far_energy_j",
                "start_loss_energy_j",
                "combustion_loss_energy_j",
            )
        }
    )


def signal_definition(name, metadata, component):
    """Conservative conventions with explicit component/channel overrides."""
    unit = metadata.get("unit", channel_metadata(name)["unit"])
    kind = metadata.get("kind", channel_metadata(name)["kind"])
    temporal = (
        "discrete_event"
        if kind == "discrete"
        else "cumulative_energy"
        if kind == "cumulative" and unit in ("J", "J/m²")
        else "power"
        if unit in ("W", "W/m²")
        else "continuous_state"
    )
    role = "actual"
    if any(t in name for t in ("unbounded", "hypothetical", "potential")):
        role = "hypothetical"
    elif any(t in name for t in ("setpoint", "target", "command")):
        role = "setpoint"
    elif any(t in name for t in ("limit", "threshold")):
        role = "limit"
    group, profile = "component_signals", "detailed"
    if (
        component.get("model") == "solver_diagnostics"
        or name == "dt_s"
        or any(
            t in name
            for t in (
                "residual",
                "interface",
                "coupling",
                "solver",
                "balance_error",
            )
        )
    ):
        group, profile = "numerics", "debug"
    elif name.startswith("routing_"):
        group, profile = "control_diagnostics", "debug"
        if name in (
            "routing_solar_network_energy_j",
            "routing_pellet_network_energy_j",
            "routing_delivered_energy_j",
            "routing_unmet_energy_j",
        ):
            group, profile = "energy_balance", "overview"
    elif name == "solar_coverage_fraction":
        group, profile = "energy_balance", "overview"
    elif role == "hypothetical" or name.startswith(("port_", "dispatch_")):
        group, profile = "control_diagnostics", "debug"
    elif name.startswith("layer_") and name.endswith("temperature_k"):
        group, profile = "storage_temperatures", "overview"
    elif (
        "loss" in name
        or "ground_transfer" in name
        or "ground_far_energy" in name
    ):
        group, profile = "losses", "overview"
    elif name in GROUPS["storage_energy"][1]:
        group, profile = "storage_energy", "overview"
    elif name.startswith("threshold_"):
        group = "storage_thresholds"
    else:
        for family in (
            "storage_exergy",
            "storage_stratification",
            "solar_operation",
            "storage_exchanges",
        ):
            if name in GROUPS[family][1]:
                group = family
                break
        if group == "component_signals":
            if (
                component.get("kind") == "solar_thermal"
                or component.get("model")
                in ("quadratic_collector", "dynamic_quadratic_collector")
            ) and (
                name in GROUPS["collector_efficiency"][1]
                or name in GROUPS["solar_yield_temperature"][1]
            ):
                group, profile = "solar", "overview"
            elif any(
                t in name
                for t in ("supply_", "return_", "unmet", "demand", "delivered")
            ):
                group = "heat_supply"
                profile = (
                    "overview"
                    if component.get("kind") == "thermal_load"
                    else "detailed"
                )
            elif (
                unit == "J" and kind == "cumulative" or name == "heat_power_w"
            ):
                group, profile = "energy_balance", "overview"
    definition = SignalDefinition(
        group,
        profile,
        role,
        temporal,
        related_group=group,
        preserve_events=(
            kind == "discrete" or role == "limit" or name.endswith("starts")
        ),
        priority=10 if profile == "overview" else 50,
    )
    for key in (component.get("kind"), component.get("model")):
        owner = COMPONENT_PLOTS.get(key)
        if owner:
            if name in owner.signals:
                owned = owner.signals[name]
                definition = replace(
                    definition,
                    group=owned.group,
                    profile=owned.profile,
                    priority=owned.priority,
                    role=owned.role or definition.role,
                    temporal=owned.temporal or definition.temporal,
                    alias_of=owned.alias_of or definition.alias_of,
                    related_group=owned.related_group or owned.group,
                    preserve_events=(
                        definition.preserve_events
                        if owned.preserve_events is None
                        else owned.preserve_events
                    ),
                )
            if name in owner.aliases:
                definition = replace(definition, alias_of=owner.aliases[name])
    overrides = metadata.get("plot", {})
    return replace(definition, **overrides)


def semantic_panel(name, unit, definition):
    """Separate dimensionless quantities by physical meaning, not only unit."""
    if unit == "1":
        for token, label in (
            ("efficiency", "Efficiency"),
            ("soc", "SOC"),
            ("state", "Operating state"),
            ("mode", "Operating mode"),
        ):
            if token in name:
                return label
        return (
            "Switching signals"
            if definition.temporal == "discrete_event"
            else name
        )
    if unit == "K":
        return "Temperature differences"
    return unit


@dataclass
class Diagram:
    name: str
    curves: list = field(default_factory=list)
    signals: list = field(default_factory=list)
    semantic: bool = True


def hydraulic_aliases(manifest):
    """Collapse only known one-in/one-out components on unbranched ports.

    Port direction and a common medium are required. Storage, junction and pump
    boundaries terminate a strand; no inference from matching numeric values.
    """
    plant = manifest.get("plant", {})
    components = plant.get("components", {})
    edges = [
        {
            "source": e.get("source", e.get("from")),
            "target": e.get("target", e.get("to")),
        }
        for e in plant.get("connections", [])
        if isinstance(e.get("source", e.get("from")), str)
        and isinstance(e.get("target", e.get("to")), str)
    ]
    degree = {}
    for e in edges:
        for port in (e["source"], e["target"]):
            degree[port] = degree.get(port, 0) + 1
    parent = {}

    def root(x):
        while x in parent:
            x = parent[x]
        return x

    for e in edges:
        a, ap = e["source"].rsplit(".", 1)
        b, bp = e["target"].rsplit(".", 1)
        ca, cb = components.get(a, {}), components.get(b, {})
        safe = {
            "thermal_pipe",
            "stationary_thermal_pipe",
            "quadratic_collector",
        }
        if (
            ap != "outlet"
            or bp != "inlet"
            or ca.get("model") not in safe
            or cb.get("model") not in safe
            or not ca.get("medium")
            or ca.get("medium") != cb.get("medium")
            or degree[e["source"]] != 1
            or degree[e["target"]] != 1
        ):
            continue
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[rb] = ra
    return {name: root(name) for name in components if root(name) != name}


def plot_event_indices(trace, definitions, keys):
    """Preserve saved flags and crossings of existing same-unit references.

    This is display selection, not physical diagnostics: only channels already
    declared as limits/setpoints or event signals participate.
    """
    from enersyslab.plot_downsampling import gap_indices

    points = []
    specs = trace.metadata.get("channels", {})
    for key in keys:
        definition = definitions[key]
        values = trace.data[key]
        points.append(gap_indices(values))
        if definition.temporal == "discrete_event" or (
            definition.preserve_events and definition.role != "limit"
        ):
            same = (values[1:] == values[:-1]) | (
                np.isnan(values[1:]) & np.isnan(values[:-1])
            )
            changes = np.flatnonzero(~same)
            points.extend([changes, changes + 1])
        if definition.role not in ("limit", "setpoint"):
            continue
        unit = signal_metadata(key, specs.get(key))["unit"]
        if unit not in ("K", "W", "kg/s"):
            continue
        for actual in keys:
            if definitions[actual].role != "actual":
                continue
            if signal_metadata(actual, specs.get(actual))["unit"] != unit:
                continue
            delta = trace.data[actual] - values
            # Both directions and equality boundaries are significant.
            edges = np.flatnonzero(
                (np.diff(np.sign(delta)) != 0)
                & np.isfinite(delta[:-1])
                & np.isfinite(delta[1:])
            )
            points.extend([edges, edges + 1])
            # Keep each excursion's extrema, even several in one display bin.
            starts = np.r_[0, edges + 1]
            ends = np.r_[edges + 1, len(delta)]
            for left, right in zip(starts, ends, strict=True):
                segment = delta[left:right]
                finite = np.flatnonzero(np.isfinite(segment))
                if len(finite):
                    points.append(
                        left
                        + finite[
                            [
                                np.argmin(segment[finite]),
                                np.argmax(segment[finite]),
                            ]
                        ]
                    )
    return (
        np.unique(np.concatenate(points)).astype(int)
        if points
        else np.array([], dtype=int)
    )


def prepare_diagrams(
    source,
    *,
    profile="overview",
    components=None,
    groups=None,
    channels=None,
    raw_channels=False,
    reduction_log=None,
    **options,
):
    """Select native channels and retain only prepared display curves."""
    from enersyslab.plotting import Trace, prepare_curves

    if profile not in PROFILES:
        raise ValueError(f"Unknown plot profile: {profile}")
    diagrams = {}
    aliases = []
    strands = hydraulic_aliases(source.manifest)
    flow_seen = {}
    step_seen = {}
    for trace in source.iter_traces():
        trace = with_solar_coverage(trace, source.manifest)
        if components and trace.name not in components:
            continue
        component = (
            source.manifest.get("plant", {})
            .get("components", {})
            .get(trace.name, {"model": trace.metadata.get("model")})
        )
        supported = any(
            component.get(k) in COMPONENT_PLOTS for k in ("kind", "model")
        )
        grid = native_grid(trace)
        specs = trace.metadata.get("channels", {})
        definitions = {
            k: signal_definition(
                k, signal_metadata(k, specs.get(k)), component
            )
            for k in trace.data
            if k != "time_s"
        }
        keys = [
            k
            for k, d in definitions.items()
            if (
                raw_channels
                or bool(channels)
                or not supported
                or PROFILES.index(d.profile) <= PROFILES.index(profile)
            )
            and (not groups or d.group in groups)
            and (
                not channels
                or k in channels
                or f"{trace.name}.{k}" in channels
            )
        ]
        if not raw_channels and not channels:
            for k in keys.copy():
                target = definitions[k].alias_of
                # Explicit aliases must also have equal timing.
                if target in keys and specs.get(k, {}).get(
                    "timing"
                ) == specs.get(target, {}).get("timing"):
                    keys.remove(k)
                    aliases.append(
                        {
                            "component": trace.name,
                            "channel": k,
                            "alias_of": f"{trace.name}.{target}",
                        }
                    )
        data = {k: trace.data[k] for k in ("time_s", "dt_s", *keys)}
        curves = prepare_curves(
            Trace(trace.name, data, trace.metadata),
            **options,
            reduction_log=reduction_log,
            coordinated=True,
            event_indices=plot_event_indices(trace, definitions, keys),
        )
        extrema = {}
        for key in keys:
            spec = signal_metadata(key, specs.get(key))
            extrema[key] = native_extrema(trace.data[key], spec["unit"])
            if spec["kind"] == "cumulative" and spec["unit"] in ("J", "J/m²"):
                from enersyslab.plotting import interval_mean

                _, rates = interval_mean(trace.times, trace.data[key])
                extrema[key + ":interval_mean"] = native_extrema(
                    rates, "W" if spec["unit"] == "J" else "W/m²"
                )
        layers = {c.channel for c in curves if c.group == "layers"}
        for curve in curves:
            base = curve.channel.split(":")[0]
            if base not in keys or (
                supported
                and not raw_channels
                and base in layers
                and curve.group != "layers"
            ):
                continue
            if (
                not raw_channels
                and not channels
                and ":interval_mean" in curve.channel
            ):
                canonical = next(
                    (
                        name
                        for name in keys
                        if specs.get(name, {}).get("derived_from") == base
                        and specs.get(name, {}).get("derivation")
                        == "native_interval_rate"
                        and specs.get(name, {}).get("timing") == "interval_end"
                    ),
                    None,
                )
                if canonical:
                    aliases.append(
                        {
                            "component": trace.name,
                            "channel": curve.channel,
                            "alias_of": f"{trace.name}.{canonical}",
                            "reason": "native_interval_rate",
                        }
                    )
                    continue
            definition = definitions[base]
            if (
                not raw_channels
                and not channels
                and base == "mass_flow_kg_per_s"
            ):
                strand = strands.get(trace.name, trace.name)
                flow_key = (
                    strand,
                    grid,
                    specs.get(base, {}).get("timing"),
                    specs.get(base, {}).get("kind", "continuous"),
                )
                if flow_key in flow_seen:
                    aliases.append(
                        {
                            "component": trace.name,
                            "channel": base,
                            "alias_of": flow_seen[flow_key],
                        }
                    )
                    continue
                flow_seen[flow_key] = f"{trace.name}.{base}"
            if not raw_channels and not channels and base == "dt_s":
                fingerprint = grid
                if fingerprint in step_seen:
                    aliases.append(
                        {
                            "component": trace.name,
                            "channel": base,
                            "alias_of": step_seen[fingerprint],
                        }
                    )
                    continue
                step_seen[fingerprint] = f"{trace.name}.dt_s"
            name = (
                trace.name
                if raw_channels or not supported
                else f"{trace.name}_{definition.group}"
                if definition.group
                in ("component_signals", "control_diagnostics")
                else definition.group
            )
            diagram = diagrams.setdefault(
                name, Diagram(name, semantic=supported and not raw_channels)
            )
            panel = semantic_panel(base, curve.unit, definition)
            diagram.curves.append(
                replace(
                    curve,
                    group=curve.group
                    if raw_channels or not supported
                    else panel,
                    label=f"{trace.name}: {curve.label}",
                )
            )
            diagram.signals.append(
                {
                    "component": trace.name,
                    "channel": curve.channel,
                    **definition.__dict__,
                    **extrema[curve.channel],
                }
            )
    if not raw_channels and not channels:
        for diagram in calendar_diagrams(
            source.manifest, components, groups, options
        ):
            diagrams[diagram.name] = diagram
    return list(diagrams.values()), aliases


def calendar_diagrams(manifest, components, groups, options):
    """Use native-interval calendar reports, never reduced time series ratios.

    Partial periods retain their actual edges. Cropped time views omit
    crossing periods rather than presenting a full month as a window total.
    """
    from enersyslab.plotting import PreparedCurve

    calendar = manifest.get("thermal_metrics", {}).get("calendar", {})
    diagrams = {}
    for scope in ("months", "years"):
        periods = [
            p
            for p in calendar.get(scope, [])
            if p["start_s"] >= (options.get("start_s") or 0)
            and (
                options.get("end_s") is None or p["end_s"] <= options["end_s"]
            )
        ]
        if not periods:
            continue
        for identity in sorted(
            set().union(*(p.get("components", {}) for p in periods))
        ):
            if components and identity not in components:
                continue
            for key, group, unit in (
                ("collector_efficiency_fraction", "solar", "1"),
                ("collector_energy_j", "solar", "MWh"),
                ("useful_solar_energy_j", "solar", "MWh"),
                ("loss_energy_j", "losses", "MWh"),
                ("charge_energy_j", "energy_balance", "MWh"),
                ("discharge_energy_j", "energy_balance", "MWh"),
            ):
                if groups and group not in groups:
                    continue
                samples = []
                for period in periods:
                    report = period.get("components", {}).get(identity, {})
                    value = (
                        report.get(key)
                        if unit == "1"
                        else report.get("exchanges", {}).get(key)
                    )
                    if value is not None:
                        samples.append((period["end_s"], value))
                if not samples:
                    continue
                time, values = np.asarray(samples).T
                if unit == "MWh":
                    values = values / 3.6e9
                name = f"{scope}_{group}"
                diagram = diagrams.setdefault(name, Diagram(name))
                diagram.curves.append(
                    PreparedCurve(
                        key,
                        "Energy-weighted efficiency" if unit == "1" else unit,
                        time,
                        values,
                        unit,
                        f"{identity}: {key} ({scope})",
                        "calendar_summary",
                        "line",
                        time,
                    )
                )
                diagram.signals.append(
                    {
                        "component": identity,
                        "channel": key,
                        "temporal": "calendar_summary",
                        "scope": scope,
                        "periods": [
                            {"start_s": p["start_s"], "end_s": p["end_s"]}
                            for p in periods
                        ],
                    }
                )
    yield from diagrams.values()


def with_solar_coverage(trace, manifest):
    """Use accepted single-source assignment for coverage."""
    from enersyslab.heat_origin import assigned_network
    from enersyslab.plotting import Trace

    for layout in manifest.get("plant", {}).get("assemblies", {}).values():
        if layout.get("storage") != trace.name:
            continue
        source = layout.get("buffer_charge_source")
        keys = [
            "new_direct",
            "existing_direct",
            "ptes_discharge",
            "pellet_direct" if source == "pellet" else "pellet",
            "buffer_discharge",
            "delivered",
            "unmet",
        ]
        channels = [f"routing_{k}_energy_j" for k in keys]
        if not all(c in trace.data for c in channels):
            continue
        direct, existing, ptes, pellet, buffer, delivered, unmet = [
            trace.data[c] for c in channels
        ]
        assigned = assigned_network(
            direct + existing, ptes, pellet, buffer, source
        )
        if assigned is None:
            continue
        solar = assigned["solar_network"]
        solar = solar - solar[0]
        demand = delivered + unmet - delivered[0] - unmet[0]
        valid = np.isfinite(solar) & np.isfinite(demand) & (demand > 0)
        valid &= (solar >= 0) & (solar <= demand + 1e-3)
        coverage = np.full(len(demand), np.nan)
        np.divide(solar, demand, out=coverage, where=valid)
        return Trace(
            trace.name,
            {**trace.data, "solar_coverage_fraction": coverage},
            trace.metadata,
        )
    return trace


def native_grid(trace):
    """Fingerprint native grids without retaining full arrays per component."""
    return tuple(
        hashlib.sha256(
            np.ascontiguousarray(v, dtype=np.float64).data
        ).hexdigest()
        for v in (trace.times, trace.data["dt_s"])
    )


def native_extrema(values, unit):
    """Native full-coverage extrema, with explicit SI unit and null gaps."""
    finite = values[np.isfinite(values)]
    return {
        "native_unit": unit,
        "native_minimum_si": float(finite.min()) if finite.size else None,
        "native_maximum_si": float(finite.max()) if finite.size else None,
    }
