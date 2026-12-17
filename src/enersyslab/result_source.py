"""Renderer-independent native traces and compatible saved-result readers."""

import csv
import json
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Protocol

import numpy as np

from enersyslab.results import (
    RESULT_VERSION,
    channel_metadata,
    signal_metadata,
)
from enersyslab.units import convert_document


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


@dataclass
class Trace:
    name: str
    data: dict
    metadata: dict

    @property
    def times(self):
        return self.data["time_s"]


def _run_context(directory):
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
    return manifest, balances


def _native_selection(manifest, groups, channels):
    """Recognize requests that need no reconstructed legacy diagnostics."""
    if channels:
        available = set()
        for name, spec in manifest.get("results", {}).items():
            available.update(spec.get("channels", {}))
            available.update(f"{name}.{k}" for k in spec.get("channels", {}))
        return set(channels) <= available
    return bool(groups) and set(groups) <= {"storage_temperatures"}


def load_run(
    directory,
    *,
    components=None,
    groups=None,
    channels=None,
    profile=None,
    strict_selection=True,
    start_s=None,
    end_s=None,
):
    directory = Path(directory)
    manifest, balances = _run_context(directory)
    version = manifest.get("result_version")
    declared = manifest.get("results")
    entries = (
        declared.items()
        if declared is not None
        else (
            (p.stem, {"file": p.name}) for p in sorted(directory.glob("*.csv"))
        )
    )
    cached_path = directory / "thermal_metrics.json"
    cached = cached_path.exists()
    projected = cached or _native_selection(manifest, groups, channels)
    if cached:
        from enersyslab.results import read_result_json

        manifest["thermal_metrics"] = read_result_json(cached_path)
    traces = []
    found_channels = set()
    for name, metadata in entries:
        if components and name not in components:
            continue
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
            canonical = (
                list(convert_document(dict.fromkeys(columns), to_si=True))
                if version == "2.0"
                else columns
            )
            selected = canonical
            # Cached native reports make projection safe: diagnostics never
            # need to be reconstructed from a subset of exported channels.
            if projected and (groups or channels or profile):
                from enersyslab.plot_definitions import (
                    PROFILES,
                    signal_definition,
                )
                from enersyslab.result_processing import (
                    ResultExport,
                    selected_channels,
                )

                demand = ResultExport(
                    profile="selected",
                    groups=groups or [],
                    channels=channels or [],
                    components=[name],
                )
                keys = selected_channels(
                    name, canonical, metadata, manifest, demand
                )
                if profile and not channels:
                    component = (
                        manifest.get("plant", {})
                        .get("components", {})
                        .get(name, {})
                    )
                    keys = [
                        k
                        for k in keys
                        if PROFILES.index(
                            signal_definition(
                                k,
                                signal_metadata(
                                    k, metadata.get("channels", {}).get(k)
                                ),
                                component,
                            ).profile
                        )
                        <= PROFILES.index(profile)
                    ]
                if not keys:
                    continue
                selected = ["time_s", "dt_s", *keys]
            usecols = [canonical.index(c) for c in selected]
            can_window = all(
                signal_metadata(k, metadata.get("channels", {}).get(k))["kind"]
                != "cumulative"
                for k in selected
                if k not in ("time_s", "dt_s")
            )
            if (
                projected
                and can_window
                and (start_s is not None or end_s is not None)
            ):
                matrix, extrema = _read_window(
                    stream,
                    usecols,
                    start_s,
                    end_s,
                    reduced=metadata.get("resolution") == "reduced_endpoint",
                )
                metadata = dict(metadata, loaded_window=True)
                from enersyslab.plot_definitions import native_extrema

                native = convert_document(
                    {
                        columns[col]: extrema[:, i]
                        for i, col in enumerate(usecols)
                    },
                    to_si=version == "2.0",
                )
                metadata["native_extrema"] = {
                    k: native_extrema(
                        v,
                        signal_metadata(
                            k, metadata.get("channels", {}).get(k)
                        )["unit"],
                    )
                    for k, v in native.items()
                    if k not in ("time_s", "dt_s")
                }
            else:
                matrix = np.loadtxt(
                    stream, delimiter=",", usecols=usecols, ndmin=2
                )
            if matrix.shape[1] != len(selected):
                raise ValueError(f"Invalid columns in {path.name}")
            data = {
                columns[col]: matrix[:, i] for i, col in enumerate(usecols)
            }
        if version == "2.0":
            data = convert_document(data, to_si=True)
        found_channels.update(data)
        found_channels.update(f"{name}.{c}" for c in data)
        times, steps = data["time_s"], data["dt_s"]
        if (
            len(times) == 0
            or not np.all(np.isfinite(times))
            or not np.all(np.isfinite(steps))
            or any(np.any(np.isinf(v)) for v in data.values())
            or (
                not metadata.get("loaded_window")
                and (times[0] != 0 or steps[0] != 0)
            )
            or np.any(steps < 0)
            or np.any(steps[1:][np.diff(times) == 0] != 0)
            or np.any(np.diff(times) < 0)
            or (
                metadata.get("resolution") != "reduced_endpoint"
                and not np.allclose(
                    np.diff(times), steps[1:], rtol=1e-8, atol=1e-7
                )
            )
        ):
            raise ValueError(
                f"Invalid native accepted-step trace: {path.name}"
            )
        traces.append(Trace(name, data, metadata))
    if strict_selection and channels and set(channels) - found_channels:
        missing = ", ".join(sorted(set(channels) - found_channels))
        raise ValueError(
            f"Requested signals unavailable in this archive: {missing}"
        )
    if strict_selection and not traces:
        if manifest.get("result_export", {}).get("profile") == "summary":
            raise ValueError(
                "Summary archive contains no time series; "
                "generate plots during simulation"
            )
        raise ValueError("No saved result CSV files match the selection")
    from enersyslab.heat_origin import assign_routing

    for layout in manifest.get("plant", {}).get("assemblies", {}).values():
        if "buffer_charge_source" not in layout:
            continue
        for trace in traces:
            if trace.name == layout.get("storage"):
                assign_routing(trace.data, layout["buffer_charge_source"])
    plant = manifest.get("plant", {})
    if not projected and plant.get("media") and plant.get("components"):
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
    for trace in traces:
        component = plant.get("components", {}).get(trace.name, {})
        if component.get("kind") != "thermal_storage":
            continue
        for direction in ("charge", "discharge", "loss"):
            rate, energy = f"{direction}_power_w", f"{direction}_energy_j"
            if rate in trace.data and energy in trace.data:
                trace.metadata.setdefault("channels", {}).setdefault(
                    rate, channel_metadata(rate)
                ).update(
                    derived_from=energy,
                    derivation="native_interval_rate",
                    timing="interval_end",
                )
    return manifest, balances, traces


class ArchiveSource:
    """Project one saved component at a time before P1/P2 preparation."""

    def __init__(
        self,
        directory,
        *,
        components=None,
        groups=None,
        channels=None,
        profile=None,
        full_resolution=False,
        start_s=None,
        end_s=None,
    ):
        self.directory = Path(directory)
        self.manifest, self.balances = _run_context(self.directory)
        self.components = components
        self.groups = groups
        self.channels = channels
        self.profile = profile
        self.full_resolution = full_resolution
        self.start_s, self.end_s = start_s, end_s
        self.entries = self.manifest.get("results")
        if self.entries is None:
            self.entries = {p.stem: {} for p in self.directory.glob("*.csv")}
        if not self.entries:
            raise ValueError("Summary archive contains no saved time series")
        if components and set(components) - self.entries.keys():
            raise ValueError(
                "Requested components are unavailable in this archive"
            )
        self.manifest.setdefault(
            "duration_s", self.manifest.get("scenario", {}).get("duration_s")
        )
        self._prefetched = {}
        if not (
            self.directory / "thermal_metrics.json"
        ).exists() and not _native_selection(self.manifest, groups, channels):
            loaded, _, traces = load_run(self.directory)
            self.manifest.update(loaded)
            self._prefetched = {t.name: [t] for t in traces}
            self.manifest["duration_s"] = max(t.times[-1] for t in traces)
        if self.manifest["duration_s"] is None:
            # Very old manifests need one projected native time grid.
            _, _, traces = load_run(
                self.directory, components=[next(iter(self.entries))]
            )
            self.manifest["duration_s"] = traces[0].times[-1]
            self._prefetched[traces[0].name] = traces
        metrics = self.directory / "thermal_metrics.json"
        if metrics.exists():
            from enersyslab.results import read_result_json

            self.manifest["thermal_metrics"] = read_result_json(metrics)

    def iter_traces(self):
        found = set()
        for name in self.entries:
            if self.components and name not in self.components:
                continue
            traces = self._prefetched.pop(name, None)
            if traces is None:
                _, _, traces = load_run(
                    self.directory,
                    components=[name],
                    groups=self.groups,
                    channels=self.channels,
                    profile=self.profile,
                    strict_selection=False,
                    start_s=self.start_s,
                    end_s=self.end_s,
                )
            for trace in traces:
                if (
                    self.full_resolution
                    and trace.metadata.get("resolution") == "reduced_endpoint"
                ):
                    raise ValueError(
                        "Native resolution is unavailable "
                        "in this reduced archive"
                    )
                found.update(trace.data)
                found.update(f"{name}.{k}" for k in trace.data)
                yield trace
        if self.channels and set(self.channels) - found:
            raise ValueError(
                "Requested signals are unavailable in this archive: "
                + ", ".join(sorted(set(self.channels) - found))
            )


def interval_mean(times, energy):
    """Return exact native interval edges and energy-derived mean rates."""
    steps = np.diff(times)
    rates = np.full(len(steps), np.nan)
    np.divide(np.diff(energy), steps, out=rates, where=steps > 0)
    return times, rates


def _read_window(stream, usecols, start, end, *, reduced=False):
    """Scan bounded CSV blocks; retain a window, neighbours and native extrema.

    Scan the full selected grid for validity and full-coverage extrema. A plot
    window reduces retained RAM, never the scope of native accounting reports.
    """
    start = 0 if start is None else start
    end = float("inf") if end is None else end
    before = after = previous = None
    retained = []
    low = np.full(len(usecols), np.inf)
    high = np.full(len(usecols), -np.inf)
    while lines := list(islice(stream, 16384)):
        block = np.loadtxt(lines, delimiter=",", usecols=usecols, ndmin=2)
        time, dt = block[:, 0], block[:, 1]
        if previous is None:
            if time[0] != 0 or dt[0] != 0:
                raise ValueError("Invalid native trace origin")
            differences, steps = np.diff(time), dt[1:]
        else:
            differences, steps = np.diff(np.r_[previous, time]), dt
        if (
            not np.all(np.isfinite(time))
            or not np.all(np.isfinite(dt))
            or np.any(np.isinf(block))
            or np.any(dt < 0)
            or np.any(differences < 0)
            or np.any(steps[differences == 0] != 0)
            or (
                not reduced
                and not np.allclose(differences, steps, rtol=1e-8, atol=1e-7)
            )
        ):
            raise ValueError("Invalid native accepted-step trace")
        previous = time[-1]
        low = np.minimum(
            low, np.min(np.where(np.isnan(block), np.inf, block), axis=0)
        )
        high = np.maximum(
            high, np.max(np.where(np.isnan(block), -np.inf, block), axis=0)
        )
        left = np.searchsorted(time, start, side="left")
        right = np.searchsorted(time, end, side="right")
        if left:
            before = block[left - 1 : left].copy()
        if right > left:
            retained.append(block[left:right].copy())
        if after is None and right < len(block):
            after = block[right : right + 1].copy()
    pieces = (
        ([before] if before is not None else [])
        + retained
        + ([after] if after is not None else [])
    )
    if not pieces:
        raise ValueError("No native observations in the requested window")
    low[~np.isfinite(low)] = np.nan
    high[~np.isfinite(high)] = np.nan
    return np.concatenate(pieces), np.array([low, high])
