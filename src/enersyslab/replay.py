"""Conservative, portable saved-run replay; never starts a simulation."""

import base64
import gzip
import hashlib
import json
import math
import re
from importlib.resources import files
from pathlib import Path

import numpy as np

from enersyslab.result_source import load_run
from enersyslab.results import channel_metadata, ground_metadata
from enersyslab.solar import sun_vector
from enersyslab.weather import WeatherProvider

REPLAY_VERSION = "1.0"


def _sample(times, values, grid):
    # Event duplicates select the committed right-hand state. Never fill gaps.
    keep = np.r_[np.diff(times) > 0, True]
    return np.interp(grid, times[keep], values[keep])


def _numbers(values):
    return [float(v) if np.isfinite(v) else None for v in values]


def _forcing(manifest, grid, warnings):
    """Use optional original weather only if its saved checksum matches."""
    sources = manifest.get("sha256", manifest.get("hashes", {}))
    candidates = [p for p in sources if Path(p).name == "weather.csv"]
    if len(candidates) != 1 or not Path(candidates[0]).is_file():
        warnings.append("Globalstrahlung fehlt: Wolkendichte nicht verfügbar.")
        return None
    path = Path(candidates[0])
    if hashlib.sha256(path.read_bytes()).hexdigest() != sources[str(path)]:
        warnings.append("Wetter-Prüfsumme abweichend: Wolkendichte fehlt.")
        return None
    weather = WeatherProvider.from_csv(path)
    if grid[-1] > weather.duration_s:
        warnings.append("Wetter deckt den Lauf nicht ab: Wolkendichte fehlt.")
        return None
    indices = np.minimum((grid / 3600).astype(int), len(weather.hours) - 1)
    ghi = np.array(
        [
            h.direct_horizontal_w_per_m2 + h.diffuse_horizontal_w_per_m2
            for h in weather.hours
        ]
    )
    return dict(
        ghi_w_per_m2=_numbers(ghi[indices]),
        sha256=sources[str(path)],
        policy="hourly interval means held constant; verified source hash",
    )


def _routing_metrics(directory, storage, grid, buffer_source=None):
    """Keep both fields, direct delivery and storage exchanges distinct."""
    sources = {
        "solar_energy_j": (
            "existing_direct",
            "new_direct",
            "existing_charge",
            "new_charge",
        ),
        "boiler_energy_j": ("pellet",),
        "delivered_energy_j": ("delivered",),
        "unmet_energy_j": ("unmet",),
        "ptes_charge_energy_j": ("new_charge",),
        "ptes_discharge_energy_j": ("ptes_discharge",),
        "buffer_charge_energy_j": ("existing_charge",),
        "buffer_discharge_energy_j": ("buffer_discharge",),
        "direct_solar_energy_j": ("existing_direct", "new_direct"),
    }
    if "routing_pellet_charge_energy_j" in storage.data:
        sources["solar_energy_j"] = ("new_direct", "new_charge")
        sources["solar_network_energy_j"] = ("solar_network",)
        sources["pellet_network_energy_j"] = ("pellet_network",)
        if buffer_source == "pellet":
            sources["solar_network_energy_j"] = (
                "new_direct",
                "ptes_discharge",
            )
            sources["pellet_network_energy_j"] = (
                "pellet_direct",
                "buffer_discharge",
            )
    summary_path = Path(directory) / "routing_summary.json"
    summary = (
        json.loads(summary_path.read_text()) if summary_path.exists() else {}
    )
    metrics = {}
    for target, names in sources.items():
        native = np.zeros(len(storage.times))
        channel_names = [f"routing_{name}_energy_j" for name in names]
        for name, channel in zip(names, channel_names, strict=True):
            if channel not in storage.data:
                raise ValueError(f"Missing routing energy: {channel}")
            values = storage.data[channel]
            if name in summary and not np.isclose(
                values[-1], summary[name] * 3.6e9, rtol=1e-10, atol=1e-3
            ):
                raise ValueError(f"Routing summary mismatch: {channel}")
            native += values
        energy = _sample(storage.times, native, grid)
        rates = np.diff(energy) / np.diff(grid)
        metrics[target] = dict(
            unit="J",
            kind="cumulative",
            values=_numbers(energy),
            sources=channel_names,
        )
        metrics[target + ":mean"] = dict(
            unit="W",
            kind="interval_mean",
            timing="interval_start",
            values=_numbers(np.r_[rates, rates[-1]]),
            derived_from=target,
        )
    # Use the shared validated plant assignment, including initial stored heat.
    from enersyslab.heat_origin import assigned_network

    pellet_channel = (
        "routing_pellet_direct_energy_j"
        if buffer_source == "pellet"
        else "routing_pellet_energy_j"
    )
    assigned = None
    if pellet_channel in storage.data:
        assigned = assigned_network(
            np.asarray(
                metrics["direct_solar_energy_j"]["values"], dtype=float
            ),
            np.asarray(
                metrics["ptes_discharge_energy_j"]["values"], dtype=float
            ),
            _sample(storage.times, storage.data[pellet_channel], grid),
            np.asarray(
                metrics["buffer_discharge_energy_j"]["values"], dtype=float
            ),
            buffer_source,
        )
    if assigned is not None:
        solar = assigned["solar_network"]
        demand = np.asarray(
            metrics["delivered_energy_j"]["values"], dtype=float
        )
        demand += np.asarray(metrics["unmet_energy_j"]["values"], dtype=float)
        solar = solar - solar[0]
        demand = demand - demand[0]
        coverage = np.full(len(grid), np.nan)
        valid = np.isfinite(solar) & np.isfinite(demand) & (demand > 0)
        valid &= (solar >= 0) & (solar <= demand + 1e-3)
        np.divide(solar, demand, out=coverage, where=valid)
        metrics["solar_coverage_fraction"] = dict(
            unit="1",
            kind="continuous",
            values=_numbers(coverage),
            sources=[
                "direct_solar_energy_j",
                "ptes_discharge_energy_j",
                *(
                    ["buffer_discharge_energy_j"]
                    if buffer_source == "solar"
                    else []
                ),
                "delivered_energy_j",
                "unmet_energy_j",
            ],
        )
    return metrics


def build_replay(
    directory, *, step_s=900, latitude=49.12812418, longitude=10.20565679
):
    """Resample cumulative integrals first, then difference playback bins.

    Rates describe [time[i], time[i+1]); final rate repeats the final bin.
    Endpoint totals retain full precision and are checked against the balance.
    """
    if not math.isfinite(step_s) or step_s <= 0:
        raise ValueError("Replay step must be positive and finite")
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Invalid replay location")
    manifest, balance, traces = load_run(directory)
    plant = manifest.get("plant", {})
    components = plant.get("components", {})
    modular_roles = manifest.get("modular_roles", {})
    if len(modular_roles) > 1:
        raise ValueError("Fixed replay layout requires one routed assembly")
    saved_roles = next(iter(modular_roles.values()), None)
    routing = (
        "direct_buffer_ptes" if saved_roles else plant.get("solar_routing")
    )
    stores = [
        t
        for t in traces
        if "solar_energy_j" in t.data
        and "stored_energy_j" in t.data
        and (
            routing != "direct_buffer_ptes"
            or t.name == (saved_roles["storage"] if saved_roles else "ptes")
        )
    ]
    if len(stores) != 1 or routing not in (None, "direct_buffer_ptes"):
        raise ValueError("Unsupported Tempelhof replay storage/routing")
    storage = stores[0]
    end = float(storage.times[-1])
    if end <= 0 or any(t.times[-1] != end for t in traces):
        raise ValueError("Replay traces require matching positive coverage")
    if end / step_s > 200_000:
        raise ValueError("Replay grid exceeds 200000 intervals")
    offset = manifest.get("time_reference", {}).get("source_time_offset_s", 0)
    # Retain source-hour boundaries even with a non-divisor step or offset.
    grid = np.unique(
        np.r_[
            np.arange(0, end, step_s),
            np.arange(3600 - offset % 3600, end, 3600),
            end,
        ]
    )
    # Preserve native switching edges: a coarse replay bin must not move or
    # erase a discrete command/mode transition. Energy bins still integrate
    # the cumulative native curves on the resulting irregular grid.
    edges = [grid]
    for trace in traces:
        specs = trace.metadata.get("channels", {})
        for name, values in trace.data.items():
            spec = specs.get(name, channel_metadata(name))
            if spec["kind"] != "discrete":
                continue
            changed = (values[1:] != values[:-1]) & ~(
                np.isnan(values[1:]) & np.isnan(values[:-1])
            )
            changes = np.flatnonzero(changed) + 1
            if spec.get("timing") == "interval_end":
                changes -= 1
            edges.append(trace.times[changes])
    grid = np.unique(np.concatenate(edges))
    warnings = []
    exported = {}
    for trace in traces:
        channels = {}
        specs = trace.metadata.get("channels", {})
        for name, values in trace.data.items():
            if name in ("time_s", "dt_s"):
                continue
            spec = specs.get(name, channel_metadata(name)).copy()
            kind = spec["kind"]
            if name == "collector_efficiency_fraction" and all(
                k in trace.data
                for k in ("collector_energy_j", "irradiation_energy_j")
            ):
                energy = np.diff(
                    _sample(
                        trace.times, trace.data["collector_energy_j"], grid
                    )
                )
                irradiation = np.diff(
                    _sample(
                        trace.times, trace.data["irradiation_energy_j"], grid
                    )
                )
                ratios = np.full(len(energy), np.nan)
                np.divide(
                    energy, irradiation, out=ratios, where=irradiation > 0
                )
                sampled = np.r_[ratios, ratios[-1]]
                spec.update(kind="interval_mean", timing="interval_start")
            elif kind == "discrete":
                indices = np.searchsorted(trace.times, grid, side="right")
                if spec.get("timing") == "interval_end":
                    # At an edge, use the next interval's held command.
                    spec["timing"] = "interval_start"
                else:
                    indices -= 1
                sampled = values[np.clip(indices, 0, len(values) - 1)]
            elif kind == "interval_mean":
                # Preserve local gaps without poisoning every later bin.
                steps = np.diff(trace.times)
                valid = np.isfinite(values[1:])
                increments = np.where(valid, values[1:], 0) * steps
                integral = np.r_[0, np.cumsum(increments)]
                missing = np.r_[0, np.cumsum(np.where(valid, 0, steps))]
                sampled_integral = _sample(trace.times, integral, grid)
                rates = np.diff(sampled_integral) / np.diff(grid)
                gaps = np.diff(_sample(trace.times, missing, grid)) > 0
                rates[gaps] = np.nan
                sampled = np.r_[rates, rates[-1]]
                spec["timing"] = "interval_start"
            else:
                sampled = _sample(trace.times, values, grid)
            channels[name] = dict(**spec, values=_numbers(sampled))
            if kind == "cumulative" and name.endswith(
                ("_energy_j", "_energy_j_per_m2")
            ):
                rates = np.diff(sampled) / np.diff(grid)
                channels[name + ":mean"] = dict(
                    unit="W/m²" if name.endswith("_per_m2") else "W",
                    kind="interval_mean",
                    timing="interval_start",
                    values=_numbers(np.r_[rates, rates[-1]]),
                    derived_from=name,
                )
            expected = balance.get(trace.name, {}).get(name)
            if (
                expected is not None
                and name.endswith("_energy_j")
                and not np.isclose(
                    sampled[-1], expected, rtol=1e-10, atol=1e-3
                )
            ):
                raise ValueError(f"Balance mismatch: {trace.name}.{name}")
        layers = trace.metadata.get("layers", {})
        names = layers.get("channels") or sorted(
            [
                c
                for c in channels
                if re.fullmatch(r"layer_\d+_temperature_k", c)
            ],
            key=lambda c: int(c.split("_")[1]),
        )
        # The analytical mixed adapter publishes a single temperature alias,
        # not a physical layer profile. Keep the saved channel but draw one
        # uniform mixed buffer rather than suggesting stratification.
        if (
            trace.name != storage.name
            and components.get(trace.name, {}).get("model")
            == "mixed_water_tank"
        ):
            names = []
        heights = layers.get("heights_m")
        if heights:
            names = [
                c
                for _, c in sorted(
                    zip(heights, names, strict=True), reverse=True
                )
            ]
        exported[trace.name] = dict(
            model=trace.metadata.get("model"),
            channels=channels,
            layers=names,
            layer_metadata=layers,
            layer_thicknesses_m=[
                dict(
                    zip(
                        layers.get("channels", names),
                        layers["thicknesses_m"],
                        strict=True,
                    )
                )[c]
                for c in names
            ]
            if layers.get("thicknesses_m") and names
            else None,
            ground=trace.metadata.get("ground")
            or ground_metadata(
                components.get(trace.name, {}).get("parameters", {}), channels
            ),
        )
    required = (
        "solar_energy_j",
        "boiler_energy_j",
        "delivered_energy_j",
        "unmet_energy_j",
        "stored_energy_j",
    )
    if not all(c in exported[storage.name]["channels"] for c in required):
        raise ValueError("Missing required cumulative heat channels")
    ground = exported[storage.name]["ground"]
    if ground is None:
        warnings.append("Bodentemperaturen nicht gespeichert.")
    elif any(
        c is None
        for active, row in zip(
            ground["active_chains"], ground["channels"], strict=True
        )
        if active
        for c in row
    ):
        warnings.append(
            "Dieser ältere Lauf enthält kein vollständiges Bodenprofil. "
            "Fehlende Erdzellen bleiben schraffiert; für vollständige Werte "
            "die Simulation mit dem erweiterten Ergebnisexport neu ausführen."
        )
    calendar_grid = grid + offset
    forcing = _forcing(manifest, calendar_grid, warnings)
    sun = np.array([sun_vector(t, latitude, longitude) for t in calendar_grid])
    # Haurwitz reference evaluated at the same hourly midpoints as GHI.
    effective = np.minimum(calendar_grid, np.nextafter(end + offset, 0))
    midpoint = np.floor(effective / 3600) * 3600 + 1800
    up = np.array([sun_vector(t, latitude, longitude)[2] for t in midpoint])
    clear = 1098 * np.maximum(up, 0) * np.exp(-0.059 / np.maximum(up, 1e-6))
    roles = dict(saved_roles) if saved_roles else {"storage": storage.name}
    for role, kind in (
        ("solar", "solar_thermal"),
        ("boiler", "heat_generator"),
        ("load", "thermal_load"),
    ):
        if saved_roles:
            continue
        matches = [c for c, spec in components.items() if spec["kind"] == kind]
        aggregate_boilers = (
            role == "boiler" and routing == "direct_buffer_ptes"
        )
        if not matches or (
            role != "solar" and not aggregate_boilers and len(matches) != 1
        ):
            raise ValueError(f"Unsupported Tempelhof layout role: {kind}")
        roles[role] = matches[0]
        if role == "solar":
            roles["solar_fields"] = matches
        if role == "boiler":
            roles["boilers"] = matches
            if len(matches) > 1:
                # The shared symbol's outlet belongs to the final series unit.
                outlets = [
                    c
                    for c in matches
                    if any(
                        edge["from"] == f"{c}.outlet"
                        and components[edge["to"].split(".")[0]]["kind"]
                        == "thermal_load"
                        for edge in plant.get("connections", [])
                    )
                ]
                if len(outlets) != 1:
                    raise ValueError("Unsupported Tempelhof boiler outlet")
                roles["boiler"] = outlets[0]
    if len(roles["solar_fields"]) > 1 and routing != "direct_buffer_ptes":
        raise ValueError(
            "Multiple solar fields require saved routing integrals"
        )
    buffers = [
        c
        for c, spec in components.items()
        if spec["kind"] == "thermal_storage" and c != storage.name
    ]
    if len(buffers) > 1:
        raise ValueError("Tempelhof layout supports at most one buffer")
    buffer = None
    if buffers:
        name = buffers[0]
        roles["buffer"] = name
        component = components[name]
        volume = component["parameters"]["volume_m3"]
        medium = plant.get("media", {}).get(component.get("medium"), {})
        density = medium.get("density_kg_per_m3")
        cp = medium.get("specific_heat_j_per_kg_k")
        buffer = dict(
            component_id=name,
            charge_source="pellet"
            if "routing_pellet_charge_energy_j" in storage.data
            else "solar",
            volume_m3=volume,
            capacity_j_per_k=volume * density * cp
            if density is not None and cp is not None
            else None,
        )
    layout = next(
        (
            a
            for a in plant.get("assemblies", {}).values()
            if a.get("storage") == storage.name
        ),
        {},
    )
    metrics = (
        _routing_metrics(
            directory, storage, grid, layout.get("buffer_charge_source")
        )
        if routing
        else {}
    )
    return dict(
        replay_version=REPLAY_VERSION,
        title=Path(directory).name,
        time_s=_numbers(calendar_grid),
        time_reference=manifest.get("time_reference"),
        calendar="2015 non-leap display calendar, fixed MEZ, no DST",
        location=dict(
            latitude_deg=latitude,
            longitude_deg=longitude,
            source="Tempelhof layout default or CLI override",
        ),
        inventory_reference_deg_c=0,
        routing=routing,
        buffer=buffer,
        metrics=metrics,
        thermal_metric_references={
            k: v.get("references", {})
            for k, v in manifest.get("thermal_metrics", {})
            .get("components", {})
            .items()
        },
        thermal_metric_display=manifest.get("scenario", {}).get(
            "thermal_metric_display", {}
        ),
        roles=roles,
        graph=dict(
            components=components,
            ports=sorted(
                {
                    connection[side]
                    for connection in plant.get("connections", [])
                    for side in ("from", "to")
                }
            ),
            connections=plant.get("connections", []),
        ),
        traces=exported,
        energy_balance=balance,
        weather=forcing,
        sun=dict(
            east=_numbers(sun[:, 0]),
            north=_numbers(sun[:, 1]),
            up=_numbers(sun[:, 2]),
            clear_ghi_w_per_m2=_numbers(clear),
            reference="Haurwitz horizontal reference; hourly midpoint",
        ),
        warnings=warnings,
        assumptions=manifest.get("assumptions", []),
    )


def export_replay(directory, *, output=None, data_only=False, **options):
    data = build_replay(directory, **options)
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False)
    destination = (
        Path(output)
        if output
        else Path(directory) / ("replay.json" if data_only else "replay.html")
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if data_only:
        destination.write_text(payload, encoding="utf-8")
    else:
        script = (
            files("enersyslab")
            .joinpath("viewer_assets/replay.js")
            .read_text(encoding="utf-8")
        )
        # Compressed base64 cannot terminate its HTML script element.
        payload = base64.b64encode(
            gzip.compress(payload.encode("utf-8"), mtime=0)
        ).decode("ascii")
        script = script.replace("</script", "<\\/script")
        destination.write_text(
            '<!doctype html><html lang="de"><meta charset="utf-8">'
            '<meta name="viewport" '
            'content="width=device-width,initial-scale=1">'
            "<title>EnerSysLab · PTES-Jahresfilm</title>"
            '<div id="root"></div><script id="replay-data" '
            'type="application/octet-stream" data-encoding="gzip-base64">'
            f"{payload}</script><script>{script}"
            "</script></html>",
            encoding="utf-8",
        )
    return destination
