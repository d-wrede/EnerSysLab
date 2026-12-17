"""Render saved results without importing configuration, PathSim or TES-1D."""

import csv
import hashlib
import json
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from enersyslab.plot_downsampling import (
    coordinated_indices,
    gap_indices,
    point_budget,
    select_indices,
    validate_options,
    window_slice,
)
from enersyslab.plot_labels import channel_label
from enersyslab.results import (
    RESULT_VERSION,
    channel_metadata,
    signal_metadata,
)
from enersyslab.units import convert_document, display_values


@dataclass
class Trace:
    name: str
    data: dict
    metadata: dict

    @property
    def times(self):
        return self.data["time_s"]


def load_run(directory):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    balances = json.loads((directory / "energy_balance.json").read_text())
    version = manifest.get("result_version")
    if version is not None and version not in ("1.0", RESULT_VERSION):
        raise ValueError(f"Unsupported result version: {version}")
    if version == "2.0":
        manifest = convert_document(manifest, to_si=True)
        balances = convert_document(balances, to_si=True)
        for section in ("plant", "controls", "scenario"):
            if section in manifest:
                manifest[section]["schema_version"] = "0.1"
    declared = manifest.get("results")
    entries = (
        declared.items()
        if declared is not None
        else (
            (p.stem, {"file": p.name}) for p in sorted(directory.glob("*.csv"))
        )
    )
    traces = []
    for name, metadata in entries:
        if Path(name).name != name:
            raise ValueError("Invalid component ID in result manifest")
        path = directory / metadata["file"]
        if path.name != metadata["file"] or path.suffix != ".csv":
            raise ValueError("Result files must be CSV files inside the run")
        with path.open(newline="", encoding="utf-8") as stream:
            columns = next(csv.reader(stream), [])
            if not {"time_s", "dt_s"} <= set(columns):
                if declared is None:
                    # Old directories can also contain event-only CSV logs.
                    continue
                raise ValueError(f"Missing time_s/dt_s in {path.name}")
            matrix = np.loadtxt(stream, delimiter=",", ndmin=2)
            if matrix.shape[1] != len(columns):
                raise ValueError(f"Invalid columns in {path.name}")
            data = {c: matrix[:, i] for i, c in enumerate(columns)}
        if version == "2.0":
            data = convert_document(data, to_si=True)
        times, steps = data["time_s"], data["dt_s"]
        if (
            len(times) == 0
            or not np.all(np.isfinite(times))
            or not np.all(np.isfinite(steps))
            or any(np.any(np.isinf(v)) for v in data.values())
            or times[0] != 0
            or steps[0] != 0
            or np.any(steps < 0)
            or np.any(steps[1:][np.diff(times) == 0] != 0)
            or np.any(np.diff(times) < 0)
            or not np.allclose(np.diff(times), steps[1:], rtol=1e-8, atol=1e-7)
        ):
            raise ValueError(
                f"Invalid native accepted-step trace: {path.name}"
            )
        traces.append(Trace(name, data, metadata))
    if not traces:
        raise ValueError("No saved result CSV files found")
    from enersyslab.heat_origin import assign_routing

    for layout in manifest.get("plant", {}).get("assemblies", {}).values():
        if "buffer_charge_source" not in layout:
            continue
        for trace in traces:
            if trace.name == layout.get("storage"):
                assign_routing(trace.data, layout["buffer_charge_source"])
    plant = manifest.get("plant", {})
    if plant.get("media") and plant.get("components"):
        from types import SimpleNamespace

        from enersyslab.runtime_thermal import evaluate

        raw = {
            t.name: (
                t.times,
                t.data["dt_s"],
                t.data,
                {
                    k
                    for k, spec in t.metadata.get("channels", {}).items()
                    if spec.get("kind") == "interval_mean"
                    or spec.get("timing") == "interval_end"
                },
            )
            for t in traces
        }
        summaries = evaluate(
            raw,
            {k: SimpleNamespace(**v) for k, v in plant["components"].items()},
            {k: SimpleNamespace(**v) for k, v in plant["media"].items()},
            plant.get("assemblies", {}),
            manifest.get("scenario", {}).get("thermal_diagnostics", {}),
            manifest.get("time_reference", {}).get("source_time_offset_s", 0),
            {
                k: v["layer_volumes_m3"]
                for k, v in manifest.get("thermal_diagnostics", {})
                .get("components", {})
                .items()
                if "layer_volumes_m3" in v
            },
        )
        manifest["thermal_metrics"] = summaries
        for trace in traces:
            for key in trace.data:
                spec = trace.metadata.setdefault("channels", {}).setdefault(
                    key, channel_metadata(key)
                )
                if key in raw[trace.name][3]:
                    spec["timing"] = "interval_end"
                if (
                    plant["components"].get(trace.name, {}).get("kind")
                    == "thermal_storage"
                ):
                    for direction in ("charge", "discharge", "loss"):
                        if (
                            key == f"{direction}_power_w"
                            and f"{direction}_energy_j" in trace.data
                        ):
                            spec.update(
                                derived_from=f"{direction}_energy_j",
                                derivation="native_interval_rate",
                            )
    return manifest, balances, traces


def interval_mean(times, energy):
    """Return exact native interval edges and energy-derived mean rates."""
    steps = np.diff(times)
    rates = np.full(len(steps), np.nan)
    np.divide(np.diff(energy), steps, out=rates, where=steps > 0)
    return times, rates


def _display(values, unit, *, temperature_difference=False):
    if unit == "K" and temperature_difference:
        return values, "K"
    return display_values(values, unit)


def prepare_curves(
    trace,
    *,
    start_s=None,
    end_s=None,
    max_points=None,
    full_resolution=False,
    reduction_log=None,
    coordinated=False,
    event_indices=None,
):
    """Crop first, then select native samples separately for each curve."""
    validate_options(max_points, full_resolution)
    start = trace.times[0] if start_s is None else start_s
    end = trace.times[-1] if end_s is None else end_s
    budget = (
        None
        if full_resolution
        else (point_budget(end - start) if max_points is None else max_points)
    )
    view = window_slice(trace.times, start, end)
    native_times = trace.times[view]
    data = {name: values[view] for name, values in trace.data.items()}

    shared = None
    if coordinated and budget is not None and len(native_times) > budget:
        series = [v for k, v in data.items() if k not in ("time_s", "dt_s")]
        shared = coordinated_indices(native_times, series, budget)
    mandatory = np.array([], dtype=int)
    if event_indices is not None:
        left = view.start or 0
        mandatory = np.asarray(event_indices) - left
        mandatory = mandatory[
            (mandatory >= 0) & (mandatory < len(native_times))
        ]

    # Activity edges for native powers and flows preserve short operating
    # phases without retaining every analog change during sustained operation.
    activity = []
    specs = trace.metadata.get("channels", {})
    for key, values in data.items():
        spec = signal_metadata(key, specs.get(key))
        if spec["unit"] in ("W", "kg/s"):
            sign = np.sign(np.nan_to_num(values))
            edges = np.flatnonzero(np.diff(sign) != 0)
            activity.extend([edges, edges + 1])
    if activity:
        mandatory = np.unique(np.r_[mandatory, *activity]).astype(int)

    def reduced(name, values, kind="continuous", *, intervals=False):
        # Interval values belong to the interval's LEFT edge. Selecting edges
        # and their native values retains timing without averaging intervals.
        coordinates = native_times[:-1] if intervals else native_times
        limit = max(1, budget - 1) if intervals and budget else budget
        indices, method = select_indices(
            coordinates,
            values,
            limit,
            discrete=kind == "discrete",
            name=f"{trace.name}.{name}",
        )
        required = gap_indices(values)
        if shared is not None and kind != "discrete":
            indices = shared - int(intervals)
            indices = indices[(indices >= 0) & (indices < len(values))]
            method = "coordinated_time_minmax"
        events = mandatory - int(intervals)
        events = events[(events >= 0) & (events < len(values))]
        indices = np.unique(np.r_[indices, required, events]).astype(int)
        if len(values):
            indices = np.unique(np.r_[0, indices, len(values) - 1])
        if (
            budget is not None
            and len(indices) > budget
            and not method.endswith("budget_exceeded")
        ):
            method += "_budget_exceeded"
        x = coordinates[indices]
        if intervals and len(native_times):
            x = np.r_[x, native_times[-1]]
        if reduction_log is not None:
            reduction_log.append(
                {
                    "component": trace.name,
                    "channel": name,
                    "kind": kind,
                    "method": method,
                    "budget_exceeded": budget is not None
                    and len(indices) > budget,
                    "source_points": len(trace.times) - int(intervals),
                    "original_points": len(values),
                    "displayed_points": len(indices),
                    "original_edges": len(native_times) if intervals else None,
                    "displayed_edges": len(x) if intervals else None,
                    "renderer_vertices": 3 * len(indices)
                    if intervals
                    else len(indices),
                }
            )
        return x, values[indices], indices

    curves = []

    def add(
        name, values, unit, kind, group, label, *, interval=False, color=None
    ):
        x, y, indices = reduced(name, values, kind, intervals=interval)
        native = native_times[1:] if interval else native_times
        ends = native_times[1:][indices] if interval else None
        curves.append(
            PreparedCurve(
                name,
                group,
                x,
                y,
                unit,
                label,
                kind,
                "interval"
                if interval
                else ("post" if kind == "discrete" else "line"),
                native[indices],
                ends,
                color,
                native_times[:-1][indices] if interval else None,
            )
        )

    specs = trace.metadata.get("channels", {})
    energies = []
    for name, values in data.items():
        if name in ("time_s", "dt_s"):
            continue
        spec = signal_metadata(name, specs.get(name))
        kind, unit = spec["kind"], spec["unit"]
        group = "energies" if kind == "cumulative" else "signals"
        key = group + "_" + unit.replace("/", "_per_").replace("²", "2")
        converted, display_unit = _display(
            values,
            unit,
            temperature_difference=name.endswith("deficit_temperature_k")
            or (unit == "K" and not name.endswith("temperature_k")),
        )
        interval = (
            kind == "interval_mean" or spec.get("timing") == "interval_end"
        )
        add(
            name,
            converted[1:] if interval else converted,
            display_unit,
            kind,
            key,
            channel_label(name),
            interval=interval,
        )
        if kind == "cumulative" and unit in ("J", "J/m²"):
            energies.append((name, values, unit))
    if len(native_times) > 1:
        for name, energy, unit in energies:
            _, rates = interval_mean(native_times, energy)
            add(
                name + ":interval_mean",
                rates * (1e-3 if unit == "J" else 1),
                "kW" if unit == "J" else "W/m²",
                "interval_mean",
                "power" if unit == "J" else "irradiance",
                channel_label(name, interval_mean=True),
                interval=True,
            )
    add("dt_s", data["dt_s"], "s", "continuous", "steps", "Accepted step size")
    layers = trace.metadata.get("layers")
    if layers:
        layer_curves = sorted(
            [
                (channel, height, f"{height:g} m")
                for channel, height in zip(
                    layers["channels"], layers["heights_m"], strict=True
                )
                if channel in data
            ],
            key=lambda item: -item[1],
        )
    else:
        indices = sorted(
            (int(match[1]), channel)
            for channel in data
            if (match := re.fullmatch(r"layer_(\d+)_temperature_k", channel))
        )
        layer_curves = [
            (channel, None, f"Layer {i}") for i, channel in indices
        ]
    for i, (channel, _height, label) in enumerate(layer_curves):
        # Sampled coolwarm palette: shared by both renderers without importing
        # Matplotlib in the HTML path. Top layers remain red, bottom blue.
        palette = np.array(
            [
                [180, 4, 38],
                [221, 95, 75],
                [244, 152, 122],
                [245, 196, 172],
                [221, 220, 220],
                [185, 208, 249],
                [141, 176, 254],
                [98, 130, 234],
                [59, 76, 192],
            ]
        )
        position = i / max(1, len(layer_curves) - 1) * (len(palette) - 1)
        rgb = [
            np.interp(position, np.arange(len(palette)), colors)
            for colors in palette.T
        ]
        color = "#" + "".join(f"{round(v):02x}" for v in rgb)
        prepared = next(c for c in curves if c.channel == channel)
        curves.append(
            replace(prepared, group="layers", label=label, color=color)
        )
    return curves


@dataclass
class PreparedCurve:
    """Selected values; interval starts/ends override the legacy x envelope."""

    channel: str
    group: str
    x: np.ndarray
    values: np.ndarray
    unit: str
    label: str
    kind: str
    style: str
    native_times: np.ndarray
    interval_ends: np.ndarray | None = None
    color: str | None = None
    interval_starts: np.ndarray | None = None


def interval_segments(curve):
    """Retain each selected native interval; omissions are explicit gaps."""
    starts = curve.interval_starts
    if starts is None:
        starts = curve.x[:-1]
    x = np.column_stack(
        (starts, curve.interval_ends, np.full(len(starts), np.nan))
    )
    y = np.column_stack(
        (curve.values, curve.values, np.full(len(starts), np.nan))
    )
    return x.ravel(), y.ravel()


def calendar_origin(trace):
    """Display saved wall time without host DST conversion."""
    if trace.metadata.get("relative_time"):
        return None
    reference = trace.metadata.get("time_reference", {})
    origin = reference.get("start_datetime")
    if origin:
        from datetime import datetime

        return np.datetime64(
            datetime.fromisoformat(origin).replace(tzinfo=None), "ms"
        )
    if "abstract 365-day year" in reference.get("origin", ""):
        return np.datetime64("2001-01-01", "ms")
    return None


def axis_values(trace, times):
    origin = calendar_origin(trace)
    if origin is None:
        return times / trace.metadata.get("time_scale_s", 3600)
    offset = trace.metadata.get("time_reference", {}).get(
        "source_time_offset_s", 0
    )
    shifted = times + offset
    # Calendar coordinates advance with elapsed native seconds, including
    # display leap days. Repeated weather cycles still have exactly 365 days;
    # never insert a day into a physical interval to align weather months.
    finite = np.isfinite(shifted)
    result = np.full(shifted.shape, np.datetime64("NaT", "ms"))
    result[finite] = origin + (shifted[finite] * 1000).astype(
        "timedelta64[ms]"
    )
    return result


def time_label(trace):
    if calendar_origin(trace) is None:
        unit = trace.metadata.get("time_unit", "h")
        return f"Time since run origin [{unit}]"
    reference = trace.metadata.get("time_reference", {})
    return (
        "Synthetic calendar (fixed MEZ; no historical weather year)"
        if "abstract" in reference.get("origin", "")
        else "Calendar time (saved local offset)"
    )


def configure_mpl_time(ax, trace):
    if calendar_origin(trace) is not None:
        from matplotlib.dates import AutoDateLocator, ConciseDateFormatter

        locator = AutoDateLocator()
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(ConciseDateFormatter(locator))
    ax.set_xlabel(time_label(trace))


def _matplotlib_figures(trace, curves):
    from matplotlib import pyplot as plt

    figures = {}
    for curve in curves:
        if curve.group not in figures:
            fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
            figures[curve.group] = fig
        ax = figures[curve.group].axes[0]
        options = dict(label=curve.label)
        if curve.color:
            options["color"] = curve.color
        x = axis_values(trace, curve.x)
        if curve.style == "interval":
            sx, sy = interval_segments(curve)
            ax.plot(axis_values(trace, sx), sy, **options)
        elif curve.style == "post":
            ax.step(x, curve.values, where="post", **options)
        else:
            ax.plot(x, curve.values, marker=".", markersize=2, **options)
        ax.set_ylabel(curve.unit)
    axes = [fig.axes[0] for fig in figures.values()]
    for ax in axes[1:]:
        ax.sharex(axes[0])
    for fig in figures.values():
        ax = fig.axes[0]
        ax.legend(fontsize="small", loc="upper left", bbox_to_anchor=(1, 1))
        ax.set_title(
            trace.name + " — " + trace.metadata.get("model", "saved run")
        )
        configure_mpl_time(ax, trace)
        ax.grid(True, alpha=0.3)
    return figures


def build_figures(trace, **options):
    """Compatibility entry point for the Matplotlib renderer."""
    return _matplotlib_figures(trace, prepare_curves(trace, **options))


def _html_panel(curve):
    """Stable reading order: operating state, causes, totals, diagnostics."""
    if any(token in curve.channel for token in ("interface", "residual")):
        return 110, f"Interface diagnostics [{curve.unit}]"
    if curve.group == "layers":
        return 20, "Water layer temperature [°C]"
    if curve.kind == "discrete":
        return 50, f"Commands [{curve.unit}]"
    if curve.group == "steps":
        return 120, "Accepted step size [s]"
    if curve.group.startswith("energies_"):
        if curve.unit == "s":
            return 80, "Operating time [s]"
        if curve.channel in ("stored_energy_j", "ground_stored_energy_j"):
            return 70, "Thermal inventory change [MWh]"
        return 75, f"Energy totals [{curve.unit}]"
    if curve.unit == "°C":
        if curve.channel.startswith("ground_"):
            return 25, "Ground temperature [°C]"
        return 10, "Temperature [°C]"
    if curve.unit == "kg/s":
        return 30, "Mass flow [kg/s]"
    if curve.unit == "kW":
        return 40, "Power [kW]"
    if curve.unit == "W/m²":
        return 60, "Irradiance [W/m²]"
    return 90, f"Other signals [{curve.unit}]"


def build_html_figure(trace, curves, *, reduced=False):
    """Render prepared curves on shared interactive time axes."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    # Layer temperatures have their own subplot, avoiding duplicate curves.
    layer_channels = {c.channel for c in curves if c.group == "layers"}
    curves = [
        c
        for c in curves
        if c.group == "layers" or c.channel not in layer_channels
    ]

    def panel(curve):
        if trace.metadata.get("semantic_panels"):
            return 0, curve.group
        return _html_panel(curve)

    panels = sorted({panel(c) for c in curves})
    fig = make_subplots(
        rows=len(panels),
        cols=1,
        shared_xaxes=True,
        vertical_spacing=min(0.04, 0.3 / len(panels)),
        subplot_titles=[title for _, title in panels],
    )
    for c in curves:
        if not len(c.values):
            continue
        x, y = axis_values(trace, c.x), c.values
        native = c.native_times
        stamp = (
            "%{x|%Y-%m-%d %H:%M:%S}"
            if calendar_origin(trace) is not None
            else "%{x:.9g} " + trace.metadata.get("time_unit", "h")
        )
        hover = stamp + "<br>" + c.label + ": %{y:.5g} " + c.unit
        if c.style == "interval":
            sx, y = interval_segments(c)
            x = axis_values(trace, sx)
            custom = np.repeat(
                np.column_stack(
                    (
                        native,
                        c.x[:-1]
                        if c.interval_starts is None
                        else c.interval_starts,
                        c.interval_ends,
                    )
                ),
                3,
                axis=0,
            )
        else:
            custom = native[:, None]
        if trace.metadata.get("debug"):
            hover += "<br>Native time: %{customdata[0]:.9g} s"
            if c.style == "interval":
                hover += (
                    "<br>Native interval: (%{customdata[1]:.9g}, "
                    "%{customdata[2]:.9g}] s"
                )
        row = panels.index(panel(c)) + 1
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                customdata=custom,
                name=c.label,
                legend="legend" if row == 1 else f"legend{row}",
                mode="lines" if c.style != "line" else "lines+markers",
                marker=dict(size=3),
                connectgaps=False,
                line=dict(
                    shape="hv" if c.style != "line" else "linear",
                    color=c.color,
                ),
                hovertemplate=hover + "<extra></extra>",
            ),
            row=row,
            col=1,
        )
    if reduced:
        fig.add_annotation(
            text=(
                "Selected native samples; omitted intervals are gaps. "
                "Zoom does not restore native resolution."
            ),
            xref="paper",
            yref="paper",
            x=0,
            y=1.04,
            showarrow=False,
            font=dict(size=11),
        )
    # Matched but distinct x axes synchronize zoom while each subplot keeps
    # its own hover and readable time ticks.
    fig.update_xaxes(showticklabels=True)
    fig.update_xaxes(
        title_text=time_label(trace),
        row=len(panels),
        col=1,
    )
    for row in range(1, len(panels) + 1):
        axis = "yaxis" if row == 1 else f"yaxis{row}"
        legend = "legend" if row == 1 else f"legend{row}"
        fig.update_layout(
            **{
                legend: dict(
                    x=1.02,
                    y=fig.layout[axis].domain[1],
                    yanchor="top",
                    groupclick="toggleitem",
                )
            }
        )
    fig.update_layout(
        title=dict(
            text=trace.name
            + " — "
            + trace.metadata.get("model", "saved run")
            + (" · Reduced curves" if reduced else " · Native resolution")
        ),
        height=max(500, 300 * len(panels)),
        hovermode="closest",
        hoversubplots="single",
        template="plotly_white",
        legend=dict(groupclick="toggleitem"),
    )
    if calendar_origin(trace) is not None:
        fig.update_xaxes(
            type="date",
            tickformatstops=[
                dict(dtickrange=[None, 86400000], value="%H:%M"),
                dict(dtickrange=[86400000, "M1"], value="%d.%m."),
                dict(dtickrange=["M1", "M12"], value="%b"),
                dict(dtickrange=["M12", None], value="%b %Y"),
            ],
        )
    fig.update_xaxes(showspikes=True, spikemode="across", spikesnap="cursor")
    return fig


def _file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plot_run(
    directory,
    *,
    output=None,
    start_s=None,
    end_s=None,
    show=False,
    max_points=None,
    full_resolution=False,
    format=None,
    renderer=None,
    profile="overview",
    components=None,
    groups=None,
    channels=None,
    raw_channels=False,
    source=None,
    relative_time=False,
):
    formats = {"plotly": "html", "matplotlib": "png"}
    if renderer is not None and renderer not in formats:
        raise ValueError("Plot renderer must be plotly or matplotlib")
    if format is None:
        format = formats.get(renderer, "html")
    if format not in ("html", "png"):
        raise ValueError("Plot format must be html or png")
    if renderer is not None and format != formats[renderer]:
        raise ValueError(
            f"--renderer {renderer} requires --format {formats[renderer]}"
        )
    if format == "png":
        import matplotlib

        if not show:
            matplotlib.use("Agg", force=True)
        from matplotlib import pyplot as plt

        renderer, version = "matplotlib", matplotlib.__version__
    else:
        import plotly
        from plotly.offline import get_plotlyjs

        renderer, version = "plotly", plotly.__version__

    validate_options(max_points, full_resolution)
    for bound in (start_s, end_s):
        if bound is not None and not math.isfinite(bound):
            raise ValueError("Time bounds must be finite")
    from enersyslab.plot_definitions import TraceSource, prepare_diagrams

    if source is None:
        manifest, balances, traces = load_run(directory)
        source = TraceSource(manifest, balances, traces)
    else:
        manifest, balances = source.manifest, source.balances
        traces = None
    if directory is None and output is None:
        raise ValueError("Direct result sources require an output directory")
    output = Path(output) if output is not None else Path(directory) / "plots"
    duration = (
        max(t.times[-1] for t in traces)
        if traces is not None
        else manifest["duration_s"]
    )
    start = 0 if start_s is None else start_s
    end = duration if end_s is None else end_s
    if not 0 <= start < end <= duration:
        raise ValueError(
            f"Time range must satisfy 0 <= start < end <= {duration}"
        )
    output.mkdir(parents=True, exist_ok=True)
    written = []
    reductions = []
    if format == "html":
        (output / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf-8")
    diagrams, aliases = prepare_diagrams(
        source,
        profile=profile,
        components=components,
        groups=groups,
        channels=channels,
        raw_channels=raw_channels,
        start_s=start,
        end_s=end,
        max_points=max_points,
        full_resolution=full_resolution,
        reduction_log=reductions,
    )
    reference = dict(manifest.get("time_reference", {}))
    # Older modular archives saved weather binding and calendar reports but
    # labeled the origin simply "scenario start".
    sources = manifest.get("scenario", {}).get("sources", {})
    inputs = next((v for v in sources.values() if v.get("weather_csv")), {})
    if (
        inputs.get("weather_csv")
        and reference.get("origin") == "scenario start"
    ):
        reference.update(
            origin="January 1 00:00 MEZ of an abstract 365-day year",
            utc_offset="+01:00",
            daylight_saving=False,
        )
    scale, time_unit = (3600, "h")
    if not relative_time and end - start < 3600:
        scale, time_unit = (60, "min") if end - start >= 120 else (1, "s")
    for diagram in diagrams:
        curves = diagram.curves
        trace = Trace(
            diagram.name,
            {},
            {
                "semantic_panels": diagram.semantic,
                "time_reference": reference,
                "time_scale_s": scale,
                "time_unit": time_unit,
                "relative_time": relative_time,
                "debug": profile == "debug",
            },
        )
        if format == "html":
            fig = build_html_figure(
                trace,
                curves,
                reduced=any(
                    r["displayed_points"] < r["original_points"]
                    for r in reductions
                    if (r["component"], r["channel"])
                    in {
                        (s["component"], s["channel"]) for s in diagram.signals
                    }
                ),
            )
            fig.update_xaxes(
                range=list(axis_values(trace, np.array([start, end])))
            )
            signals = {(s["component"], s["channel"]) for s in diagram.signals}
            overflows = sum(
                r["budget_exceeded"]
                for r in reductions
                if (r["component"], r["channel"]) in signals
            )
            if overflows:
                fig.add_annotation(
                    text=(f"Event budget exceeded: {overflows} curves"),
                    xref="paper",
                    yref="paper",
                    x=0,
                    y=1.08,
                    showarrow=False,
                    font=dict(size=11, color="#a04000"),
                )
            path = output / f"{trace.name}.html"
            fig.write_html(
                path,
                include_plotlyjs="plotly.min.js",
                config={"displaylogo": False, "responsive": True},
            )
            written.append(path)
        else:
            settings = dict(matplotlib.rcParamsDefault)
            settings.update(
                backend=matplotlib.get_backend(),
                **{"font.family": "DejaVu Sans", "font.size": 10},
            )
            with plt.rc_context(settings):
                figures = _matplotlib_figures(trace, curves)
                try:
                    for name, fig in figures.items():
                        fig.axes[0].set_xlim(
                            *axis_values(trace, np.array([start, end]))
                        )
                        safe_name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", name)
                        path = output / f"{trace.name}_{safe_name}.png"
                        fig.savefig(
                            path, dpi=150, metadata={"Software": "EnerSysLab"}
                        )
                        written.append(path)
                    if show:
                        plt.show()
                finally:
                    for fig in figures.values():
                        plt.close(fig)
    # Record the saved-run context and exact view, without consulting sources.
    (output / "plot_manifest.json").write_text(
        json.dumps(
            {
                "result_version": manifest.get("result_version", "legacy"),
                "time_reference": manifest.get("time_reference"),
                "display_time_reference": reference,
                "start_s": start,
                "end_s": end,
                "energy_balance": balances,
                "thermal_metrics": manifest.get("thermal_metrics", {}),
                "full_resolution": full_resolution,
                "relative_time": relative_time,
                "hover_policy": (
                    "single native observation; no nearest-time aggregation"
                ),
                "static_resolution": (
                    "Zoom retains samples; regenerate a narrower window "
                    "for more detail"
                ),
                "max_points": None
                if full_resolution
                else (
                    point_budget(end - start)
                    if max_points is None
                    else max_points
                ),
                "profile": profile,
                "components": components,
                "groups": groups,
                "channels": channels,
                "raw_channels": raw_channels,
                "aliases": aliases,
                "diagrams": [
                    {"name": d.name, "signals": d.signals} for d in diagrams
                ],
                "curves": [
                    r
                    for r in reductions
                    if any(
                        r["component"] == signal["component"]
                        and r["channel"] == signal["channel"]
                        for d in diagrams
                        for signal in d.signals
                    )
                ],
                "format": format,
                "renderer": renderer,
                "renderer_version": version,
                renderer + "_version": version,
                "sha256": {
                    p.name: _file_sha256(p)
                    for p in (
                        [
                            Path(directory) / "manifest.json",
                            Path(directory) / "energy_balance.json",
                            *[
                                Path(directory)
                                / t.metadata.get("file", f"{t.name}.csv")
                                for t in (traces or [])
                            ],
                        ]
                        if traces is not None
                        else []
                    )
                },
                "files": [p.name for p in written],
                "assets": ["plotly.min.js"] if format == "html" else [],
            },
            indent=2,
        )
        + "\n"
    )
    if format == "html" and show:
        import sys

        from enersyslab.browser import open_html

        for path in written:
            if not open_html(path):
                print(
                    "Warning: Could not open the desktop browser. "
                    f"HTML plots are saved in {output.resolve()}; "
                    "open them manually (keep plotly.min.js alongside).",
                    file=sys.stderr,
                )
                break
    return written
