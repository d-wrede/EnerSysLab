"""Analyze native C5 exports with unchanged physics and reference data."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
from accept_c4g import ROOT, write_json
from plotly.subplots import make_subplots

from enersyslab.models import collector_effective_irradiance
from enersyslab.modular_config import ModularConfiguration, load_modular
from enersyslab.results import iter_trace
from enersyslab.solar import PlaneIrradiance, sha256

MONTH_ENDS = (
    np.cumsum([0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]) * 86400
)


def trace(folder, name, channels=None):
    rows = iter_trace(folder / f"{name}.csv", channels=channels)
    first = next(rows)
    keys = list(first)
    values = np.asarray(
        [list(first.values()), *[list(row.values()) for row in rows]]
    )
    return dict(zip(keys, values.T, strict=True))


def analyze(folder):
    config = json.loads((folder / "configuration.json").read_text())
    params = config["plant"]["components"]["collectors"]["parameters"]
    solar = trace(folder, "collectors")
    network = trace(folder, "consumers")
    buffer = trace(folder, "buffer", ["stored_energy_j", "loss_energy_j"])
    ptes = trace(
        folder,
        "ptes",
        [
            "time_s",
            "dt_s",
            "mean_temperature_k",
            "top_temperature_k",
            "bottom_temperature_k",
            "stored_energy_j",
            "loss_energy_j",
            "air_loss_energy_j",
            "ground_transfer_energy_j",
            "ground_stored_energy_j",
            "ground_far_energy_j",
            "charge_mass_flow_kg_per_s",
            "charge_inlet_temperature_k",
            *[
                f"routing_{k}_energy_j"
                for k in (
                    "new_charge",
                    "ptes_discharge",
                    "new_collector",
                    "demand",
                    "pellet",
                )
            ],
        ],
    )
    dt = solar["dt_s"]
    running = solar["mass_flow_kg_per_s"] > 1e-10
    charging = ptes["charge_mass_flow_kg_per_s"] > 1e-10

    def hours(mask):
        return float(np.sum(dt[mask]) / 3600)

    def days(mask):
        return int(
            len(
                np.unique(np.floor((solar["time_s"][mask] - dt[mask]) / 86400))
            )
        )

    def periods(mask):
        edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
        if not len(edges):
            return {}
        episodes = list(zip(edges[::2], edges[1::2], strict=True))
        start, stop = max(episodes, key=lambda p: sum(dt[p[0] : p[1]]))
        return dict(
            first_day=float(
                (solar["time_s"][edges[0]] - dt[edges[0]]) / 86400
            ),
            last_day=float(solar["time_s"][edges[-1] - 1] / 86400),
            longest_event_hours=float(sum(dt[start:stop]) / 3600),
            longest_event_start_day=float(
                (solar["time_s"][start] - dt[start]) / 86400
            ),
        )

    def limits(values, mask):
        selected = values[mask]
        return (
            dict(
                min=float(np.min(selected)),
                max=float(np.max(selected)),
                mean=float(np.average(selected, weights=dt[mask])),
            )
            if len(selected)
            else None
        )

    diagnoses = {}
    for key in ("thermal_curtailment", "sink_curtailment"):
        power = solar[f"{key}_power_w"]
        mask = power > 1e-6
        diagnoses[key] = dict(
            hours=hours(mask),
            days=days(mask),
            mwh=float(np.nansum(power * dt) / 3.6e9),
        )
    unreachable = solar["temperature_unreachable"] > 0.5
    strong = solar["irradiance_w_per_m2"] >= 200
    hot = ptes["top_temperature_k"] >= 358.15
    # Screening irradiance does not prove useful heat at admission temperature.
    no_sink = solar["no_heat_sink"] > 0.5
    for key, mask in dict(
        no_heat_sink=no_sink,
        unreachable=unreachable,
        unreachable_at_200_w_m2=unreachable & strong,
        potential_stagnation_screen=strong & ~running & no_sink,
        hot_store_without_charge=strong & hot & ~charging,
        excess_heat_screen=strong
        & (
            (solar["thermal_curtailment_power_w"] > 1e-6)
            | (solar["sink_curtailment_power_w"] > 1e-6)
        ),
        capped_target=solar["charge_target_temperature_k"] >= 363.15 - 1e-8,
        hard_temperature_conflict=unreachable
        & (solar["charge_target_temperature_k"] >= 363.15 - 1e-8),
    ).items():
        diagnoses[key] = dict(
            hours=hours(mask), days=days(mask), **periods(mask)
        )
    diagnoses.update(
        operating_mean_flow_kg_s=float(
            np.average(
                solar["mass_flow_kg_per_s"][running], weights=dt[running]
            )
        ),
        operating_hours=hours(running),
        collector_outlet_max_deg_c=float(
            np.max(solar["collector_outlet_temperature_k"][running]) - 273.15
        ),
        ptes_inlet_deg_c=limits(
            ptes["charge_inlet_temperature_k"] - 273.15, charging
        ),
        charge_inlet_minus_committed_top_k=limits(
            solar["charge_top_difference_k"], charging
        ),
        stratification_k=limits(
            ptes["top_temperature_k"] - ptes["bottom_temperature_k"], dt > 0
        ),
        temperature_unreachable_below_200_hours=hours(unreachable & ~strong),
        top_temperature_deg_c=limits(
            ptes["top_temperature_k"] - 273.15, dt > 0
        ),
        bottom_temperature_deg_c=limits(
            ptes["bottom_temperature_k"] - 273.15, dt > 0
        ),
        top_peak_day=float(
            ptes["time_s"][np.argmax(ptes["top_temperature_k"])] / 86400
        ),
        inventory_peak_day=float(
            ptes["time_s"][np.argmax(ptes["stored_energy_j"])] / 86400
        ),
        inventory_min_day=float(
            ptes["time_s"][np.argmin(ptes["stored_energy_j"])] / 86400
        ),
        unmet_hours=hours(network["unmet_power_w"] > 1e-6),
        supply_shortfall_hours=hours(
            (network["supply_deficit_temperature_k"] > 1e-6)
            & (network["demand_power_w"] > 1e-6)
        ),
        supply_shortfall_max_k=float(
            np.nanmax(network["supply_deficit_temperature_k"])
        ),
        return_temperature_deg_c=limits(
            network["return_temperature_k"] - 273.15, dt > 0
        ),
        network_mass_flow_max_kg_s=float(
            np.nanmax(network["mass_flow_kg_per_s"])
        ),
        network_pump_limit_hours=hours(network["pump_limited"] > 0.5),
        buffer_inventory_change_mwh=float(
            (buffer["stored_energy_j"][-1] - buffer["stored_energy_j"][0])
            / 3.6e9
        ),
        buffer_loss_mwh=float(buffer["loss_energy_j"][-1] / 3.6e9),
    )
    diagnoses["flow_irradiance_bins"] = []
    irradiance = solar["irradiance_w_per_m2"]
    for low, high in ((0, 200), (200, 400), (400, 600), (600, float("inf"))):
        mask = running & (irradiance >= low) & (irradiance < high)
        diagnoses["flow_irradiance_bins"].append(
            dict(
                lower_poa_w_m2=low,
                upper_poa_w_m2=high if np.isfinite(high) else None,
                operating_hours=hours(mask),
                operating_flow_kg_s=limits(solar["mass_flow_kg_per_s"], mask),
                charging_inlet_deg_c=limits(
                    ptes["charge_inlet_temperature_k"] - 273.15,
                    mask & charging,
                ),
            )
        )
    # Offline input integral: IAM once; irradiation units exclude area.
    source = config["scenario"]["sources"]["thermal"]["solar_csv"]
    with Path(source).open() as stream:
        prepared = list(csv.DictReader(stream))
    incident = sum(float(r["poa_w_per_m2"]) for r in prepared) / 1000
    effective = (
        sum(
            collector_effective_irradiance(
                params,
                PlaneIrradiance(
                    float(r["beam_w_per_m2"]),
                    float(r["diffuse_w_per_m2"]),
                    float(r["incidence_angle_deg"]),
                ),
            )
            for r in prepared
        )
        / 1000
    )
    diagnoses.update(incident_kwh_m2=incident, effective_kwh_m2=effective)
    for key in ("air_loss", "ground_transfer", "ground_far", "ground_stored"):
        diagnoses[f"ptes_{key}_mwh"] = float(
            ptes[f"{key}_energy_j"][-1] / 3.6e9
        )
    diagnoses["boilers"] = {}
    for name in ("boiler", "boiler_2"):
        boiler = trace(folder, name)
        diagnoses["boilers"][name] = {
            k: float(v[-1])
            for k, v in boiler.items()
            if k.endswith("energy_j") or "starts" in k or "running" in k
        }
    months = []
    for month, (start, end) in enumerate(
        zip(MONTH_ENDS[:-1], MONTH_ENDS[1:], strict=True), 1
    ):
        a, b = np.searchsorted(ptes["time_s"], [start, end])
        item = dict(month=month)
        for key in (
            "new_charge",
            "ptes_discharge",
            "new_collector",
            "demand",
            "pellet",
        ):
            v = ptes[f"routing_{key}_energy_j"]
            item[f"{key}_mwh"] = float((v[b] - v[a]) / 3.6e9)
        for key in ("loss", "stored"):
            v = ptes[f"{key}_energy_j"]
            item[f"ptes_{key}_change_mwh"] = float((v[b] - v[a]) / 3.6e9)
        item["inventory_end_mwh"] = float(ptes["stored_energy_j"][b] / 3.6e9)
        for key in ("top", "bottom", "mean"):
            v = ptes[f"{key}_temperature_k"] - 273.15
            item[f"{key}_end_deg_c"] = float(v[b])
            item[f"{key}_min_deg_c"] = float(np.min(v[a : b + 1]))
            item[f"{key}_max_deg_c"] = float(np.max(v[a : b + 1]))
            # Duration weighted endpoint mean, distinct from month end.
            item[f"{key}_mean_deg_c"] = float(
                np.average(v[a + 1 : b + 1], weights=dt[a + 1 : b + 1])
            )
        months.append(item)
    write_json(
        folder.parent / "analysis.json",
        dict(diagnostics=diagnoses, monthly=months),
    )
    figure = make_subplots(
        rows=4,
        cols=1,
        subplot_titles=(
            "Monthly actual energy / MWh",
            "PTES monthly endpoint / °C",
            "PTES monthly extrema / °C",
            "PTES inventory / MWh",
        ),
    )
    x = list(range(1, 13))
    for key in (
        "new_collector_mwh",
        "demand_mwh",
        "pellet_mwh",
        "new_charge_mwh",
        "ptes_discharge_mwh",
        "ptes_loss_change_mwh",
    ):
        figure.add_trace(
            go.Bar(x=x, y=[m[key] for m in months], name=key), row=1, col=1
        )
    for key in ("top", "bottom", "mean"):
        figure.add_trace(
            go.Scatter(
                x=x,
                y=[m[f"{key}_end_deg_c"] for m in months],
                name=f"{key} end",
            ),
            row=2,
            col=1,
        )
        for bound in ("min", "max", "mean"):
            figure.add_trace(
                go.Scatter(
                    x=x,
                    y=[m[f"{key}_{bound}_deg_c"] for m in months],
                    name=f"{key} {bound}",
                ),
                row=3,
                col=1,
            )
    figure.add_trace(
        go.Scatter(
            x=x,
            y=[m["inventory_end_mwh"] for m in months],
            name="inventory end",
        ),
        row=4,
        col=1,
    )
    figure.update_layout(height=1200, barmode="group")
    figure.write_html(folder.parent / "operation.html", include_plotlyjs=True)
    # Thin presentation points; native traces remain complete.
    selection = np.flatnonzero(charging)[::12]
    scatter = go.Figure(
        go.Scattergl(
            x=solar["irradiance_w_per_m2"][selection],
            y=solar["mass_flow_kg_per_s"][selection],
            mode="markers",
            marker=dict(
                color=solar["charge_actual_temperature_k"][selection] - 273.15,
                colorscale="Viridis",
                colorbar=dict(title="Inlet °C"),
            ),
        )
    )
    scatter.update_layout(
        xaxis_title="POA W/m²", yaxis_title="Solar flow kg/s"
    )
    scatter.write_html(folder.parent / "flow.html", include_plotlyjs=True)


def write_evidence(folder, destination):
    """Retain compact native summaries; full result archives remain local."""
    root = folder.parent
    years = json.loads((root / "spinup.json").read_text())
    evidence = dict(
        provenance=json.loads((root / "provenance.json").read_text()),
        spinup=years,
        final_analysis=json.loads((root / "analysis.json").read_text()),
        final_configuration=json.loads(
            (folder / "configuration.json").read_text()
        ),
        analysis_source_sha256={
            str(path): sha256(path)
            for path in (
                ROOT / "scripts/analyze_c5d.py",
                ROOT / "scripts/compare_c5d.py",
            )
        },
        runs={},
    )
    for item in years:
        run = root / f"year-{item['year']}"
        evidence["runs"][run.name] = {
            name: json.loads((run / f"{name}.json").read_text())
            for name in ("measurement", "routing_summary", "energy_balance")
        }
        evidence["runs"][run.name]["restart_sha256"] = sha256(
            run / "restart_state.yaml"
        )
    initial = Path(years[0]["initial_restart"])
    archived = ModularConfiguration.model_validate(
        json.loads((initial.parent / "modular_configuration.json").read_text())
    )
    baseline = load_modular(
        ROOT / "projects/schloss_tempelhof/scenarios/solar_70_reference.yaml"
    )
    evidence["initial_c4_compatibility"] = dict(
        plant_equal=archived.plant == baseline.plant,
        controls_equal=archived.controls == baseline.controls,
    )
    with (root / "c4-comparison/comparison.csv").open() as stream:
        evidence["c4_annual_comparison"] = [
            row for row in csv.DictReader(stream) if row["period"] == "annual"
        ]
    write_json(destination, evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    analyze(args.folder)
    if args.evidence:
        write_evidence(args.folder, args.evidence)
