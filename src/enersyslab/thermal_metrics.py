"""Diagnostic reductions of native thermal observations in SI."""

import numpy as np


def storage_metrics(
    temperatures_k,
    volumes_m3,
    density_kg_per_m3=1000.0,
    specific_heat_j_per_kg_k=4180.0,
    *,
    reference_temperature_k=273.15,
    ambient_temperature_k=283.15,
    supply_temperature_k=333.15,
    return_temperature_k=318.15,
    minimum_temperature_k=283.15,
    maximum_temperature_k=363.15,
    thresholds_k=(283.15, 313.15, 333.15, 353.15),
):
    """Top-to-bottom profiles; direct heat assumes ideal hydraulic access.

    Supply/return may broadcast over the leading (time) dimension. SOC is not
    clipped, so excursions beyond the declared operating range stay visible.
    """
    t, v = np.asarray(temperatures_k, float), np.asarray(volumes_m3, float)
    if (
        t.shape[-1] != v.size
        or np.any(v <= 0)
        or not np.all(np.isfinite(v))
        or np.any(t <= 0)
        or np.any(np.isinf(t))
        or ambient_temperature_k <= 0
        or maximum_temperature_k <= minimum_temperature_k
    ):
        raise ValueError("Invalid storage diagnostic temperatures or volumes")
    c = v * density_kg_per_m3 * specific_heat_j_per_kg_k
    if np.any(c <= 0) or not np.all(np.isfinite(c)):
        raise ValueError("Storage heat capacities must be positive and finite")
    mean = np.sum(t * c, axis=-1) / c.sum()
    t0 = ambient_temperature_k
    exergy = np.sum(c * (t - t0 - t0 * np.log(t / t0)), axis=-1)
    supply, ret = np.broadcast_arrays(
        supply_temperature_k, return_temperature_k
    )
    if np.any(supply < ret):
        raise ValueError("Supply must be at least return temperature")
    result = dict(
        diagnostic_stored_energy_j=np.sum(
            c * (t - reference_temperature_k), axis=-1
        ),
        direct_energy_j=np.sum(
            c * np.where(t >= supply[..., None], t - ret[..., None], 0),
            axis=-1,
        ),
        exergy_energy_j=exergy,
        stratification_exergy_energy_j=exergy
        - c.sum() * (mean - t0 - t0 * np.log(mean / t0)),
        temperature_standard_deviation_k=np.sqrt(
            np.sum(c * (t - mean[..., None]) ** 2, axis=-1) / c.sum()
        ),
        temperature_spread_k=t[..., 0] - t[..., -1],
        temperature_inversions=np.sum(np.diff(t, axis=-1) > 0, axis=-1),
        diagnostic_mean_temperature_k=mean,
        thermal_soc_fraction=(mean - minimum_temperature_k)
        / (maximum_temperature_k - minimum_temperature_k),
        remaining_capacity_energy_j=np.sum(
            c * np.maximum(maximum_temperature_k - t, 0), axis=-1
        ),
    )
    valid_profile = np.all(np.isfinite(t), axis=-1)
    result["direct_energy_j"] = np.where(
        valid_profile & np.isfinite(supply) & np.isfinite(ret),
        result["direct_energy_j"],
        np.nan,
    )
    result["temperature_inversions"] = np.where(
        valid_profile, result["temperature_inversions"], np.nan
    )
    for i, threshold in enumerate(thresholds_k):
        result[f"threshold_{i}_energy_j"] = np.sum(
            c * np.maximum(t - threshold, 0), axis=-1
        )
        result[f"threshold_{i}_volume_m3"] = np.sum(
            v * (t >= threshold), axis=-1
        )
        result[f"threshold_{i}_volume_m3"] = np.where(
            valid_profile, result[f"threshold_{i}_volume_m3"], np.nan
        )
        result[f"threshold_{i}_volume_fraction"] = (
            result[f"threshold_{i}_volume_m3"] / v.sum()
        )
    return result


def solar_metrics(data, dt_s, area_m2):
    """Accepted interval means; zero irradiation has undefined efficiency."""
    dt = np.asarray(dt_s)
    g = np.asarray(data["irradiance_w_per_m2"])
    power = np.asarray(data["heat_power_w"])
    if not np.isfinite(area_m2) or area_m2 <= 0:
        raise ValueError(
            "Collector reference area must be positive and finite"
        )
    incident = area_m2 * g
    eta = np.full_like(incident, np.nan, dtype=float)
    np.divide(power, incident, out=eta, where=incident > 0)
    energy = np.cumsum(np.where(dt > 0, power * dt, 0))
    irradiation = np.cumsum(np.where(dt > 0, incident * dt, 0))
    running = np.asarray(data["mass_flow_kg_per_s"]) > 0
    no_sink = np.asarray(data.get("no_heat_sink", np.zeros_like(dt))) > 0
    return dict(
        collector_efficiency_fraction=eta,
        collector_energy_j=energy,
        irradiation_energy_j=irradiation,
        specific_yield_energy_j_per_m2=energy / area_m2,
        pump_running_time_s=np.cumsum(
            np.where(
                dt > 0,
                np.where(
                    np.isfinite(data["mass_flow_kg_per_s"]),
                    running * dt,
                    np.nan,
                ),
                0,
            )
        ),
        stagnation_suspected_active=((g >= 200) & ~running & no_sink).astype(
            float
        ),
    )


def weighted_efficiency(energy_j, irradiation_j):
    """Ratio of actual energy sums, including multiple collector fields."""
    incident = float(np.sum(irradiation_j))
    energy = float(np.sum(energy_j))
    return (
        energy / incident
        if np.isfinite(incident) and np.isfinite(energy) and incident > 0
        else None
    )


def enrich_traces(traces, components, media, options=None, volumes=None):
    """Add shared channels before CSV, Plotly and replay consume the traces."""
    options = options or {}
    summaries = {}
    for identity, (_times, steps, data, interval) in traces.items():
        component = components.get(identity)
        if component is None:
            continue
        p = component.parameters
        if component.kind == "thermal_storage":
            layers = sorted(
                (
                    k
                    for k in data
                    if k.startswith("layer_") and k.endswith("_temperature_k")
                ),
                key=lambda k: int(k.split("_")[1]),
            )
            if not layers and p.get("layers", 1) == 1:
                layers = [
                    k
                    for k in ("mean_temperature_k", "temperature_k")
                    if k in data
                ][:1]
            if not layers:
                summaries[identity] = dict(
                    availability="missing_layer_profile"
                )
                continue
            n = len(layers)
            if volumes and identity in volumes:
                v = volumes[identity]
            elif p.get("geometry") == "truncated_pyramid":
                # Exact integral of squared, linearly varying side length.
                sides = np.linspace(
                    p["top_side_length_m"], p["bottom_side_length_m"], n + 1
                )
                v = (
                    p["height_m"]
                    / n
                    / 3
                    * (
                        sides[:-1] ** 2
                        + sides[:-1] * sides[1:]
                        + sides[1:] ** 2
                    )
                )
            else:
                v = np.full(n, p["volume_m3"] / n)
            medium = media[component.medium]
            settings = options.get(identity, {})
            if hasattr(settings, "model_dump"):
                settings = settings.model_dump()
            defaults = dict(
                reference_temperature_k=273.15,
                ambient_temperature_k=283.15,
                supply_temperature_k=333.15,
                return_temperature_k=318.15,
                minimum_temperature_k=283.15,
                maximum_temperature_k=363.15,
                thresholds_k=[283.15, 313.15, 333.15, 353.15],
            )
            settings = defaults | settings
            network_id = settings.pop("network_component", None)
            if network_id is not None:
                network = traces[network_id][2]
                network_times = traces[network_id][0]
                for field, channel in (
                    ("supply_temperature_k", "supply_setpoint_temperature_k"),
                    ("return_temperature_k", "return_temperature_k"),
                ):
                    settings[field] = np.interp(
                        _times,
                        network_times,
                        network[channel],
                        left=np.nan,
                        right=np.nan,
                    )
                    # At t=0 use the configured temperature reference.
                    settings[field] = np.where(
                        (_times == 0) & ~np.isfinite(settings[field]),
                        defaults[field],
                        settings[field],
                    )
            recorded_settings = dict(settings)
            for field in ("supply_temperature_k", "return_temperature_k"):
                if isinstance(recorded_settings[field], np.ndarray):
                    recorded_settings[field] = dict(
                        source_component=network_id,
                        source_channel="supply_setpoint_temperature_k"
                        if field == "supply_temperature_k"
                        else "return_temperature_k",
                    )
                data["diagnostic_" + field] = np.broadcast_to(
                    settings[field], len(_times)
                ).copy()
            data.update(
                storage_metrics(
                    np.array([data[k] for k in layers]).T,
                    v,
                    medium.density_kg_per_m3,
                    medium.specific_heat_j_per_kg_k,
                    **settings,
                )
            )
            inventory = data["diagnostic_stored_energy_j"]
            data["inventory_change_energy_j"] = inventory - inventory[0]
            for direction in ("charge", "discharge"):
                key = f"{direction}_energy_j"
                if key in data:
                    from enersyslab.thermal_reporting import interval_rates

                    data[f"{direction}_power_w"] = interval_rates(
                        _times, data[key]
                    )
                    interval.add(f"{direction}_power_w")
            if "loss_energy_j" in data:
                from enersyslab.thermal_reporting import interval_rates

                data["loss_power_w"] = interval_rates(
                    _times, data["loss_energy_j"]
                )
                interval.add("loss_power_w")
            if all(
                k in data
                for k in (
                    "charge_energy_j",
                    "discharge_energy_j",
                    "loss_energy_j",
                )
            ):
                denominator = (
                    data["charge_energy_j"] - data["inventory_change_energy_j"]
                )
                eta = np.full(len(_times), np.nan)
                valid = (
                    (denominator > 0)
                    & (data["discharge_energy_j"] > 0)
                    & (data["loss_energy_j"] >= -1e-3)
                    & (denominator >= data["discharge_energy_j"] - 1e-3)
                )
                np.divide(
                    data["discharge_energy_j"],
                    denominator,
                    out=eta,
                    where=valid,
                )
                data["storage_efficiency_fraction"] = eta
                data["diagnostic_balance_residual_energy_j"] = (
                    data["charge_energy_j"]
                    - data["discharge_energy_j"]
                    - data["loss_energy_j"]
                    - data["inventory_change_energy_j"]
                )
            summaries[identity] = dict(
                references=recorded_settings,
                layer_volumes_m3=list(map(float, v)),
                mass_kg=float(np.sum(v) * medium.density_kg_per_m3),
                capacity_j_per_k=float(
                    np.sum(v)
                    * medium.density_kg_per_m3
                    * medium.specific_heat_j_per_kg_k
                ),
                final={
                    k: float(a[-1]) if np.isfinite(a[-1]) else None
                    for k, a in data.items()
                    if k.startswith(
                        (
                            "diagnostic_",
                            "direct_",
                            "exergy_",
                            "thermal_soc_",
                            "stratification_",
                            "remaining_",
                        )
                    )
                },
            )
        elif component.kind == "solar_thermal":
            required = {
                "irradiance_w_per_m2",
                "heat_power_w",
                "mass_flow_kg_per_s",
            }
            if not required <= set(data):
                summaries[identity] = dict(
                    availability="missing_native_channels",
                    missing_channels=sorted(required - set(data)),
                )
                continue
            data.update(solar_metrics(data, steps, p["reference_area_m2"]))
            from enersyslab.thermal_reporting import solar_states

            data.update(solar_states(data, steps))
            for key in (
                "inlet_temperature_k",
                "collector_outlet_temperature_k",
            ):
                if key in data:
                    interval.add(key)
            if (
                "inlet_temperature_k" in data
                and "collector_outlet_temperature_k" in data
            ):
                data["mean_temperature_k"] = (
                    data["inlet_temperature_k"]
                    + data["collector_outlet_temperature_k"]
                ) / 2
                interval.add("mean_temperature_k")
            running = data["mass_flow_kg_per_s"] > 0
            for source, target in (
                ("inlet_temperature_k", "diagnostic_inlet_temperature_k"),
                (
                    "collector_outlet_temperature_k",
                    "diagnostic_outlet_temperature_k",
                ),
            ):
                if source in data:
                    data[target] = np.where(running, data[source], np.nan)
                    interval.add(target)
            if "mean_temperature_k" in data:
                data["mean_temperature_k"] = np.where(
                    running, data["mean_temperature_k"], np.nan
                )
            # Keep ratios on their native intervals during playback.
            interval.add("collector_efficiency_fraction")
            summaries[identity] = dict(
                reference_area_m2=p["reference_area_m2"],
                area_basis=p.get("reference_area_basis", "unspecified"),
                collector_efficiency_fraction=weighted_efficiency(
                    data["collector_energy_j"][-1],
                    data["irradiation_energy_j"][-1],
                ),
                collector_energy_j=float(data["collector_energy_j"][-1])
                if np.isfinite(data["collector_energy_j"][-1])
                else None,
                pump_running_time_s=float(data["pump_running_time_s"][-1])
                if np.isfinite(data["pump_running_time_s"][-1])
                else None,
            )
    return summaries
