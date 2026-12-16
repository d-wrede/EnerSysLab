"""Analyze native thermal diagnostics without rewriting retained archives."""

import argparse
import hashlib
from pathlib import Path
from time import perf_counter

import numpy as np
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from enersyslab.plotting import load_run
from enersyslab.results import channel_metadata, write_result_json
from enersyslab.thermal_plots import write_diagnostic_figures


def study(traces, manifest):
    """Operating correlations without causal attribution."""
    by_name = {t.name: t for t in traces}
    output = {}
    for name, layout in (
        manifest.get("plant", {}).get("assemblies", {}).items()
    ):
        solar, storage = layout.get("solar_collector"), layout.get("storage")
        if solar not in by_name or storage not in by_name:
            continue
        s, p = by_name[solar], by_name[storage]
        eta = s.data["collector_efficiency_fraction"]
        # Receiving temperature belongs to the beginning of each interval.
        previous = np.interp(
            s.times - s.data["dt_s"], p.times, p.data["top_temperature_k"]
        )
        valid = (
            (s.data["dt_s"] > 0)
            & (s.data["heat_power_w"] > 0)
            & np.isfinite(eta)
        )
        weights = s.data["dt_s"][valid]
        x, y = previous[valid], eta[valid]
        if weights.size:
            dx, dy = (
                x - np.average(x, weights=weights),
                y - np.average(y, weights=weights),
            )
            denominator = np.sqrt(
                np.sum(weights * dx**2) * np.sum(weights * dy**2)
            )
            correlation = (
                float(np.sum(weights * dx * dy) / denominator)
                if denominator > 0
                else None
            )
        else:
            correlation = None
        offset = manifest.get("time_reference", {}).get(
            "source_time_offset_s", 0
        )
        seasonal = {}
        for label, start, stop in [
            ("summer", 151 * 86400, 243 * 86400),
            ("summer_to_autumn", 212 * 86400, 304 * 86400),
        ]:
            mask = (p.times + offset >= start) & (p.times + offset <= stop)
            seasonal[label] = {
                k: dict(
                    statistic_kind="state_summary",
                    unit=channel_metadata(k)["unit"],
                    minimum=float(np.nanmin(p.data[k][mask])),
                    maximum=float(np.nanmax(p.data[k][mask])),
                    initial=float(p.data[k][mask][0]),
                    final=float(p.data[k][mask][-1]),
                )
                for k in (
                    "diagnostic_stored_energy_j",
                    "direct_energy_j",
                    "exergy_energy_j",
                    "stratification_exergy_energy_j",
                    "temperature_standard_deviation_k",
                    "temperature_spread_k",
                    "remaining_capacity_energy_j",
                )
                if mask.any()
            }
        output[name] = dict(
            operating_duration_weighted_efficiency_vs_previous_top_correlation=correlation,
            interpretation="observational covariance only",
            seasonal=seasonal,
            separate_existing_new_fields=(
                "Requires independently modeled fields; "
                "the equivalent C5 field cannot be split"
            ),
        )
    return output


def analyze(run, output, max_points=3000):
    output = Path(output)
    if output.exists():
        raise ValueError("Choose a fresh output directory")
    started = perf_counter()
    manifest, _, traces = load_run(run)
    report = manifest["thermal_metrics"]
    report["study"] = study(traces, manifest)
    report["provenance"] = dict(
        source=str(Path(run).resolve()),
        manifest_sha256=hashlib.sha256(
            (Path(run) / "manifest.json").read_bytes()
        ).hexdigest(),
        recording="native accepted intervals; before display reduction",
    )
    output.mkdir(parents=True)
    write_result_json(output / "thermal_metrics.json", report)
    (output / "plotly.min.js").write_text(get_plotlyjs())
    paths = write_diagnostic_figures(traces, output, max_points=max_points)
    months = report["calendar"].get("months", [])
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        subplot_titles=[
            "Monthly collector efficiency",
            "Monthly solar exchange",
            "PTES monthly temperature",
        ],
    )
    for identity, summary in report["components"].items():
        if "reference_area_m2" not in summary:
            continue
        selected = [m["components"].get(identity, {}) for m in months]
        fig.add_trace(
            go.Scatter(
                x=[m["month"] for m in months],
                y=[
                    100 * p["collector_efficiency_fraction"]
                    if p.get("collector_efficiency_fraction") is not None
                    else None
                    for p in selected
                ],
                name=identity + " efficiency",
            ),
            row=1,
            col=1,
        )
        for key in (
            "collector_energy_j",
            "useful_solar_energy_j",
            "solar_loop_loss_energy_j",
        ):
            fig.add_trace(
                go.Bar(
                    x=[m["month"] for m in months],
                    y=[
                        p.get("exchanges", {}).get(key, 0) / 3.6e9
                        if p.get("exchanges", {}).get(key) is not None
                        else None
                        for p in selected
                    ],
                    name=identity + ": " + key,
                ),
                row=2,
                col=1,
            )
    for identity, summary in report["components"].items():
        if "layer_volumes_m3" not in summary:
            continue
        fig.add_trace(
            go.Scatter(
                x=[m["month"] for m in months],
                y=[
                    m["components"]
                    .get(identity, {})
                    .get("states", {})
                    .get("diagnostic_mean_temperature_k", {})
                    .get("time_mean", 273.15)
                    - 273.15
                    for m in months
                ],
                name=identity + " mean",
            ),
            row=3,
            col=1,
        )
    for row, unit in enumerate(["%", "MWh", "°C"], 1):
        fig.update_yaxes(title_text=unit, row=row, col=1)
    fig.update_layout(height=1000)
    fig.write_html(output / "monthly.html", include_plotlyjs="plotly.min.js")
    links = "".join(
        f'<li><a href="{p.name}">{p.stem}</a></li>'
        for p in [output / "monthly.html", *paths]
    )
    (output / "thermal_metrics.html").write_text(
        '<!doctype html><meta charset="utf-8">'
        "<title>Thermal diagnostics</title><h1>Native thermal diagnostics</h1>"
        "<p>Totals and efficiencies use native accepted intervals; "
        "plots are reduced for display.</p><ul>" + links + "</ul>"
    )
    report["generation"] = dict(
        wall_time_s=perf_counter() - started,
        plot_max_points=max_points,
        html_and_asset_bytes=sum(p.stat().st_size for p in output.iterdir()),
    )
    write_result_json(output / "thermal_metrics.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-points", type=int, default=3000)
    args = parser.parse_args()
    analyze(args.run, args.output, args.max_points)


if __name__ == "__main__":
    main()
