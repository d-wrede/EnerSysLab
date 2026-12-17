"""Combined diagnostic figures using the common native plot preparation."""

from pathlib import Path

GROUPS = {
    "collector_efficiency": (
        "Collector efficiency, irradiation and temperatures",
        (
            "collector_efficiency_fraction",
            "irradiance_w_per_m2",
            "mean_temperature_k",
            "inlet_temperature_k",
            "collector_outlet_temperature_k",
        ),
    ),
    "solar_yield_temperature": (
        "Solar yield and required charging temperature",
        (
            "collector_energy_j",
            "useful_solar_energy_j",
            "specific_yield_energy_j_per_m2",
            "charge_target_temperature_k",
        ),
    ),
    "solar_operation": (
        "Operating states and interruption causes",
        (
            "solar_operating_state",
            "temperature_unreachable_active",
            "no_heat_sink_active",
            "heat_sink_curtailment_active",
            "flow_limit_active",
            "storage_temperature_limit_active",
            "plant_limit_active",
            "stagnation_suspected_active",
            "thermal_curtailment_power_w",
            "sink_curtailment_power_w",
        ),
    ),
    "storage_energy": (
        "Total and theoretical directly usable heat",
        (
            "diagnostic_stored_energy_j",
            "direct_energy_j",
            "remaining_capacity_energy_j",
            "thermal_soc_fraction",
        ),
    ),
    "storage_thresholds": (
        "Heat and volume above thresholds",
        ("threshold_",),
    ),
    "storage_exergy": (
        "Exergy and stratification advantage",
        ("exergy_energy_j", "stratification_exergy_energy_j"),
    ),
    "storage_stratification": (
        "Temperature heterogeneity, spread and inversions",
        (
            "temperature_standard_deviation_k",
            "temperature_spread_k",
            "temperature_inversions",
        ),
    ),
    "storage_exchanges": (
        "Charge, discharge, loss paths and inventory change",
        (
            "charge_power_w",
            "discharge_power_w",
            "loss_power_w",
            "charge_energy_j",
            "discharge_energy_j",
            "loss_energy_j",
            "air_loss_energy_j",
            "ground_transfer_energy_j",
            "ground_far_energy_j",
            "inventory_change_energy_j",
            "storage_efficiency_fraction",
        ),
    ),
}


def diagnostic_figures(
    traces,
    *,
    start_s=None,
    end_s=None,
    max_points=None,
    full_resolution=False,
    reduction_log=None,
):
    """Eight figure families with synchronized axes for each unit."""
    import numpy as np
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    from enersyslab.plotting import prepare_curves
    from enersyslab.result_source import Trace
    from enersyslab.thermal_reporting import OPERATING_STATES

    figures = {}
    for name, (title, requested) in GROUPS.items():
        selected = []
        for trace in traces:
            if not any(
                k in trace.data
                for k in (
                    "collector_efficiency_fraction",
                    "diagnostic_stored_energy_j",
                )
            ):
                continue
            keys = [
                k
                for k in trace.data
                if k in requested
                or ("threshold_" in requested and k.startswith("threshold_"))
            ]
            if not keys:
                continue
            subset = Trace(
                trace.name,
                {k: trace.data[k] for k in ("time_s", "dt_s", *keys)},
                {"channels": trace.metadata.get("channels", {})},
            )
            curves = prepare_curves(
                subset,
                start_s=start_s,
                end_s=end_s,
                max_points=max_points,
                full_resolution=full_resolution,
                reduction_log=reduction_log,
            )
            for curve in curves:
                if curve.channel not in keys:
                    continue
                if curve.channel.endswith("_fraction"):
                    curve.values = curve.values * 100
                    curve.unit = "%"
                if curve.channel == "solar_operating_state":
                    curve.unit = "state code"
                selected.append((trace.name, curve))
        if not selected:
            continue
        units = list(dict.fromkeys(curve.unit for _, curve in selected))
        fig = make_subplots(
            rows=len(units),
            cols=1,
            shared_xaxes=True,
            vertical_spacing=min(0.08, 0.3 / max(1, len(units) - 1)),
        )
        for identity, curve in selected:
            values = curve.values
            x = curve.x / 3600
            if curve.style == "interval" and len(x) == len(values) + 1:
                values = np.r_[values, values[-1]]
            fig.add_trace(
                go.Scatter(
                    x=x,
                    y=values,
                    name=f"{identity}: {curve.label}",
                    line_shape="hv"
                    if curve.style in ("interval", "post")
                    else "linear",
                    connectgaps=False,
                ),
                row=units.index(curve.unit) + 1,
                col=1,
            )
            if curve.channel == "solar_operating_state":
                fig.update_yaxes(
                    tickvals=list(OPERATING_STATES),
                    ticktext=list(OPERATING_STATES.values()),
                    row=units.index(curve.unit) + 1,
                    col=1,
                )
        for row, unit in enumerate(units, 1):
            fig.update_yaxes(title_text=unit, row=row, col=1)
        fig.update_xaxes(
            title_text="Simulation time [h]", row=len(units), col=1
        )
        fig.update_layout(
            title=title,
            height=max(450, 240 * len(units)),
            hovermode="x unified",
        )
        figures[name] = fig
    return figures


def write_diagnostic_figures(traces, output, **options):
    output = Path(output)
    files = []
    for name, fig in diagnostic_figures(traces, **options).items():
        target = output / f"diagnostics_{name}.html"
        fig.write_html(
            target,
            include_plotlyjs="plotly.min.js",
            config={"displaylogo": False},
        )
        files.append(target)
    return files
