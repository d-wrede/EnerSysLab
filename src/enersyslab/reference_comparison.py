"""Offline comparisons with explicit signal mappings and balance boundaries."""

import calendar
import csv
import hashlib
import math
from bisect import bisect_right
from pathlib import Path

import yaml

from enersyslab.results import iter_trace, read_result_json

# Stable comparison vocabulary; reference keys are independent of result names.
METRICS = {
    "network_demand_mwh": ("Heat demand", "MWh", "demand_mwh"),
    "delivered_heat_mwh": ("Delivered heat", "MWh", "delivered_mwh"),
    "unmet_heat_mwh": ("Unmet heat", "MWh", "unmet_mwh"),
    "collector_field_yield_mwh": ("Collector before pipes", "MWh", None),
    "collector_existing_mwh": ("Existing collector", "MWh", None),
    "collector_new_mwh": ("New collector", "MWh", None),
    "specific_gross_collector_yield_kwh_per_m2": (
        "Specific gross collector yield",
        "kWh/m²",
        None,
    ),
    "solar_heat_after_pipes_mwh": ("Solar after pipes", "MWh", "solar_mwh"),
    "solar_pipe_losses_mwh": ("Solar pipe losses", "MWh", None),
    "ptes_losses_mwh": ("PTES losses", "MWh", None),
    "buffer_losses_mwh": ("Buffer losses", "MWh", None),
    "storage_and_connection_losses_mwh": (
        "Storage and connection losses",
        "MWh",
        None,
    ),
    "storage_inventory_change_mwh": (
        "Combined storage inventory change",
        "MWh",
        "stored_energy_change_mwh",
    ),
    "solar_heat_to_network_mwh": ("Solar heat in network", "MWh", None),
    "solar_inventory_change_mwh": (
        "Solar-origin storage inventory change",
        "MWh",
        None,
    ),
    "pellet_heat_mwh": ("Pellet heat in network", "MWh", None),
    "pellet_generation_mwh": ("Pellet heat generation", "MWh", None),
    "pellet_fuel_mwh": ("Pellet fuel energy", "MWh", None),
    "solar_demand_coverage_percent": ("Solar / demand", "%", None),
    "solar_delivered_share_percent": ("Solar / delivered heat", "%", None),
    "solar_net_yield_mwh": (
        "Solar net yield before inventory change (diagnostic)",
        "MWh",
        None,
    ),
    "specific_solar_heat_to_network_kwh_per_m2": (
        "Specific solar network heat",
        "kWh/m²",
        None,
    ),
}
SOURCE_METRICS = {
    "solar_heat_to_network_mwh",
    "pellet_heat_mwh",
    "solar_net_yield_mwh",
    "solar_inventory_change_mwh",
}
YEAR_S = 365 * 86400
EDGES = [0]
for _month in range(1, 13):
    EDGES.append(EDGES[-1] + calendar.monthrange(2001, _month)[1] * 86400)


def _safe_file(directory, name):
    if Path(name).name != name:
        raise ValueError("Mapped files must be inside the saved run")
    return directory / name


def _finite(value):
    return value is not None and math.isfinite(value)


def comparison_row(
    key,
    label,
    unit,
    reference,
    simulation,
    period,
    note="",
    *,
    comparable=True,
):
    """Keep zero-reference ratios undefined and percentage points explicit."""
    reference = reference if _finite(reference) else None
    simulation = simulation if _finite(simulation) else None
    delta = (
        simulation - reference
        if comparable and reference is not None and simulation is not None
        else None
    )
    return dict(
        period=period,
        metric=key,
        label=label,
        unit=unit,
        reference=reference,
        simulation=simulation,
        absolute_deviation=delta,
        relative_deviation_percent=(
            100 * delta / abs(reference)
            if delta is not None and reference != 0
            else None
        ),
        percentage_points=delta if unit == "%" else None,
        note=note,
    )


def _trace_totals(path, specs, offset):
    """One streaming pass per file; retain only 13 scalar bins per signal."""
    totals = {key: [0.0] * 13 for key in specs}
    durations = {key: [0.0] * 13 for key in specs}
    valid = dict.fromkeys(specs, True)
    observed = {key: [False] * 13 for key in specs}
    previous, first = None, None
    channels = {
        "time_s",
        "dt_s",
        *(spec["channel"] for spec in specs.values()),
    }
    for row in iter_trace(path, channels=channels):
        time = row.get("time_s", math.nan)
        step = row.get("dt_s", math.nan)
        if not math.isfinite(time) or not math.isfinite(step) or step < 0:
            raise ValueError(f"Invalid accepted time/step in {path.name}")
        if first is None:
            first = time
            if time != 0 or step != 0:
                raise ValueError(f"Missing initial state in {path.name}")
        if previous is not None:
            start, end = previous["time_s"], time
            if end <= start or not math.isclose(
                end - start, step, rel_tol=1e-8, abs_tol=1e-7
            ):
                raise ValueError(f"Invalid accepted interval in {path.name}")
            overlaps = [(0, end - start)] + [
                (
                    m,
                    max(
                        0,
                        min(end + offset, EDGES[m])
                        - max(start + offset, EDGES[m - 1]),
                    ),
                )
                for m in range(
                    max(1, bisect_right(EDGES, start + offset)),
                    min(13, bisect_right(EDGES, end + offset) + 1),
                )
            ]
            for key, spec in specs.items():
                channel = spec["channel"]
                a, b = previous.get(channel), row.get(channel)
                kind = spec.get("kind", "cumulative")
                needs_initial = kind not in (
                    "interval_mean",
                    "observation",
                ) or (
                    kind == "observation"
                    and spec.get("stat")
                    in ("start", "min", "max", "time_mean")
                )
                if not _finite(b) or (needs_initial and not _finite(a)):
                    valid[key] = False
                    continue
                if kind in ("cumulative", "inventory"):
                    amount = (b - a) / 3.6e9
                elif kind == "interval_mean":
                    amount = b * (end - start) / 3.6e9
                elif kind == "observation":
                    stat = spec.get("stat", "end")
                    shift = 273.15 if spec.get("unit") == "°C" else 0
                    scale = 3.6e9 if spec.get("unit") == "MWh" else 1
                    a = (a - shift) / scale if _finite(a) else b
                    b = (b - shift) / scale
                    amount = 0
                else:
                    raise ValueError(f"Unsupported signal kind: {kind}")
                for period, overlap in overlaps:
                    if overlap <= 0 or (kind == "observation" and period):
                        continue
                    if kind != "observation":
                        totals[key][period] += amount * overlap / (end - start)
                    elif stat in ("start", "end", "min", "max"):
                        # Native extrema; endpoints only for the annual scope.
                        v = {
                            "start": a,
                            "min": min(a, b),
                            "max": max(a, b),
                        }.get(stat, b)
                        old = totals[key][period]
                        if not observed[key][period] or stat == "end":
                            totals[key][period] = v
                        elif stat == "min":
                            totals[key][period] = min(old, a, b)
                        elif stat == "max":
                            totals[key][period] = max(old, a, b)
                    elif stat in ("time_mean", "interval_time_mean"):
                        mean = (
                            b if stat == "interval_time_mean" else (a + b) / 2
                        )
                        totals[key][period] += mean * overlap
                        durations[key][period] += overlap
                    elif stat in ("hours_below", "hours_above"):
                        threshold = spec["threshold"]
                        active = (
                            b < threshold
                            if stat == "hours_below"
                            else b > threshold
                        )
                        totals[key][period] += overlap / 3600 if active else 0
                    else:
                        raise ValueError(
                            f"Unsupported observation stat: {stat}"
                        )
                    observed[key][period] = True
        previous = row
    for key, spec in specs.items():
        for period in range(13):
            if not valid[key] or not observed[key][period]:
                totals[key][period] = None
            elif spec.get("stat") in ("time_mean", "interval_time_mean"):
                totals[key][period] /= durations[key][period]
    return totals, (first, previous["time_s"] if previous else None)


def _validate_documents(reference, mapping):
    """Reject ambiguous units and malformed comparison inputs early."""
    if mapping and mapping.get("schema_version") != 1:
        raise ValueError("Unsupported mapping schema_version")
    if mapping.get("collector_layout", "combined") not in (
        "combined",
        "separate",
    ):
        raise ValueError("collector_layout must be combined or separate")
    definitions = mapping.get("metrics", {})
    for key, spec in definitions.items():
        if not isinstance(spec, dict):
            raise ValueError(f"Invalid metric mapping: {key}")

    def metric_unit(key):
        return definitions.get(key, {}).get(
            "unit", METRICS.get(key, (None, "MWh", None))[1]
        )

    monthly = reference.get("monthly", {})
    months = monthly.get("months", [])
    if len(set(months)) != len(months) or any(
        m not in range(1, 13) for m in months
    ):
        raise ValueError("Invalid reference months")
    for key, value in monthly.items():
        if (
            isinstance(value, list)
            and key != "months"
            and len(value) != len(months)
        ):
            raise ValueError(f"Reference month count differs for {key}")
    for key, spec in definitions.items():
        attribution = spec.get("source_attribution")
        if attribution is not None and not isinstance(attribution, str):
            raise ValueError(
                "source_attribution must describe the source balance"
            )
        if (
            key in METRICS
            and spec.get("unit", METRICS[key][1]) != METRICS[key][1]
        ):
            raise ValueError(f"Incompatible comparison unit for {key}")
        for source in spec.get("traces", []):
            if (
                not isinstance(source, dict)
                or not {"file", "channel"} <= source.keys()
            ):
                raise ValueError(f"Invalid trace mapping: {key}")
            kind = source.get("kind", "cumulative")
            suffix = {
                "cumulative": "_energy_j",
                "inventory": "_energy_j",
                "interval_mean": "_w",
            }.get(kind)
            if suffix and not source["channel"].endswith(suffix):
                raise ValueError(f"Expected SI {kind} channel for {key}")
            if kind not in (
                "cumulative",
                "inventory",
                "interval_mean",
                "observation",
            ):
                raise ValueError(f"Unsupported signal kind: {kind}")
            if kind != "observation" and spec.get("unit", "MWh") != "MWh":
                raise ValueError("Energy trace comparisons must use MWh")
            if not _finite(source.get("factor", 1)):
                raise ValueError("Trace factor must be finite")
        for operand, factor in spec.get("sum", {}).items():
            if metric_unit(key) != metric_unit(operand):
                raise ValueError(f"Incompatible sum units for {key}")
            if not _finite(factor):
                raise ValueError("Metric factor must be finite")


def load_comparison(directory, reference_path, mapping_path=None):
    """Prefer calendar reports; never infer source identity from discharge."""
    directory, reference_path = Path(directory), Path(reference_path)
    if not directory.is_dir():
        raise ValueError("Saved run directory does not exist")
    reference = yaml.safe_load(reference_path.read_text(encoding="utf-8"))
    if not isinstance(reference, dict) or reference.get("schema_version") != 1:
        raise ValueError("Unsupported reference schema_version")
    if mapping_path is None:
        candidate = reference_path.with_name(
            reference_path.stem + "_mapping.yaml"
        )
        mapping_path = candidate if candidate.exists() else None
    mapping = (
        yaml.safe_load(Path(mapping_path).read_text(encoding="utf-8"))
        if mapping_path
        else {}
    )
    if not isinstance(mapping, dict):
        raise ValueError("Mapping must be a YAML object")
    _validate_documents(reference, mapping)
    definitions = mapping.get("metrics", {})
    report_name = mapping.get("calendar_report", "calendar_energy_report.json")
    report_path = _safe_file(directory, report_name)
    report = read_result_json(report_path) if report_path.exists() else {}
    periods = [report.get("annual", {})] + [
        next((m for m in report.get("months", []) if m["month"] == month), {})
        for month in range(1, 13)
    ]
    annual = periods[0]
    incompatible = mapping.get("incompatible_report_keys", [])
    if not isinstance(incompatible, list) or not all(
        isinstance(key, str) for key in incompatible
    ):
        raise ValueError("incompatible_report_keys must list report channels")
    if any(key in annual for key in incompatible):
        raise ValueError(
            "Mapping is incompatible with saved exchange boundaries; "
            "select a reviewed --mapping"
        )
    warnings = [
        "Reference annual table and digitized monthly bars are independent; "
        "no rescaling or balance correction is applied.",
        "Solar net yield is a diagnostic before inventory change, "
        "not a settled solar coverage fraction.",
        "Reference temperatures are graphical landmarks only; "
        "no reference trajectories are synthesized.",
        "Digitized reference reading uncertainty per segment: "
        + str(
            reference.get("monthly", {}).get(
                "estimated_reading_uncertainty_mwh_per_segment", "unknown"
            )
        )
        + " MWh; reading estimates, not statistical confidence limits.",
        "Reference monthly simulation year: "
        + str(reference.get("monthly", {}).get("simulation_year", "unknown")),
        "Saved source attribution: "
        + report.get("source_attribution", "unavailable"),
        "Saved inventory scope: "
        + report.get("inventory_scope", "unspecified"),
    ]
    values = {}
    all_metrics = dict(METRICS)
    for key, spec in definitions.items():
        all_metrics.setdefault(
            key, (spec.get("label", key), spec.get("unit", "MWh"), None)
        )
    for key, (_, _, default) in all_metrics.items():
        spec = definitions.get(key, {})
        report_key = spec.get("report_key", default)
        values[key] = [
            p.get(report_key) if report_key else None for p in periods
        ]
    grouped = {}
    for key, spec in definitions.items():
        if spec.get("report_key") and all(v is not None for v in values[key]):
            continue
        for index, source in enumerate(spec.get("traces", [])):
            grouped.setdefault(source["file"], {})[(key, index)] = {
                "unit": spec.get("unit"),
                **source,
            }
    traces = {}
    windows = []
    manifest_path = directory / "manifest.json"
    manifest = (
        read_result_json(manifest_path) if manifest_path.exists() else {}
    )
    offset = report.get(
        "source_time_offset_s",
        manifest.get("time_reference", {}).get("source_time_offset_s", 0),
    )
    for name, specs in grouped.items():
        path = _safe_file(directory, name)
        if path.exists():
            totals, window = _trace_totals(path, specs, offset)
            windows.append(window)
            traces.update(totals)
        else:
            traces.update({k: [None] * 13 for k in specs})
    window = (annual.get("start_s"), annual.get("end_s"))
    if not report and windows:
        window = windows[0]
    if any(w != window for w in windows):
        raise ValueError(
            "Mapped traces and calendar report cover different windows"
        )
    full_year = window == (0, YEAR_S) and offset == 0
    if not full_year:
        warnings.append(
            "Incomplete or shifted year: annual reference deviations "
            "are unavailable; simulation totals describe the saved window."
        )
    covered = [full_year] + [
        window[0] is not None
        and window[1] is not None
        and window[0] + offset <= EDGES[m - 1]
        and window[1] + offset >= EDGES[m]
        for m in range(1, 13)
    ]
    for key, spec in definitions.items():
        sources = spec.get("traces", [])
        if sources and (key, 0) in traces:
            values[key] = [
                values[key][p]
                if spec.get("report_key") and values[key][p] is not None
                else sum(
                    traces[key, i][p] * source.get("factor", 1)
                    for i, source in enumerate(sources)
                )
                if all(
                    traces[key, i][p] is not None for i in range(len(sources))
                )
                else None
                for p in range(13)
            ]
    for key in SOURCE_METRICS:
        if not definitions.get(key, {}).get("source_attribution"):
            values[key] = [None] * 13
    pending = {
        key: spec["sum"]
        for key, spec in definitions.items()
        if spec.get("sum")
    }
    while pending:
        ready = [
            key
            for key, terms in pending.items()
            if not any(term in pending for term in terms)
        ]
        if not ready:
            raise ValueError("Cyclic metric sums")
        for key in ready:
            terms = pending.pop(key)
            if key in SOURCE_METRICS and not definitions[key].get(
                "source_attribution"
            ):
                continue
            values[key] = [
                sum(
                    values.get(k, [None] * 13)[p] * factor
                    for k, factor in terms.items()
                )
                if all(
                    values.get(k, [None] * 13)[p] is not None for k in terms
                )
                else None
                for p in range(13)
            ]
    for key, denominator in (
        ("solar_demand_coverage_percent", "network_demand_mwh"),
        ("solar_delivered_share_percent", "delivered_heat_mwh"),
    ):
        values[key] = [
            100 * a / b if a is not None and b else None
            for a, b in zip(
                values["solar_heat_to_network_mwh"],
                values[denominator],
                strict=True,
            )
        ]
    area = mapping.get("gross_collector_area_m2")
    if area is not None and (not _finite(area) or area <= 0):
        raise ValueError("gross_collector_area_m2 must be positive and finite")
    for key, energy in (
        (
            "specific_gross_collector_yield_kwh_per_m2",
            "collector_field_yield_mwh",
        ),
        (
            "specific_solar_heat_to_network_kwh_per_m2",
            "solar_heat_to_network_mwh",
        ),
    ):
        values[key] = [
            v * 1000 / area if area and v is not None else None
            for v in values[energy]
        ]
    if mapping.get("collector_layout") == "combined":
        for key in ("collector_existing_mwh", "collector_new_mwh"):
            values[key] = [None] * 13
    metrics = dict(METRICS)
    for key, spec in definitions.items():
        metrics.setdefault(
            key, (spec.get("label", key), spec.get("unit", "MWh"), None)
        )
    rows = []
    for period in range(13):
        for key, (label, unit, _) in metrics.items():
            ref_key = (
                "heat_losses_mwh"
                if period and key == "storage_and_connection_losses_mwh"
                else key
            )
            ref = reference.get("annual" if not period else "monthly", {}).get(
                ref_key
            )
            if period:
                months = reference.get("monthly", {}).get("months", [])
                ref = (
                    ref[months.index(period)]
                    if isinstance(ref, list) and period in months
                    else None
                )
            spec = definitions.get(key, {})
            if key == "specific_gross_collector_yield_kwh_per_m2":
                ref_area = (
                    reference.get("scenario", {})
                    .get("collector_fields", {})
                    .get("gross_area_total_m2")
                )
                collector_ref = reference.get("annual", {}).get(
                    "collector_field_yield_mwh"
                )
                if not period and ref_area and collector_ref is not None:
                    ref = collector_ref * 1000 / ref_area
            note = spec.get("boundary", "No explicit boundary mapping")
            if spec.get("source_attribution"):
                note += "; source balance: " + spec["source_attribution"]
            elif key in SOURCE_METRICS:
                note += "; unavailable: source attribution not established"
            if period:
                note += (
                    "; reference reading uncertainty per segment: "
                    + str(
                        reference.get("monthly", {}).get(
                            "estimated_reading_uncertainty_mwh_per_segment",
                            "unknown",
                        )
                    )
                    + " MWh"
                )
            if not period and spec.get("reference_path"):
                ref = reference
                for part in spec["reference_path"].split("."):
                    ref = ref.get(part) if isinstance(ref, dict) else None
            compatible = spec.get("reference_boundary_compatible", True)
            if values.get(key, [None] * 13)[period] is None:
                note += "; simulation signal or required operand unavailable"
            if not covered[period]:
                note += "; incomplete calendar period, deviation unavailable"
            rows.append(
                comparison_row(
                    key,
                    label,
                    unit,
                    ref,
                    values.get(key, [None] * 13)[period],
                    "annual" if not period else f"{period:02d}",
                    note
                    + (
                        "; reference boundary differs"
                        if not compatible
                        else ""
                    ),
                    comparable=covered[period] and compatible,
                )
            )
    return rows, warnings, reference, report, mapping_path


def _number(value):
    return "n/a" if value is None else f"{value:.4g}"


def render_table(rows):
    lines = [
        "| Metric | Unit | Reference | Simulation | Δ | Δ % | Δ pp |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    row["label"],
                    row["unit"],
                    *[
                        _number(row[k])
                        for k in (
                            "reference",
                            "simulation",
                            "absolute_deviation",
                            "relative_deviation_percent",
                            "percentage_points",
                        )
                    ],
                ]
            )
            + " |"
        )
    return "\n".join(lines)


def compare_reference(directory, reference, *, mapping=None, output=None):
    """Write portable CSV, Markdown and interactive monthly Plotly output."""
    from plotly import graph_objects as go
    from plotly.subplots import make_subplots

    directory = Path(directory)
    rows, warnings, ref, report, mapping_path = load_comparison(
        directory, reference, mapping
    )
    output = Path(output) if output else directory / "reference_comparison"
    output.mkdir(parents=True, exist_ok=True)
    annual = [r for r in rows if r["period"] == "annual"]
    definitions = (
        yaml.safe_load(Path(mapping_path).read_text()).get("metrics", {})
        if mapping_path
        else {}
    )
    compact = [
        r
        for r in annual
        if r["metric"] in METRICS
        or (
            definitions.get(r["metric"], {}).get("label")
            and not any(
                t.get("kind") == "observation"
                for t in definitions.get(r["metric"], {}).get("traces", [])
            )
        )
    ]
    with (output / "comparison.csv").open(
        "w", newline="", encoding="utf-8"
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# External reference comparison", "", render_table(compact), ""]
    lines += ["- " + warning for warning in warnings]
    lines += [
        "",
        "## Provenance",
        "",
        f"Reference: {ref.get('reference_id', 'unknown')}",
        "",
        yaml.safe_dump(ref.get("source", {}), sort_keys=False),
    ]
    for path in [
        Path(reference),
        *([Path(mapping_path)] if mapping_path else []),
        *sorted(directory.glob("*.json")),
        *sorted(directory.glob("*.csv")),
    ]:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"- `{path.name}` SHA-256 `{digest}`")
    lines += ["", "## All annual observations", "", render_table(annual)]
    lines += ["", "## Boundaries and availability", ""]
    lines += [f"- {r['label']}: {r['note']}" for r in annual]
    lines += [
        "",
        "## Saved temperature and inventory endpoints",
        "",
        "These are saved observations, not reconstructed reference curves.",
        "",
        "```yaml",
        yaml.safe_dump(
            {
                k: report.get("annual", {}).get(k)
                for k in ("initial_state", "final_state")
            }
        ),
        "```",
        "",
        "## Graphical temperature landmarks",
        "",
        "```yaml",
        yaml.safe_dump(ref.get("temperatures", {})),
        "```",
    ]
    labels = {row["metric"]: (row["label"], row["unit"]) for row in rows}
    monthly_keys = [
        k
        for k in labels
        if k in {r["metric"] for r in compact}
        and any(
            r["metric"] == k
            and r["period"] != "annual"
            and (r["reference"] is not None or r["simulation"] is not None)
            for r in rows
        )
    ]
    figure = make_subplots(
        rows=max(1, len(monthly_keys)),
        cols=1,
        subplot_titles=[labels[k][0] for k in monthly_keys],
    )
    for index, key in enumerate(monthly_keys, 1):
        selected = [
            r for r in rows if r["metric"] == key and r["period"] != "annual"
        ]
        for name, field in (
            ("Reference", "reference"),
            ("Simulation", "simulation"),
        ):
            uncertainty = ref.get("monthly", {}).get(
                "estimated_reading_uncertainty_mwh_per_segment"
            )
            figure.add_trace(
                go.Bar(
                    x=[r["period"] for r in selected],
                    y=[r[field] for r in selected],
                    name=name,
                    legendgroup=name,
                    showlegend=index == 1,
                    error_y=dict(type="constant", value=uncertainty)
                    if field == "reference"
                    and selected[0]["unit"] == "MWh"
                    and uncertainty
                    else None,
                ),
                row=index,
                col=1,
            )
        figure.update_yaxes(title_text=labels[key][1], row=index, col=1)
    figure.update_layout(
        barmode="group", height=max(400, 250 * len(monthly_keys))
    )
    figure.write_html(output / "monthly.html", include_plotlyjs=True)
    (output / "comparison.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return render_table(compact) + (
        "\n\nn/a: missing data, unproven origin or incomparable period."
        "\nBoundaries, source attribution and provenance: "
        f"{output / 'comparison.md'}"
    )
