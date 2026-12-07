"""Render saved results without importing configuration, PathSim or TES-1D."""

import csv
import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from enersyslab.plot_downsampling import (
    point_budget,
    select_indices,
    validate_options,
    window_slice,
)
from enersyslab.plot_labels import channel_label
from enersyslab.results import RESULT_VERSION, channel_metadata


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
    if version is not None and version != RESULT_VERSION:
        raise ValueError(f"Unsupported result version: {version}")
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
    return manifest, balances, traces


def interval_mean(times, energy):
    """Return exact native interval edges and energy-derived mean rates."""
    steps = np.diff(times)
    rates = np.full(len(steps), np.nan)
    np.divide(np.diff(energy), steps, out=rates, where=steps > 0)
    return times, rates


def _display(values, unit):
    conversions = {
        "K": (1, -273.15, "°C"),
        "J": (1 / 3.6e9, 0, "MWh"),
        "J/m²": (1 / 3.6e6, 0, "kWh/m²"),
        "W": (1e-3, 0, "kW"),
    }
    factor, offset, label = conversions.get(unit, (1, 0, unit))
    return values * factor + offset, label


def build_figures(
    trace,
    *,
    start_s=None,
    end_s=None,
    max_points=None,
    full_resolution=False,
    reduction_log=None,
):
    """Crop first, then select native samples separately for each curve."""
    from matplotlib import pyplot as plt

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
                    "source_points": len(trace.times) - int(intervals),
                    "original_points": len(values),
                    "displayed_points": len(indices),
                    "original_edges": len(native_times) if intervals else None,
                    "displayed_edges": len(x) if intervals else None,
                }
            )
        return x / 3600, values[indices]

    specs = trace.metadata.get("channels", {})
    groups = {}
    energies = []
    for name, values in data.items():
        if name in ("time_s", "dt_s"):
            continue
        spec = specs.get(name, channel_metadata(name))
        kind, unit = spec["kind"], spec["unit"]
        group = "energies" if kind == "cumulative" else "signals"
        groups.setdefault((group, unit), []).append((name, values, kind))
        if kind == "cumulative":
            energies.append((name, values, unit))
    figures = {}
    for (group, unit), channels in groups.items():
        fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
        for name, values, kind in channels:
            converted, label = _display(values, unit)
            legend = channel_label(name)
            interval = kind == "interval_mean" or (
                kind == "discrete"
                and specs.get(name, {}).get("timing") == "interval_end"
            )
            x, y = reduced(
                name,
                converted[1:] if interval else converted,
                kind,
                intervals=interval,
            )
            if interval:
                ax.stairs(y, x, baseline=None, label=legend)
            elif kind == "discrete":
                ax.step(x, y, where="post", label=legend)
            else:
                ax.plot(x, y, marker=".", markersize=2, label=legend)
        ax.set_ylabel(label)
        ax.legend(fontsize="small", loc="upper left", bbox_to_anchor=(1, 1))
        key = group + "_" + unit.replace("/", "_per_").replace("²", "2")
        figures[key] = fig
    if energies and len(native_times) > 1:
        for energy_unit in sorted({e[2] for e in energies}):
            fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
            for name, energy, unit in energies:
                if unit != energy_unit:
                    continue
                _, rates = interval_mean(native_times, energy)
                edges, rates = reduced(
                    name + ":interval_mean",
                    rates,
                    "interval_mean",
                    intervals=True,
                )
                factor = 1e-3 if unit == "J" else 1
                ax.stairs(
                    rates * factor,
                    edges,
                    baseline=None,
                    label=channel_label(name, interval_mean=True),
                )
            ax.set_ylabel(
                "Interval mean power [kW]"
                if energy_unit == "J"
                else "Interval mean irradiance [W/m²]"
            )
            ax.legend(fontsize="small")
            figures["power" if energy_unit == "J" else "irradiance"] = fig
    fig, ax = plt.subplots(figsize=(10, 4), layout="constrained")
    x, y = reduced("dt_s", data["dt_s"])
    ax.plot(x, y, ".-", markersize=3)
    ax.set_ylabel("Accepted step size [s]")
    figures["steps"] = fig
    layers = trace.metadata.get("layers")
    if layers:
        layer_curves = [
            (channel, f"{height:g} m")
            for channel, height in zip(
                layers["channels"], layers["heights_m"], strict=True
            )
            if channel in trace.data
        ]
        legend_title = "Height above bottom"
    else:
        # Older TES-1D traces contain layer channels but no height metadata.
        # Preserve their exported indices rather than inventing geometry.
        indices = sorted(
            (int(match[1]), channel)
            for channel in trace.data
            if (match := re.fullmatch(r"layer_(\d+)_temperature_k", channel))
        )
        layer_curves = [(channel, f"Layer {i}") for i, channel in indices]
        legend_title = "Exported layer index"
    if layer_curves:
        fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
        colors = plt.get_cmap("coolwarm")
        for i, (channel, label) in enumerate(layer_curves):
            x, y = reduced(channel, data[channel] - 273.15)
            ax.plot(
                x,
                y,
                label=label,
                color=colors(1 - i / max(1, len(layer_curves) - 1)),
            )
        ax.set_ylabel("Layer temperature [°C]")
        ax.legend(
            title=legend_title,
            fontsize="small",
            ncols=2,
            loc="upper left",
            bbox_to_anchor=(1, 1),
        )
        figures["layers"] = fig
    for fig in figures.values():
        ax = fig.axes[0]
        ax.set_title(
            trace.name + " — " + trace.metadata.get("model", "saved run")
        )
        ax.set_xlabel("Time since run origin [h]")
        ax.grid(True, alpha=0.3)
    return figures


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
):
    import matplotlib

    if not show:
        matplotlib.use("Agg", force=True)
    from matplotlib import pyplot as plt

    validate_options(max_points, full_resolution)
    for bound in (start_s, end_s):
        if bound is not None and not math.isfinite(bound):
            raise ValueError("Time bounds must be finite")
    manifest, balances, traces = load_run(directory)
    output = Path(output) if output is not None else Path(directory) / "plots"
    duration = max(t.times[-1] for t in traces)
    start = 0 if start_s is None else start_s
    end = duration if end_s is None else end_s
    if not 0 <= start < end <= duration:
        raise ValueError(
            f"Time range must satisfy 0 <= start < end <= {duration}"
        )
    output.mkdir(parents=True, exist_ok=True)
    written = []
    reductions = []
    try:
        settings = dict(matplotlib.rcParamsDefault)
        settings.update(
            backend=matplotlib.get_backend(),
            **{"font.family": "DejaVu Sans", "font.size": 10},
        )
        with plt.rc_context(settings):
            for trace in traces:
                figures = build_figures(
                    trace,
                    start_s=start,
                    end_s=end,
                    max_points=max_points,
                    full_resolution=full_resolution,
                    reduction_log=reductions,
                )
                for name, fig in figures.items():
                    fig.axes[0].set_xlim(start / 3600, end / 3600)
                    path = output / f"{trace.name}_{name}.png"
                    fig.savefig(
                        path, dpi=150, metadata={"Software": "EnerSysLab"}
                    )
                    written.append(path)
                    if not show:
                        plt.close(fig)
            if show:
                plt.show()
    finally:
        plt.close("all")
    # Record the saved-run context and exact view, without consulting sources.
    (output / "plot_manifest.json").write_text(
        json.dumps(
            {
                "result_version": manifest.get("result_version", "legacy"),
                "time_reference": manifest.get("time_reference"),
                "start_s": start,
                "end_s": end,
                "energy_balance": balances,
                "full_resolution": full_resolution,
                "max_points": None
                if full_resolution
                else (
                    point_budget(end - start)
                    if max_points is None
                    else max_points
                ),
                "curves": reductions,
                "matplotlib_version": matplotlib.__version__,
                "sha256": {
                    p.name: _file_sha256(p)
                    for p in [
                        Path(directory) / "manifest.json",
                        Path(directory) / "energy_balance.json",
                        *[
                            Path(directory)
                            / t.metadata.get("file", f"{t.name}.csv")
                            for t in traces
                        ],
                    ]
                },
                "files": [p.name for p in written],
            },
            indent=2,
        )
        + "\n"
    )
    return written
