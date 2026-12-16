"""Observe accepted histories without solver or control changes."""

import numpy as np

from enersyslab.thermal_metrics import enrich_traces
from enersyslab.thermal_reporting import bind_exchanges, calendar_metrics


def evaluate(
    traces, components, media, assemblies, options=None, offset=0, volumes=None
):
    """Shared calculation for runtime results and older native archives."""
    bind_exchanges(traces, assemblies)
    summaries = enrich_traces(traces, components, media, options, volumes)
    return dict(
        components=summaries,
        calendar=calendar_metrics(traces, summaries, time_offset_s=offset),
    )


def runtime_diagnostics(runtime, result):
    """Read only committed rows; keep native arrays for subsequent export."""
    from enersyslab.modular_config import RoutedLayout

    traces = {}
    offsets = set()
    volumes = {}
    for name, part in runtime.assemblies.items():
        layout = runtime.config.plant.assemblies[name]
        if not isinstance(layout, RoutedLayout):
            from enersyslab.modular_results import reference_data

            other, _, _ = reference_data(part.view, result["assemblies"][name])
            traces.update(other)
            continue
        coordinator = part.view.coordinator
        rows = coordinator.rows
        if not rows:
            continue
        offsets.add(result["assemblies"][name]["source_time_offset_s"])
        times = np.array([0, *[r["time_s"] for r in rows]])
        steps = np.array([0, *[r["dt_s"] for r in rows]])
        for identity, member in zip(
            layout.stores, coordinator.external.members, strict=True
        ):
            volumes[identity] = member.model._V_nodes.copy()
            initial = coordinator.initial_observations[identity]
            keys = [
                k
                for k in rows[0]["storages"][identity]["observations"]
                if k.endswith("_energy_j")
                or k.startswith("layer_")
                or k
                in (
                    "mean_temperature_k",
                    "top_temperature_k",
                    "bottom_temperature_k",
                )
            ]
            data = {
                k: np.array(
                    [
                        initial.get(
                            k,
                            0.0
                            if k
                            in (
                                "solar_inventory_energy_j",
                                "pellet_inventory_energy_j",
                            )
                            else initial.get("stored_energy_j", np.nan)
                            if k == "unknown_inventory_energy_j"
                            else np.nan,
                        ),
                        *[
                            r["storages"][identity]["observations"][k]
                            for r in rows
                        ],
                    ]
                )
                for k in keys
            }
            for index, port in enumerate(
                ("upper_port_power_w", "lower_port_power_w")
            ):
                data[port] = np.array(
                    [
                        np.nan,
                        *[
                            r["storages"][identity]["port_energy_j"][index]
                            / r["dt_s"]
                            for r in rows
                        ],
                    ]
                )
            traces[identity] = (
                times,
                steps,
                data,
                {"upper_port_power_w", "lower_port_power_w"},
            )
        storage = traces[layout.storage][2]
        for key in result["assemblies"][name]["channel_semantics"][
            "routing_power_channels"
        ]:
            storage[f"routing_{key}_energy_j"] = np.r_[
                0, np.cumsum([r["routing"][key] * r["dt_s"] for r in rows])
            ]
        keys = [
            k
            for k in rows[0]["routing"]
            if k.startswith("new_")
            and (
                k.endswith(
                    (
                        "_temperature_k",
                        "_difference_k",
                        "_kg_per_s",
                        "_power_w",
                        "_active",
                        "_limited",
                    )
                )
                or k
                in (
                    "new_operating_mode",
                    "new_no_heat_sink",
                    "new_temperature_unreachable",
                )
            )
        ]
        solar = {
            k.removeprefix("new_"): np.array(
                [np.nan, *[r["routing"][k] for r in rows]]
            )
            for k in keys
        }
        solar["heat_power_w"] = np.array(
            [np.nan, *[r["routing"]["new_collector"] for r in rows]]
        )
        solar["irradiance_w_per_m2"] = np.array(
            [np.nan, *[r["irradiance_w_per_m2"] for r in rows]]
        )
        traces[layout.solar_collector] = times, steps, solar, set(solar)
        for identity, prefix in (
            (layout.supply_pipe, "solar_supply_pipe"),
            (layout.return_pipe, "solar_return_pipe"),
        ):
            traces[identity] = (
                times,
                steps,
                {
                    key: np.array(
                        [
                            np.nan,
                            *[r["routing"][f"{prefix}_{key}"] for r in rows],
                        ]
                    )
                    for key in ("inlet_temperature_k", "outlet_temperature_k")
                },
                {"inlet_temperature_k", "outlet_temperature_k"},
            )
        network = {
            k: np.array([np.nan, *[r["network"][k] for r in rows]])
            for k in ("supply_setpoint_temperature_k", "return_temperature_k")
        }
        traces[layout.load] = times, steps, network, set(network)
    offset = next(iter(offsets)) if len(offsets) == 1 else 0
    report = evaluate(
        traces,
        runtime.config.plant.components,
        runtime.config.plant.media,
        runtime.config.plant.assemblies,
        runtime.config.scenario.thermal_diagnostics,
        offset,
        volumes,
    )
    runtime.thermal_diagnostic_traces = traces
    runtime.thermal_diagnostic_report = report
    return report
