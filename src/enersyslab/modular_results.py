"""Map accepted modular observations onto the existing saved-run contract."""

import numpy as np

from enersyslab.annual_report import calendar_report
from enersyslab.results import (
    channel_metadata,
    ground_energy_balance,
    result_metadata,
)


def solar_operating_summary(rows):
    """Duration-weighted metrics from accepted interval diagnostics."""
    flow = np.array([r["routing"]["new_mass_flow_kg_per_s"] for r in rows])
    dt = np.array([r["dt_s"] for r in rows])
    active = flow > 0
    order = np.argsort(flow[active], kind="stable")
    values, weights = flow[active][order], dt[active][order]
    cumulative = np.cumsum(weights)

    def percentile(fraction):
        return (
            float(
                values[np.searchsorted(cumulative, fraction * cumulative[-1])]
            )
            if len(values)
            else 0.0
        )

    def hours(key):
        return sum(r["dt_s"] * r["routing"].get(key, 0) for r in rows) / 3600

    return dict(
        maximum_mass_flow_kg_per_s=float(max(flow, default=0)),
        operating_p95_mass_flow_kg_per_s=percentile(0.95),
        operating_p99_mass_flow_kg_per_s=percentile(0.99),
        maximum_mass_flow_hours=hours("new_mass_flow_limited"),
        thermal_curtailment_hours=hours("new_thermal_curtailment_active"),
        thermal_curtailed_energy_mwh=hours("new_thermal_curtailment_power_w")
        / 1e6,
        sink_curtailed_energy_mwh=hours("new_sink_curtailment_power_w") / 1e6,
        pump_starts=int(np.count_nonzero(active & ~np.r_[False, active[:-1]])),
    )


def storage_observations(member, *, candidate=None):
    """Observe an actual TES state; never substitute withdrawal means."""
    model = candidate.model if candidate else member.model
    state = candidate.result.state if candidate else member.state
    loss = member.loss_j + (candidate.exchange.loss_j if candidate else 0)
    layers = state.temperatures + 273.15
    volumes = model._V_nodes
    values = dict(
        mean_temperature_k=float(np.average(layers, weights=volumes)),
        top_temperature_k=float(layers[0]),
        bottom_temperature_k=float(layers[-1]),
        stored_energy_j=float(model.get_stored_energy(state)),
        loss_energy_j=float(loss),
    )
    values.update(
        (f"layer_{i}_temperature_k", float(v)) for i, v in enumerate(layers)
    )
    parameters = member.design.parameters or {}
    if parameters.get("loss_model") == "transient_ground":
        names = [
            "air_loss_energy_j",
            "ground_transfer_energy_j",
            "ground_stored_energy_j",
            "ground_far_energy_j",
            *[
                f"ground_near_wall_{i}_temperature_k"
                for i in range(len(layers))
            ],
            *[
                f"ground_layer_{i}_cell_{j}_temperature_k"
                for i in range(len(layers))
                for j in range(parameters["ground"]["layers"])
            ],
        ]
        values.update(
            zip(
                names,
                model.config.loss_model.observations(state.loss_state, loss),
                strict=True,
            )
        )
    return values


def restart_storage(member):
    from enersyslab.analytic_buffer import AnalyticBuffer

    if isinstance(member, AnalyticBuffer):
        return {"temperature_deg_c": member.state.T_top}
    state = {"temperatures_deg_c": member.state.temperatures.tolist()}
    if (member.design.parameters or {}).get(
        "loss_model"
    ) == "transient_ground":
        state["ground_temperatures_deg_c"] = member.state.loss_state[
            1:, :-1
        ].tolist()
    return state


def prepare_routed(runtime, result):
    """Reuse traces, manifests, summaries and physical restart YAML."""
    documents = {}
    metric_keys, volumes = {}, {}
    config = runtime.config
    traces, balances, restart, roles = {}, {}, {}, {}
    provenance = {}
    for name, part in runtime.assemblies.items():
        from enersyslab.modular_config import RoutedLayout

        layout = config.plant.assemblies[name]
        if not isinstance(layout, RoutedLayout):
            other_traces, other_balances, other_restart = reference_data(
                part.view, result["assemblies"][name]
            )
            traces.update(other_traces)
            balances.update(
                {f"{name}.{k}": v for k, v in other_balances.items()}
            )
            restart.update(other_restart)
            continue
        b = part.view.coordinator
        from enersyslab.result_processing import AcceptedJournal, ColumnRecords

        rows = (
            ColumnRecords(b.rows)
            if isinstance(b.rows, AcceptedJournal)
            else b.rows
        )
        times = np.array([0, *[r["time_s"] for r in rows]])
        steps = np.array([0, *[r["dt_s"] for r in rows]])
        summary = result["assemblies"][name]
        balances.update(
            {f"{name}.{k}": v for k, v in summary["balances"].items()}
        )

        def save(
            identity,
            observations,
            initial=None,
            interval=(),
            times=times,
            steps=steps,
        ):
            keys = list(observations[0])
            initial = initial or {}
            data = {
                key: np.array(
                    [initial.get(key, np.nan), *[r[key] for r in observations]]
                )
                for key in keys
            }
            traces[identity] = times, steps, data, set(interval)
            return data

        for index, identity in enumerate(layout.stores):
            observations = [
                dict(r["storages"][identity]["observations"]) for r in rows
            ]
            for row, obs in zip(rows, observations, strict=True):
                s = row["storages"][identity]
                for key in (
                    "charge_mass_flow_kg_per_s",
                    "discharge_mass_flow_kg_per_s",
                    "charge_inlet_temperature_k",
                    "discharge_inlet_temperature_k",
                    "upper_header_temperature_k",
                    "lower_header_temperature_k",
                    "net_mass_flow_kg_per_s",
                ):
                    obs[key] = s[key]
                (
                    obs["upper_withdrawal_temperature_k"],
                    obs["lower_withdrawal_temperature_k"],
                ) = s["withdrawal_means_k"]
                obs["upper_port_power_w"], obs["lower_port_power_w"] = (
                    np.asarray(s["port_energy_j"]) / row["dt_s"]
                )
            initial_observations = dict(b.initial_observations[identity])
            if b.assembly.buffered:
                initial_observations.update(
                    solar_inventory_energy_j=0.0,
                    pellet_inventory_energy_j=0.0,
                    unknown_inventory_energy_j=b.initial_energies[index],
                )
            endpoint = set(initial_observations)
            data = save(
                identity,
                observations,
                initial_observations,
                set(observations[0]) - endpoint,
            )
            restart[identity] = restart_storage(b.external.members[index])
            metric_keys[identity] = {
                k
                for k in data
                if k.endswith("_energy_j")
                or k.startswith("layer_")
                or k
                in (
                    "mean_temperature_k",
                    "top_temperature_k",
                    "bottom_temperature_k",
                    "upper_port_power_w",
                    "lower_port_power_w",
                )
            }
            volumes[identity] = b.external.members[index].model._V_nodes.copy()
            ground = ground_energy_balance(
                {key: values[-1] for key, values in data.items()}
            )
            if ground:
                balances[f"{identity}.ground"] = ground

        # Powers are the actual accepted interval claims, integrated once here
        # for presentation; raw claims remain in the archive.
        ptes = traces[layout.storage][2]
        routing_keys = summary["channel_semantics"]["routing_power_channels"]
        for key in routing_keys:
            powers = np.array([r["routing"][key] for r in rows])
            ptes[f"routing_{key}_energy_j"] = np.r_[
                0, np.cumsum(powers * steps[1:])
            ]
        metric_keys[layout.storage].update(
            f"routing_{k}_energy_j" for k in routing_keys
        )
        from enersyslab.heat_origin import assign_routing

        assign_routing(ptes, layout.buffer_charge_source or "solar")
        routing_keys = list(
            dict.fromkeys([*routing_keys, "solar_network", "pellet_network"])
        )
        energy_sources = {
            "solar": (
                "existing_direct",
                "new_direct",
                "existing_charge",
                "new_charge",
            ),
            "boiler": ("pellet",),
            "delivered": ("delivered",),
            "demand": ("demand",),
            "unmet": ("unmet",),
        }
        if b.assembly.buffered:
            energy_sources["solar"] = ("new_direct", "new_charge")
        for target, sources in energy_sources.items():
            ptes[f"{target}_energy_j"] = sum(
                ptes[f"routing_{key}_energy_j"] for key in sources
            )
        ptes["incident_energy_j_per_m2"] = np.r_[
            0, np.cumsum([r["irradiance_w_per_m2"] * r["dt_s"] for r in rows])
        ]
        ptes["lid_ambient_temperature_k"] = np.array(
            [np.nan, *[r["ambient_temperature_k"] for r in rows]]
        )
        traces[layout.storage][3].add("lid_ambient_temperature_k")
        for identity in layout.boilers:
            observations = [dict(r["boilers"][identity]) for r in rows]
            if (
                identity == layout.boilers[0]
                and "boiler_dispatch" in rows[0]["routing"]
            ):
                for observation, row in zip(observations, rows, strict=True):
                    dispatch = row["routing"]["boiler_dispatch"]
                    observation.update(
                        {
                            "dispatch_" + key: value
                            for key, value in dispatch.items()
                            if isinstance(value, (int, float))
                        }
                    )
            initial = dict(observations[0])
            initial.update(
                config.scenario.initial_state[identity].model_dump()
            )
            for key in initial:
                if key.endswith("_energy_j") or key in (
                    "starts",
                    "running_time_s",
                ):
                    initial[key] = 0
                elif key not in ("mode", "start_remaining_s"):
                    initial[key] = np.nan
            save(
                identity,
                observations,
                initial,
                (
                    "heat_power_w",
                    "command_power_w",
                    "inlet_temperature_k",
                    "outlet_temperature_k",
                ),
            )
        save(
            layout.load,
            [
                {
                    **r["network"],
                    **{
                        key.removeprefix("network_"): value
                        for key, value in r["routing"].items()
                        if key.startswith("network_")
                    },
                }
                for r in rows
            ],
            interval=set(rows[0]["network"])
            | {
                key.removeprefix("network_")
                for key in rows[0]["routing"]
                if key.startswith("network_")
            },
        )
        # Export only recorded collector/pipe signals, without fabricating
        # instantaneous collector temperatures or inventing a bypass flow.
        solar = []
        for row in rows:
            rate = row["routing"]
            solar.append(
                dict(
                    heat_power_w=rate["new_collector"],
                    outlet_temperature_k=rate["new_outlet_temperature_k"],
                    mass_flow_kg_per_s=rate["new_mass_flow_kg_per_s"],
                    irradiance_w_per_m2=row["irradiance_w_per_m2"],
                    **{
                        key.removeprefix("new_"): value
                        for key, value in rate.items()
                        if key.startswith("new_")
                        and key
                        not in (
                            "new_outlet_temperature_k",
                            "new_mass_flow_kg_per_s",
                        )
                        and (
                            key.endswith(
                                (
                                    "_temperature_k",
                                    "_difference_k",
                                    "_kg_per_s",
                                    "_power_w",
                                    "_active",
                                    "_limited",
                                )
                            )
                            or key
                            in (
                                "new_operating_mode",
                                "new_no_heat_sink",
                                "new_temperature_unreachable",
                            )
                        )
                    },
                )
            )
        save(layout.solar_collector, solar, interval=solar[0].keys())
        metric_keys[layout.solar_collector] = set(solar[0])
        metric_keys[layout.load] = {
            "supply_setpoint_temperature_k",
            "return_temperature_k",
        }
        for identity, prefix in (
            (layout.supply_pipe, "solar_supply_pipe"),
            (layout.return_pipe, "solar_return_pipe"),
        ):
            observations = [
                {
                    q: r["routing"][f"{prefix}_{q}"]
                    for q in (
                        "inlet_temperature_k",
                        "outlet_temperature_k",
                        "mass_flow_kg_per_s",
                        "loss_power_w",
                    )
                }
                for r in rows
            ]
            save(identity, observations, interval=observations[0].keys())
            metric_keys[identity] = {
                "inlet_temperature_k",
                "outlet_temperature_k",
            }
        diagnostics = [r["diagnostics"] for r in rows]
        save(f"{name}.solver", diagnostics, interval=diagnostics[0].keys())
        roles[name] = dict(
            storage=layout.storage,
            buffer=layout.buffer,
            solar=layout.solar_collector,
            solar_fields=[layout.solar_collector],
            boiler=layout.boilers[-1],
            boilers=layout.boilers,
            load=layout.load,
        )
        provenance.update(
            {v["path"]: v["sha256"] for v in summary["provenance"].values()}
        )
        totals = {
            key: float(ptes[f"routing_{key}_energy_j"][-1]) / 3.6e9
            for key in routing_keys
        }
        from enersyslab.heat_origin import ATTRIBUTION

        for key in ptes:
            if key.startswith("routing_pooled_"):
                totals[
                    key.removeprefix("routing_").removesuffix("_energy_j")
                ] = float(ptes[key][-1]) / 3.6e9
        totals["solar_operation"] = solar_operating_summary(rows)
        totals.pop("unknown_network", None)
        totals["origin_accounting"] = ATTRIBUTION
        totals["solar_thermal_demand_coverage_percent"] = (
            100 * totals["solar_network"] / totals["demand"]
            if totals["demand"]
            else None
        )
        for identity, key in (
            (layout.storage, "ptes"),
            (layout.buffer, "buffer"),
        ):
            inventory = traces[identity][2]["stored_energy_j"]
            totals[f"{key}_inventory_change"] = (
                float(inventory[-1] - inventory[0]) / 3.6e9
            )
        if not b.assembly.buffered:
            totals["non_boiler_network"] = (
                totals["delivered"] - totals["pellet"]
            )
        # One routed assembly is the existing fixed-layout Solar-70 view.
        prefix = "" if len(runtime.assemblies) == 1 else f"{name}_"
        documents[f"{prefix}routing_summary.json"] = totals
        report_values = dict(ptes)
        for identity, role in (
            (layout.storage, "ptes"),
            (layout.buffer, "buffer"),
        ):
            report_values[f"{role}_inventory_energy_j"] = traces[identity][2][
                "stored_energy_j"
            ]
        report_values["stored_energy_j"] = sum(
            traces[n][2]["stored_energy_j"] for n in layout.stores
        )
        report_values["loss_energy_j"] = sum(
            traces[n][2]["loss_energy_j"] for n in layout.stores
        )
        extra_energies = [key for key in ptes if key.startswith("routing_")]
        counters = []
        for identity in layout.boilers:
            for key, values in traces[identity][2].items():
                if key.endswith("_energy_j") or key in (
                    "starts",
                    "running_time_s",
                ):
                    channel = f"{identity}_{key}"
                    report_values[channel] = values
                    (
                        extra_energies
                        if key.endswith("_energy_j")
                        else counters
                    ).append(channel)
        report = calendar_report(
            times,
            list(report_values),
            list(report_values.values()),
            0,
            house=True,
            time_offset_s=summary["source_time_offset_s"],
            extra_energy_channels=extra_energies,
            counter_channels=counters,
        )
        report["inventory_scope"] = (
            "PTES and buffer combined; temperature profile is PTES only"
        )
        documents[f"{prefix}calendar_energy_report.json"] = report

    offsets = {
        r["source_time_offset_s"]
        for r in result["assemblies"].values()
        if "source_time_offset_s" in r
    }
    offset = next(iter(offsets)) if len(offsets) == 1 else 0
    return prepare_common(
        runtime,
        traces,
        balances,
        restart,
        roles,
        provenance,
        offset,
        documents,
        metric_keys,
        volumes,
    )


def prepare_common(
    runtime,
    traces,
    balances,
    restart,
    roles=None,
    provenance=None,
    offset=0,
    documents=None,
    metric_keys=None,
    volumes=None,
):
    """Use the established portable file writers for every bounded assembly."""
    config = runtime.config
    if not traces:
        return
    from enersyslab.runtime_thermal import evaluate

    # Diagnostics retain their established channel scope. The same arrays
    # supply export; only the mapping of channel names is projected here.
    metric_traces = {
        name: (
            time,
            dt,
            {
                k: v
                for k, v in data.items()
                if metric_keys is None
                or name not in metric_keys
                or k in metric_keys[name]
            },
            set(interval),
        )
        for name, (time, dt, data, interval) in traces.items()
        if name in config.plant.components
    }
    metrics = evaluate(
        metric_traces,
        config.plant.components,
        config.plant.media,
        getattr(config.plant, "assemblies", {}),
        getattr(config.scenario, "thermal_diagnostics", {}),
        offset,
        volumes,
    )
    for name, (_, _, values, interval) in metric_traces.items():
        traces[name][2].update(values)
        traces[name][3].update(interval)
    documents = dict(documents or {})
    documents["thermal_metrics.json"] = metrics
    for name, report in documents.items():
        if name.endswith("calendar_energy_report.json"):
            report["thermal_diagnostics"] = metrics["calendar"]
    metadata = result_metadata(
        config.plant.components,
        {
            n: list(t[2])
            for n, t in traces.items()
            if n in config.plant.components
        },
    )
    for identity, (_times, _steps, data, interval) in traces.items():
        spec = metadata["results"].setdefault(
            identity,
            dict(
                file=f"{identity}.csv", model="solver_diagnostics", channels={}
            ),
        )
        for key in data:
            channel = channel_metadata(key)
            if spec["model"] == "solver_diagnostics":
                channel["kind"] = "cumulative"
                if key == "maximum_temperature_residual_k":
                    channel.update(unit="K", kind="continuous")
            elif key in interval:
                channel.update(kind="interval_mean", timing="interval_end")
            component = config.plant.components.get(identity)
            if component and component.kind == "thermal_storage":
                direction = key.removesuffix("_power_w")
                energy = f"{direction}_energy_j"
                if (
                    direction in ("charge", "discharge", "loss")
                    and energy in data
                ):
                    channel.update(
                        derived_from=energy, derivation="native_interval_rate"
                    )
            spec["channels"][key] = channel
    from enersyslab.thermal_reporting import OPERATING_STATES

    metadata["thermal_diagnostics"] = dict(
        components={
            k: {
                field: value
                for field, value in v.items()
                if field
                in (
                    "references",
                    "layer_volumes_m3",
                    "reference_area_m2",
                    "area_basis",
                )
            }
            for k, v in metrics["components"].items()
        },
        solar_operating_states={
            str(k): v for k, v in OPERATING_STATES.items()
        },
    )
    metadata["time_reference"]["source_time_offset_s"] = offset
    plant = config.plant.model_dump(by_alias=True)
    plant["connections"] = [
        {"from": link.source, "to": link.target, "id": link.id}
        for link in config.plant.connections
    ]
    manifest = dict(
        **metadata,
        plant=plant,
        controls=config.controls.model_dump(),
        scenario=config.scenario.model_dump(),
        modular_roles=roles or {},
        sha256=provenance or {},
        run_overrides=getattr(runtime, "run_overrides", {}),
        performance_run=getattr(runtime, "performance_run", None),
        numerical_settings=(
            runtime.numerical_settings()
            if hasattr(runtime, "numerical_settings")
            else None
        ),
    )
    balances = {
        name: dict(
            gate,
            within_tolerance=bool(
                abs(gate["residual_j"]) <= gate["tolerance_j"]
            ),
        )
        for name, gate in balances.items()
    }
    from enersyslab.result_processing import ResultBundle

    manifest["thermal_metrics"] = metrics
    manifest["calendar_energy_report"] = next(
        (
            v
            for k, v in documents.items()
            if k.endswith("calendar_energy_report.json")
        ),
        None,
    )
    manifest["duration_s"] = max(t[0][-1] for t in traces.values())
    return ResultBundle(manifest, balances, traces, restart, documents)


def reference_data(view, result):
    """Expose reference traces without claiming a supported replay layout."""
    config, b = view.config, view.coordinator
    layout = config.plant.layout
    traces, restart = {}, {}
    if hasattr(b, "observations"):
        times = np.asarray(result["time_s"])
        steps = np.asarray(result["dt_s"])
        members = getattr(view.external, "members", (view.external,))
        for identity, member in zip(layout.stores, members, strict=True):
            data = {
                key: np.asarray([row[identity][key] for row in b.observations])
                for key in b.observations[0][identity]
            }
            traces[identity] = times, steps, data, set()
            restart[identity] = restart_storage(member)
        balances = {
            "system": dict(
                residual_j=result["balance_residual_j"],
                tolerance_j=result["tolerance_j"],
                within_tolerance=result["passed"],
            )
        }
    else:
        rows = b.rows
        times = np.asarray([0, *[r["time_s"] for r in rows]])
        steps = np.asarray([0, *[r["dt_s"] for r in rows]])
        for identity in layout.boilers:
            keys = rows[0]["boilers"][identity]
            initial = config.scenario.initial_state[identity].model_dump()
            data = {
                key: np.asarray(
                    [
                        initial.get(
                            key,
                            0
                            if channel_metadata(key)["kind"] == "cumulative"
                            else np.nan,
                        ),
                        *[row["boilers"][identity][key] for row in rows],
                    ]
                )
                for key in keys
            }
            interval = {
                key
                for key in keys
                if key.endswith(("_power_w", "_temperature_k"))
            }
            traces[identity] = times, steps, data, interval
        keys = set(rows[0]) - {"time_s", "dt_s", "boilers"}
        data = {
            key: np.asarray([np.nan, *[row[key] for row in rows]])
            for key in keys
        }
        traces[layout.load] = times, steps, data, keys
        balances = result["balances"]
    return traces, balances, restart


def export_reference(view, result, directory):
    traces, balances, restart = reference_data(view, result)
    view.result_bundle = prepare_common(view, traces, balances, restart)
    view.result_bundle.export(directory, view.config.scenario.result_export)
    from enersyslab.result_processing import render_requested

    render_requested(view, directory)


def export_routed(runtime, result, directory):
    """Export the prepared native result without calculating metrics again."""
    bundle = getattr(runtime, "result_bundle", None)
    if bundle is None:
        bundle = prepare_routed(runtime, result)
    bundle.export(directory, runtime.config.scenario.result_export)
