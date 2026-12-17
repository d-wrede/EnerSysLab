"""Shared accepted-result consumers and temporary native recording.

The temporary journal is private process-owned data, never an input archive.
It records accepted observations without scheduling or changing physical work.
"""

import copy
import pickle
import tempfile
from array import array
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class ResultExport(BaseModel):
    """Independent export demand; empty selection means all native channels."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    profile: Literal["summary", "selected", "full"] = "full"
    max_points: int | None = Field(default=None, ge=2, le=50000)
    components: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)

    @field_validator("channels")
    @classmethod
    def channel_units(cls, values):
        from enersyslab.units import quantity

        return [quantity(v, display=True)[0] for v in values]

    @model_validator(mode="after")
    def selected_demand(self):
        if self.profile == "selected" and not (
            self.components or self.groups or self.channels
        ):
            raise ValueError(
                "Selected export requires components, groups or channels"
            )
        if self.max_points is not None and self.profile != "selected":
            raise ValueError("Reduced export requires the selected profile")
        return self


def _plain_observation(value):
    # Input observations may be float subclasses carrying source attributes.
    # Result records own SI numbers, not live provider objects.
    if isinstance(value, float):
        return float(value)
    if isinstance(value, dict):
        return {key: _plain_observation(v) for key, v in value.items()}
    if isinstance(value, (tuple, list)):
        return type(value)(_plain_observation(v) for v in value)
    return value


class AcceptedJournal:
    """Disk observations with constant row memory and compact offsets.

    Only install_sample appends. Reading returns detached records.
    Close releases scratch data.
    """

    def __init__(self):
        self._file = tempfile.TemporaryFile()  # noqa: SIM115
        self._offsets = array("Q")
        self._last = None
        self._end = 0

    def append(self, row):
        self.commit(self.stage(row))

    def stage(self, row):
        """Prepare private bytes before physical state installation."""
        self._file.seek(self._end)
        plain = _plain_observation(row)
        pickle.dump(plain, self._file, protocol=5)
        self._file.flush()
        return self._end, self._file.tell(), plain

    def commit(self, record):
        """Publish the prepared record using assignments only, without I/O."""
        position, self._end, self._last = record
        self._offsets.append(position)

    def __len__(self):
        return len(self._offsets)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        if index == len(self) - 1:
            return copy.deepcopy(self._last)
        self._file.seek(self._offsets[index])
        return pickle.load(self._file)

    def __iter__(self):
        # Independent positioning allows nested readers without shared cursors.
        for position in self._offsets:
            self._file.seek(position)
            yield pickle.load(self._file)

    def clear(self):
        self._file.seek(0)
        self._file.truncate()
        self._offsets = array("Q")
        self._last = None
        self._end = 0

    def close(self):
        self._file.close()


def selected_channels(identity, data, metadata, manifest, demand):
    """Use the P1 signal definitions for export and archive read selection."""
    from enersyslab.plot_definitions import signal_definition
    from enersyslab.results import signal_metadata

    if demand.components and identity not in demand.components:
        return []
    component = (
        manifest.get("plant", {})
        .get("components", {})
        .get(identity, {"model": metadata.get("model")})
    )
    specs = metadata.get("channels", {})
    return [
        key
        for key in data
        if key not in ("time_s", "dt_s")
        and (
            not demand.channels
            or key in demand.channels
            or f"{identity}.{key}" in demand.channels
        )
        and (
            not demand.groups
            or signal_definition(
                key, signal_metadata(key, specs.get(key)), component
            ).group
            in demand.groups
        )
    ]


@dataclass
class ResultBundle:
    """One native preparation shared by reporting, export, plots and replay.

    Native accounting precedes any consumer selection or P2 plot reduction.
    Restart holds final physical state independently of consumer selection.
    """

    manifest: dict
    balances: dict
    traces: dict
    restart: dict
    documents: dict

    def source(self, *, components=None, groups=None, channels=None):
        from enersyslab.result_source import Trace, TraceSource

        demand = ResultExport(
            profile="full",
            components=components or [],
            groups=groups or [],
            channels=channels or [],
        )

        def traces():
            for name, (times, steps, values, _) in self.traces.items():
                spec = self.manifest["results"][name]
                keys = selected_channels(
                    name, values, spec, self.manifest, demand
                )
                if keys:
                    yield Trace(
                        name,
                        {
                            "time_s": times,
                            "dt_s": steps,
                            **{k: values[k] for k in keys},
                        },
                        spec,
                    )

        return TraceSource(
            self.manifest,
            self.balances,
            traces(),
        )

    def export(self, directory, demand):
        from enersyslab.results import (
            write_manifest,
            write_restart_state,
            write_result_json,
            write_trace,
        )

        directory = check_export_directory(directory, demand)
        directory.mkdir(parents=True, exist_ok=True)
        manifest = copy.deepcopy(
            {
                k: v
                for k, v in self.manifest.items()
                if k not in ("thermal_metrics", "calendar_energy_report")
            }
        )
        manifest["result_export"] = demand.model_dump()
        if demand.max_points is not None:
            reference = manifest.setdefault("time_reference", {})
            reference["sampling"] = (
                "reduced endpoint observations; original accepted dt retained"
            )
            reference.pop("energy_differences", None)
        manifest["results"] = {}
        count = 0
        plan = []
        found = set()
        for name, (times, steps, data, _) in self.traces.items():
            if demand.profile == "summary":
                continue
            spec = copy.deepcopy(self.manifest["results"][name])
            keys = (
                list(data)
                if demand.profile == "full"
                else selected_channels(name, data, spec, self.manifest, demand)
            )
            if not keys:
                continue
            spec["channels"] = {key: spec["channels"][key] for key in keys}
            indices = slice(None)
            if demand.max_points is not None:
                indices = reduced_endpoints(
                    times, data, spec, keys, demand.max_points
                )
            manifest["results"][name] = spec
            found.update(keys)
            found.update(f"{name}.{k}" for k in keys)
            plan.append((spec["file"], times, steps, data, keys, indices))
            count += len(times[indices]) * len(keys)
        if demand.profile == "selected" and not manifest["results"]:
            raise ValueError("Export selection matches no available signals")
        if demand.profile == "selected" and set(demand.channels) - found:
            raise ValueError(
                "Export signals unavailable: "
                + ", ".join(sorted(set(demand.channels) - found))
            )
        for filename, times, steps, data, keys, indices in plan:
            write_trace(
                directory / filename,
                times[indices],
                steps[indices],
                keys,
                [data[k][indices] for k in keys],
            )
        manifest["exported_data_points"] = count
        for name, document in self.documents.items():
            write_result_json(directory / name, document)
        write_result_json(directory / "energy_balance.json", self.balances)
        if self.restart:
            write_restart_state(directory, self.restart)
        write_manifest(directory, manifest)


class PlotRequest(BaseModel):
    """Independent plot consumer, using P1/P2 selection and reduction."""

    model_config = ConfigDict(extra="forbid")
    profile: Literal["overview", "detailed", "debug"] = "overview"
    renderer: Literal["plotly", "matplotlib"] = "plotly"
    components: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    max_points: int | None = Field(default=None, ge=2, le=50000)


def apply_cli_requests(scenario, args):
    """Resolve explicit CLI fields over validated scenario defaults."""
    values = scenario.result_export.model_dump()
    for key in ("profile", "components", "groups", "channels", "max_points"):
        value = getattr(args, "export_" + key, None)
        if value is not None:
            values[key] = value
    if (
        getattr(args, "export_profile", None) in ("full", "summary")
        and getattr(args, "export_max_points", None) is None
    ):
        values["max_points"] = None
    scenario.result_export = ResultExport.model_validate(values)
    profile = getattr(args, "plots", None)
    renderer = getattr(args, "plot_renderer", None)
    if profile or renderer:
        request = scenario.result_plots
        if request is None and profile is None:
            raise ValueError(
                "--plot-renderer requires a configured plot request or --plots"
            )
        options = request.model_dump() if request is not None else {}
        if profile:
            options["profile"] = profile
        if renderer:
            options["renderer"] = renderer
        scenario.result_plots = PlotRequest.model_validate(options)


def render_requested(runtime, directory):
    request = runtime.config.scenario.result_plots
    if request is not None:
        from enersyslab.plotting import plot_run

        plot_run(
            None,
            output=Path(directory) / "plots",
            source=runtime.result_bundle.source(),
            **request.model_dump(),
        )


class ColumnRecords:
    """Transient compact columns for repeated native report passes.

    Decode each journal row once. Numeric columns avoid Python dictionaries and
    boxed numbers for each observation; the original journal remains on disk.
    """

    def __init__(self, journal):
        import numpy as np

        self.length = len(journal)

        def allocate(value):
            if isinstance(value, dict):
                return {k: allocate(v) for k, v in value.items()}
            sample = np.asarray(value)
            if sample.dtype.kind not in "biuf":
                return np.empty(self.length, dtype=object)
            # SI trace columns use doubles: an initial integer zero must not
            # truncate later fractional accepted observations.
            return np.empty((self.length, *sample.shape), dtype=np.float64)

        def install(columns, value, index):
            if isinstance(columns, dict):
                if columns.keys() != value.keys():
                    raise ValueError("Accepted observation schema changed")
                for key in columns:
                    install(columns[key], value[key], index)
            else:
                columns[index] = value

        self.columns = allocate(journal[0]) if self.length else {}
        for index, row in enumerate(journal):
            install(self.columns, row, index)

    def __len__(self):
        return self.length

    def __getitem__(self, index):
        if index < 0:
            index += self.length
        if not 0 <= index < self.length:
            raise IndexError(index)
        return _ColumnRow(self.columns, index)


class _ColumnRow(Mapping):
    """Read-only columns returning ordinary numeric scalars on access."""

    def __init__(self, columns, index):
        self.columns = columns
        self.index = index

    def __getitem__(self, key):
        import numpy as np

        value = self.columns[key]
        if isinstance(value, dict):
            return _ColumnRow(value, self.index)
        item = value[self.index]
        return item.item() if isinstance(item, np.generic) else item

    def __iter__(self):
        return iter(self.columns)

    def __len__(self):
        return len(self.columns)

    def keys(self):
        return self.columns.keys()

    def items(self):
        return ((k, self[k]) for k in self.columns)

    def get(self, key, default=None):
        return self[key] if key in self.columns else default

    def __contains__(self, key):
        return key in self.columns


def reduced_endpoints(times, data, spec, keys, budget):
    """Use P2 reduction for endpoint states, preserving interval semantics."""
    import numpy as np

    from enersyslab.plot_definitions import (
        native_extrema,
        plot_event_indices,
        signal_definition,
    )
    from enersyslab.plot_downsampling import coordinated_indices
    from enersyslab.result_source import Trace

    metadata = spec["channels"]
    unsupported = [
        k
        for k in keys
        if metadata[k]["kind"] in ("cumulative", "interval_mean")
        or metadata[k].get("timing") == "interval_end"
    ]
    if unsupported:
        raise ValueError(
            "Reduced CSV export supports endpoint states only; "
            "request native resolution for: " + ", ".join(unsupported)
        )
    definitions = {k: signal_definition(k, metadata[k], {}) for k in keys}
    trace = Trace("export", {"time_s": times, **data}, spec)
    indices = np.unique(
        np.r_[
            coordinated_indices(times, [data[k] for k in keys], budget),
            plot_event_indices(trace, definitions, keys),
        ]
    ).astype(int)
    spec.update(
        resolution="reduced_endpoint",
        native_count=len(times),
        retained_count=len(indices),
        reduction="P2 coordinated extrema, gaps and observed events",
        budget_exceeded=len(indices) > budget,
        native_extrema={
            k: native_extrema(data[k], metadata[k]["unit"]) for k in keys
        },
    )
    return indices


def check_export_directory(directory, demand):
    """Check before writing snapshots as well as native consumer files."""
    directory = Path(directory).resolve()
    if any((p / ".keep").exists() for p in (directory, *directory.parents)):
        raise ValueError("Protected result archive cannot be overwritten")
    if demand.profile != "full" and (directory / "manifest.json").exists():
        raise ValueError("Reduced export requires a fresh result directory")
    return directory


def summary_result(document):
    """Remove reference histories while preserving final state profiles."""
    if not isinstance(document, dict):
        return document
    history = {
        "intervals",
        "time_s",
        "dt_s",
        "upper_temperature_k",
        "lower_temperature_k",
    }
    return {
        k: summary_result(v)
        for k, v in document.items()
        if not (k in history and isinstance(v, list))
    }
