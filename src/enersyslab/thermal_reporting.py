"""Native interval accounting, component bindings and calendar diagnostics.

No model stepping, control decisions or presentation sampling occurs here.
"""

import calendar

import numpy as np

from enersyslab.results import channel_metadata
from enersyslab.thermal_metrics import weighted_efficiency

OPERATING_STATES = {
    0: "unavailable",
    1: "active_heat_supply",
    2: "insufficient_irradiance",
    3: "required_temperature_unreachable",
    4: "no_heat_sink",
    5: "storage_temperature_limit",
    6: "plant_temperature_or_power_limit",
    7: "other_control_interruption",
}


def bind_exchanges(traces, assemblies):
    """Use explicit assembly roles and shared accepted energy ledgers."""
    for layout in assemblies.values():
        if hasattr(layout, "model_dump"):
            layout = layout.model_dump()
        store = layout.get("storage")
        if store not in traces:
            continue
        time, dt, routing, _ = traces[store]
        for identity, charge, discharge in (
            (store, "new_charge", "ptes_discharge"),
            (layout.get("buffer"), "existing_charge", "buffer_discharge"),
        ):
            if identity not in traces:
                continue
            data = traces[identity][2]
            for target, source in [
                ("charge", charge),
                ("discharge", discharge),
            ]:
                key = f"routing_{source}_energy_j"
                if key in routing:
                    data[f"{target}_energy_j"] = routing[key].copy()
                    data[f"{target}_power_w"] = interval_rates(
                        time, routing[key]
                    )
                    traces[identity][3].add(f"{target}_power_w")
            if all(
                key in data
                for key in (
                    "charge_energy_j",
                    "discharge_energy_j",
                    "upper_port_power_w",
                    "lower_port_power_w",
                )
            ):
                claimed = np.diff(
                    data["charge_energy_j"] - data["discharge_energy_j"]
                )
                actual = (
                    data["upper_port_power_w"][1:]
                    + data["lower_port_power_w"][1:]
                ) * dt[1:]
                error = actual - claimed
                data["coupling_signed_error_energy_j"] = np.r_[
                    0, np.cumsum(error)
                ]
                data["coupling_absolute_error_energy_j"] = np.r_[
                    0, np.cumsum(np.abs(error))
                ]
        solar = layout.get("solar_collector")
        if solar in traces:
            data = traces[solar][2]
            keys = ["new_direct", "new_charge"]
            if all(f"routing_{k}_energy_j" in routing for k in keys):
                data["useful_solar_energy_j"] = sum(
                    routing[f"routing_{k}_energy_j"] for k in keys
                )
            pipe_losses = [
                f"routing_solar_{side}_pipe_loss_energy_j"
                for side in ("supply", "return")
            ]
            if all(k in routing for k in pipe_losses):
                data["solar_loop_loss_energy_j"] = sum(
                    routing[k] for k in pipe_losses
                )
            ret = layout.get("return_pipe")
            if ret in traces and "outlet_temperature_k" in traces[ret][2]:
                data["inlet_temperature_k"] = traces[ret][2][
                    "outlet_temperature_k"
                ].copy()
                traces[solar][3].add("inlet_temperature_k")


def interval_rates(times, cumulative):
    dt = np.diff(times)
    values = np.full(len(times), np.nan)
    np.divide(np.diff(cumulative), dt, out=values[1:], where=dt > 0)
    return values


def solar_states(data, dt, *, suspicion_irradiance_w_per_m2=200):
    """Exclusive state priority plus independent, possibly overlapping flags.

    Limit causes are used only when explicitly recorded. An unavailable flag is
    never replaced by a guessed physical cause. Stagnation remains a screen.
    """
    g = np.asarray(data["irradiance_w_per_m2"])
    power = np.asarray(data["heat_power_w"])
    running = np.asarray(data["mass_flow_kg_per_s"]) > 0
    valid = (np.asarray(dt) > 0) & np.isfinite(g) & np.isfinite(power)
    state = np.zeros(len(g), dtype=float)
    if "operating_mode" in data:
        state[valid] = 7
    flags = {}
    for source, target in (
        ("temperature_unreachable", "temperature_unreachable_active"),
        ("no_heat_sink", "no_heat_sink_active"),
        ("storage_temperature_limited", "storage_temperature_limit_active"),
        ("thermal_curtailment_active", "plant_limit_active"),
    ):
        raw = data.get(source)
        flags[target] = (
            np.where(valid, np.asarray(raw, float), np.nan)
            if raw is not None
            else np.full(len(g), np.nan)
        )
    sink_power = data.get("sink_curtailment_power_w")
    if sink_power is not None:
        partial = np.where(
            np.isfinite(sink_power), np.asarray(sink_power) > 1e-6, np.nan
        )
        no_sink = flags["no_heat_sink_active"]
        flags["heat_sink_curtailment_active"] = np.where(
            (partial > 0) | (no_sink > 0),
            1.0,
            np.where(np.isfinite(partial) & np.isfinite(no_sink), 0.0, np.nan),
        )
    else:
        flags["heat_sink_curtailment_active"] = flags[
            "no_heat_sink_active"
        ].copy()
    flow = data.get("mass_flow_limited")
    flags["flow_limit_active"] = (
        np.asarray(flow, float).copy()
        if flow is not None
        else np.full(len(g), np.nan)
    )
    for target, raw in flags.items():
        flags[target] = np.where(valid & (g <= 0) & np.isfinite(raw), 0.0, raw)
    for flag, code in [
        ("plant_limit_active", 6),
        ("temperature_unreachable_active", 3),
        ("no_heat_sink_active", 4),
        ("storage_temperature_limit_active", 5),
    ]:
        state[valid & (flags[flag] > 0)] = code
    state[valid & (g <= 0)] = 2
    state[valid & (power > 0)] = 1
    suspected = (
        valid
        & (g >= suspicion_irradiance_w_per_m2)
        & ~running
        & (
            (flags["no_heat_sink_active"] > 0)
            | (flags["storage_temperature_limit_active"] > 0)
        )
    )
    return dict(
        **flags,
        solar_operating_state=state,
        stagnation_suspected_active=np.where(
            valid
            & np.isfinite(data["mass_flow_kg_per_s"])
            & (
                (g < suspicion_irradiance_w_per_m2)
                | running
                | np.isfinite(flags["no_heat_sink_active"])
                | np.isfinite(flags["storage_temperature_limit_active"])
            ),
            suspected.astype(float),
            np.nan,
        ),
    )


def storage_efficiency(charge, discharge, inventory_change, loss):
    """Useful discharge / (charge - inventory change), without repairs."""
    denominator = charge - inventory_change
    if not all(
        np.isfinite(v) for v in (charge, discharge, inventory_change, loss)
    ):
        return None, "missing_exchanges"
    if discharge <= 0 or denominator <= 0:
        return None, "no_positive_discharge_or_adjusted_input"
    if loss < -1e-3 or denominator < discharge - max(1e-3, 1e-8 * discharge):
        return None, "environmental_gain_or_inconsistent_balance"
    return discharge / denominator, "defined"


def _sum_available(values):
    return sum(values) if all(v is not None for v in values) else None


def _finite(value):
    return float(value) if np.isfinite(value) else None


def _difference(time, values, start, end):
    pair = np.interp([start, end], time, values)
    return float(pair[1] - pair[0]) if np.all(np.isfinite(pair)) else None


def _days(time, dt, active, start, end, offset):
    days = set()
    selected = (active > 0) & (dt > 0) & (time > start) & (time - dt < end)
    for stop, step in zip(time[selected], dt[selected], strict=True):
        left = max(start, stop - step) + offset
        right = min(end, stop) + offset
        if right > left:
            days.update(
                range(
                    int(left // 86400),
                    int(np.nextafter(right, -np.inf) // 86400) + 1,
                )
            )
    return days


def component_period(trace, start, end, offset=0):
    """Cumulative differences and held/endpoint observations on native time."""
    time, dt, data, interval = trace
    overlap = np.maximum(
        0, np.minimum(time, end) - np.maximum(time - dt, start)
    )
    output = dict(
        start_s=float(start),
        end_s=float(end),
        covered_duration_s=float(overlap.sum()),
    )
    exchanges = {}
    endpoint = {}
    inventories = _inventory_channels(data)
    for key, values in data.items():
        if key.startswith("routing_") or (
            "diagnostic_stored_energy_j" in data
            and key
            in (
                "solar_energy_j",
                "boiler_energy_j",
                "delivered_energy_j",
                "demand_energy_j",
                "unmet_energy_j",
                "incident_energy_j_per_m2",
            )
        ):
            continue
        if key.startswith(("ground_layer_", "ground_near_wall_", "layer_")):
            continue
        if (
            key.endswith(("_energy_j", "_energy_j_per_m2"))
            and key not in inventories
        ) or key.endswith("_running_time_s"):
            exchanges[key] = _difference(time, values, start, end)
        elif "efficiency" in key:
            continue
        elif (
            key in inventories
            or key.endswith(
                (
                    "_temperature_k",
                    "_fraction",
                    "_volume_m3",
                    "_spread_k",
                    "_deviation_k",
                )
            )
            or key == "temperature_inversions"
        ):
            entry = dict(
                statistic_kind="state_summary",
                unit=channel_metadata(key)["unit"],
            )
            if key in interval:
                left = np.clip(
                    np.searchsorted(time, start, side="right"),
                    0,
                    len(time) - 1,
                )
                right = np.clip(
                    np.searchsorted(time, end, side="left"), 0, len(time) - 1
                )
                entry.update(
                    initial=_finite(values[left]), final=_finite(values[right])
                )
                finite = (overlap > 0) & np.isfinite(values)
                if finite.any():
                    entry.update(
                        minimum=float(np.min(values[finite])),
                        maximum=float(np.max(values[finite])),
                        time_mean=float(
                            np.average(values[finite], weights=overlap[finite])
                        ),
                    )
            else:
                grid = np.r_[start, time[(time > start) & (time < end)], end]
                discrete = key == "temperature_inversions"
                sampled = (
                    values[
                        np.clip(
                            np.searchsorted(time, grid, side="right") - 1,
                            0,
                            len(time) - 1,
                        )
                    ]
                    if discrete
                    else np.interp(grid, time, values)
                )
                entry.update(
                    initial=_finite(sampled[0]), final=_finite(sampled[-1])
                )
                finite = np.isfinite(sampled)
                if finite.any():
                    entry.update(
                        minimum=float(np.min(sampled[finite])),
                        maximum=float(np.max(sampled[finite])),
                    )
                entry["time_mean"] = (
                    (
                        float(
                            np.sum(sampled[:-1] * np.diff(grid))
                            / (end - start)
                        )
                        if discrete
                        else float(np.trapezoid(sampled, grid) / (end - start))
                    )
                    if np.all(finite)
                    else None
                )
            endpoint[key] = entry
    output.update(exchanges=exchanges, states=endpoint)
    if "collector_energy_j" in exchanges:
        output["collector_efficiency_fraction"] = _ratio(
            exchanges.get("collector_energy_j"),
            exchanges.get("irradiation_energy_j"),
        )
        output["system_utilization_fraction"] = _ratio(
            exchanges.get("useful_solar_energy_j"),
            exchanges.get("irradiation_energy_j"),
        )
        output["operating_hours_by_state"] = {
            name: float(
                overlap[data["solar_operating_state"] == code].sum() / 3600
            )
            for code, name in OPERATING_STATES.items()
        }
        output["flag_hours"] = {}
        for key in (
            "temperature_unreachable_active",
            "no_heat_sink_active",
            "heat_sink_curtailment_active",
            "flow_limit_active",
            "storage_temperature_limit_active",
            "plant_limit_active",
            "stagnation_suspected_active",
        ):
            raw = data.get(key)
            complete = raw is not None and np.all(
                np.isfinite(raw[overlap > 0])
            )
            output["flag_hours"][key] = (
                float(overlap[raw > 0].sum() / 3600) if complete else None
            )
        output["stagnation_suspected_days"] = (
            len(
                _days(
                    time,
                    dt,
                    data["stagnation_suspected_active"],
                    start,
                    end,
                    offset,
                )
            )
            if output["flag_hours"]["stagnation_suspected_active"] is not None
            else None
        )
    if "diagnostic_stored_energy_j" in data:
        change = _difference(
            time, data["diagnostic_stored_energy_j"], start, end
        )
        output["inventory_change_energy_j"] = change
        required = [
            exchanges.get(k)
            for k in ("charge_energy_j", "discharge_energy_j", "loss_energy_j")
        ]
        efficiency, reason = (
            storage_efficiency(*required[:2], change, required[2])
            if all(v is not None for v in [*required, change])
            else (None, "missing_exchanges")
        )
        output.update(
            storage_efficiency_fraction=efficiency,
            storage_efficiency_status=reason,
        )
        output["coupling_residual_energy_j"] = (
            required[0] - required[1] - required[2] - change
            if all(v is not None for v in [*required, change])
            else None
        )
    return output


def _ratio(a, b):
    return (
        weighted_efficiency(a, b) if a is not None and b is not None else None
    )


def _inventory_channels(data):
    return {
        k
        for k in data
        if k.endswith("_energy_j")
        and (
            k.startswith(
                (
                    "diagnostic_",
                    "direct_",
                    "exergy_",
                    "stratification_",
                    "remaining_",
                    "threshold_",
                )
            )
            or k in ("stored_energy_j", "ground_stored_energy_j")
            or k.endswith("_inventory_energy_j")
        )
    }


def calendar_metrics(traces, summaries, *, time_offset_s=0):
    """Component and combined periods; independent of export/downsampling."""
    selected = {
        k: v
        for k, v in traces.items()
        if k in summaries
        and (
            "diagnostic_stored_energy_j" in v[2]
            or "collector_energy_j" in v[2]
        )
    }
    if not selected:
        return {}
    end = max(t[0][-1] for t in selected.values())
    edges = np.cumsum(
        [0, *[calendar.monthrange(2001, m)[1] * 86400 for m in range(1, 13)]]
    )

    periods = {}

    def period(start, stop):
        if (start, stop) in periods:
            return periods[start, stop]
        components = {
            k: component_period(v, start, stop, time_offset_s)
            for k, v in selected.items()
            if start >= v[0][0] and stop <= v[0][-1]
        }
        aggregate = {}
        for kind, names in [
            (
                "solar",
                [
                    k
                    for k in components
                    if "collector_energy_j" in selected[k][2]
                ],
            ),
            (
                "storage",
                [
                    k
                    for k in components
                    if "diagnostic_stored_energy_j" in selected[k][2]
                ],
            ),
        ]:
            if not names:
                continue
            keys = set.intersection(
                *(set(components[k]["exchanges"]) for k in names)
            )
            exchanges = {
                key: sum(components[k]["exchanges"][key] for k in names)
                if all(
                    components[k]["exchanges"][key] is not None for k in names
                )
                else None
                for key in keys
            }
            exchanges.pop("specific_yield_energy_j_per_m2", None)
            group = dict(component_ids=names, exchanges=exchanges)
            if kind == "solar":
                area = sum(
                    summaries[k].get("reference_area_m2", 0) for k in names
                )
                group["reference_area_m2"] = area
                bases = {
                    summaries[k].get("area_basis", "unspecified")
                    for k in names
                }
                group["area_basis"] = (
                    next(iter(bases)) if len(bases) == 1 else "mixed"
                )
                group["specific_yield_energy_j_per_m2"] = (
                    exchanges.get("collector_energy_j") / area
                    if area > 0
                    and exchanges.get("collector_energy_j") is not None
                    and len(bases) == 1
                    else None
                )
                group["component_operating_hours_by_state"] = {
                    state: sum(
                        components[k]["operating_hours_by_state"][state]
                        for k in names
                    )
                    for state in OPERATING_STATES.values()
                }
                group["collector_efficiency_fraction"] = _ratio(
                    exchanges.get("collector_energy_j"),
                    exchanges.get("irradiation_energy_j"),
                )
                group["system_utilization_fraction"] = _ratio(
                    exchanges.get("useful_solar_energy_j"),
                    exchanges.get("irradiation_energy_j"),
                )
                days = set()
                for name in names:
                    time, dt, data, _ = selected[name]
                    days |= _days(
                        time,
                        dt,
                        data["stagnation_suspected_active"],
                        start,
                        stop,
                        time_offset_s,
                    )
                group["stagnation_suspected_days"] = (
                    len(days)
                    if all(
                        components[k]["stagnation_suspected_days"] is not None
                        for k in names
                    )
                    else None
                )
            else:
                group["inventory_change_energy_j"] = _sum_available(
                    [components[k]["inventory_change_energy_j"] for k in names]
                )
                group["final"] = {}
                reference_fields = {
                    "diagnostic_stored_energy_j": ("reference_temperature_k",),
                    "direct_energy_j": (
                        "supply_temperature_k",
                        "return_temperature_k",
                    ),
                    "exergy_energy_j": ("ambient_temperature_k",),
                    "stratification_exergy_energy_j": (
                        "ambient_temperature_k",
                    ),
                    "remaining_capacity_energy_j": ("maximum_temperature_k",),
                }
                group["reference_compatibility"] = {}
                for key, fields in reference_fields.items():
                    refs = [
                        tuple(
                            summaries[k].get("references", {}).get(f)
                            for f in fields
                        )
                        for k in names
                    ]
                    compatible = all(ref == refs[0] for ref in refs)
                    group["reference_compatibility"][key] = compatible
                    values = [
                        components[k]["states"][key]["final"] for k in names
                    ]
                    group["final"][key] = (
                        sum(values)
                        if compatible and all(v is not None for v in values)
                        else None
                    )
                total_volume = sum(
                    sum(summaries[k].get("layer_volumes_m3", []))
                    for k in names
                )
                threshold_sets = [
                    summaries[k].get("references", {}).get("thresholds_k", [])
                    for k in names
                ]
                if threshold_sets and all(
                    v == threshold_sets[0] for v in threshold_sets
                ):
                    for i in range(len(threshold_sets[0])):
                        for suffix in ("energy_j", "volume_m3"):
                            key = f"threshold_{i}_{suffix}"
                            group["final"][key] = _sum_available(
                                [
                                    components[k]["states"][key]["final"]
                                    for k in names
                                ]
                            )
                        group["final"][f"threshold_{i}_volume_fraction"] = (
                            group["final"][f"threshold_{i}_volume_m3"]
                            / total_volume
                            if total_volume > 0
                            and group["final"][f"threshold_{i}_volume_m3"]
                            is not None
                            else None
                        )
                masses = np.array(
                    [summaries[k].get("mass_kg", 0) for k in names]
                )
                means = [
                    components[k]["states"]["diagnostic_mean_temperature_k"][
                        "final"
                    ]
                    for k in names
                ]
                if masses.sum() > 0 and all(v is not None for v in means):
                    mean = float(np.average(means, weights=masses))
                    group["final"]["diagnostic_mean_temperature_k"] = mean
                    variances = np.array(
                        [
                            components[k]["states"][
                                "temperature_standard_deviation_k"
                            ]["final"]
                            ** 2
                            for k in names
                        ]
                    )
                    group["final"]["temperature_standard_deviation_k"] = float(
                        np.sqrt(
                            np.average(
                                variances + (np.array(means) - mean) ** 2,
                                weights=masses,
                            )
                        )
                    )
                    capacities = np.array(
                        [
                            summaries[k].get("capacity_j_per_k", 0)
                            for k in names
                        ]
                    )
                    minimum = np.array(
                        [
                            summaries[k]["references"]["minimum_temperature_k"]
                            for k in names
                        ]
                    )
                    maximum = np.array(
                        [
                            summaries[k]["references"]["maximum_temperature_k"]
                            for k in names
                        ]
                    )
                    denominator = np.sum(capacities * (maximum - minimum))
                    group["final"]["thermal_soc_fraction"] = (
                        float(
                            np.sum(capacities * (np.array(means) - minimum))
                            / denominator
                        )
                        if denominator > 0
                        else None
                    )
                required = [
                    exchanges.get(k)
                    for k in (
                        "charge_energy_j",
                        "discharge_energy_j",
                        "loss_energy_j",
                    )
                ]
                eta, reason = (
                    storage_efficiency(
                        required[0],
                        required[1],
                        group["inventory_change_energy_j"],
                        required[2],
                    )
                    if all(
                        v is not None
                        for v in [
                            *required,
                            group["inventory_change_energy_j"],
                        ]
                    )
                    else (None, "missing_exchanges")
                )
                group.update(
                    storage_efficiency_fraction=eta,
                    storage_efficiency_status=reason,
                )
            aggregate[kind] = group
        periods[start, stop] = dict(
            start_s=float(start),
            end_s=float(stop),
            components=components,
            aggregate=aggregate,
        )
        return periods[start, stop]

    months, years = [], []
    year_s = 365 * 86400
    first_year = int(time_offset_s // year_s)
    last_year = int(np.nextafter(end + time_offset_s, -np.inf) // year_s)
    for year in range(first_year, last_year + 1):
        year_start = year * year_s - time_offset_s
        a, b = max(0, year_start), min(end, year_start + year_s)
        if b > a:
            years.append(dict(year_index=year + 1, **period(a, b)))
        for i, (left, right) in enumerate(
            zip(edges[:-1], edges[1:], strict=True), 1
        ):
            start, stop = (
                max(0, year_start + left),
                min(end, year_start + right),
            )
            if stop > start:
                months.append(
                    dict(year_index=year + 1, month=i, **period(start, stop))
                )
    return dict(
        time_reference="non-leap calendar, fixed MEZ; native intervals",
        source_time_offset_s=time_offset_s,
        annual=period(0, end),
        annual_scope="full covered run; calendar years in years",
        years=years,
        months=months,
    )
