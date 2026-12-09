"""Compare Task 1 and two-field/direct-buffer runs with identical forcing."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from enersyslab.results import read_result_json, read_trace, write_result_json
from enersyslab.solar import sha256


def read_json(path):
    if path.name in ("manifest.json", "energy_balance.json"):
        return read_result_json(path)
    return json.loads(path.read_text())


def compare(baseline, variant, output):
    """Require matching saved forcing hashes before comparison."""
    first = read_json(baseline / "manifest.json")
    second = read_json(variant / "manifest.json")
    a, b = first["scenario"], second["scenario"]
    checks = {}
    for key in ("weather_csv", "solar_csv"):
        left, right = a["weather"][key], b["weather"][key]
        checks[key] = first["sha256"][left] == second["hashes"][right]
    left, right = a["demand_csv"], b["demand_csv"]
    checks["demand_csv"] = first["sha256"][left] == second["hashes"][right]
    checks["duration"] = a["duration_s"] == b["duration_s"]
    checks["ptes_initial_state"] = (
        a["initial_state"]["ptes"] == b["initial_state"]["ptes"]
    )
    checks["ptes_design"] = (
        first["plant"]["components"]["ptes"]
        == second["plant"]["components"]["ptes"]
    )
    if not all(checks.values()):
        raise ValueError(f"Comparison boundaries differ: {checks}")
    for directory in (baseline, variant):
        balances = read_json(directory / "energy_balance.json")
        if not all(v["within_tolerance"] for v in balances.values()):
            raise ValueError(f"Failed conservation gates: {directory}")
    annual = read_json(baseline / "calendar_energy_report.json")["annual"]
    routed = read_json(variant / "routing_summary.json")
    if (
        annual["demand_mwh"] != 0
        and abs(annual["demand_mwh"] - routed["demand"]) > 1e-6
    ):
        raise ValueError("Integrated load energies differ")
    if routed["final_time_s"] != b["duration_s"]:
        raise ValueError("Variant did not finish its scenario")
    columns = {
        "non_boiler_network_mwh": (
            annual["non_boiler_network_heat_mwh"],
            routed["non_boiler_network"],
        ),
        "pellet_mwh": (annual["boiler_mwh"], routed["pellet"]),
        "unmet_mwh": (annual["unmet_mwh"], routed["unmet"]),
        "ptes_loss_mwh": (annual["loss_mwh"], routed["ptes_loss"]),
        "ptes_inventory_change_mwh": (
            annual["stored_energy_change_mwh"],
            routed["ptes_inventory_change"],
        ),
        "solar_share_percent": (
            100
            * annual["non_boiler_network_heat_mwh"]
            / annual["delivered_mwh"],
            routed["solar_share_percent"],
        ),
    }
    comparison = {
        "forcing_checks": checks,
        "solites_reference_percent": 70.7,
        "scope": "First TRY year; direct supply and buffer combined. "
        "Non-boiler heat includes initial inventory, no solar tracer. "
        "Solites reference is fifth-year operation.",
        "comparison": {
            k: dict(task_1=v[0], direct_buffer=v[1], difference=v[1] - v[0])
            for k, v in columns.items()
        },
        "task_1_final_layers_deg_c": annual["final_state"][
            "temperatures_deg_c"
        ],
        "direct_buffer": routed,
        "saved_artifact_sha256": {
            str(p): sha256(p)
            for d in (baseline, variant)
            for p in (d / "manifest.json", d / "energy_balance.json")
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    write_result_json(output / "comparison.json", comparison)
    lines = [
        "# Task 1 versus direct solar supply plus existing buffer",
        "",
        comparison["scope"],
        "",
        "| Quantity | Task 1 | Direct + buffer | Difference |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, (old, new) in columns.items():
        lines.append(f"| {key} | {old:.3f} | {new:.3f} | {new - old:+.3f} |")
    lines += [
        "",
        "Solites comparison reference: **70.7%**.",
        "",
        "Separate routed heat totals (MWh):",
        "",
    ]
    for key in (
        "existing_direct",
        "new_direct",
        "existing_charge",
        "new_charge",
        "buffer_discharge",
        "ptes_discharge",
        "pellet",
        "buffer_loss",
    ):
        lines.append(f"- {key}: {routed[key]:.3f}")
    lines += [
        "",
        "Task 1 final PTES layers (°C): "
        f"{comparison['task_1_final_layers_deg_c']}",
        "Direct + buffer final PTES layers (°C): "
        f"{routed['final_layers_deg_c']}",
        "",
        "Both saved runs pass their energy-balance gates. Matching weather, "
        "irradiance, hourly load, initial PTES state and design verified by "
        "saved manifests. Solar attribution and spatial convergence "
        "remain unverified.",
        "",
    ]
    (output / "comparison.md").write_text("\n".join(lines))
    fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
    for directory, label in (
        (baseline, "Task 1"),
        (variant, "Direct + buffer"),
    ):
        rows = []
        data = read_trace(directory / "ptes.csv")
        rows = [
            dict(zip(data, row, strict=True))
            for row in zip(*data.values(), strict=True)
        ][::120]
        days = [float(r["time_s"]) / 86400 for r in rows]
        axes[0].plot(
            days,
            [
                float(
                    r["mean_temperature_k"]
                    if "mean_temperature_k" in r
                    else r["temperature_k"]
                )
                - 273.15
                for r in rows
            ],
            label=label,
        )
        axes[1].plot(
            days,
            [float(r["top_temperature_k"]) - 273.15 for r in rows],
            label=label + " top",
        )
        axes[1].plot(
            days,
            [
                float(
                    r["charge_outlet_temperature_k"]
                    if "charge_outlet_temperature_k" in r
                    else r["charge_port_temperature_k"]
                )
                - 273.15
                for r in rows
            ],
            linestyle="--",
            label=label + " bottom",
        )
    axes[0].set_ylabel("PTES mean / °C")
    axes[1].set_ylabel("PTES port / °C")
    axes[1].set_xlabel("Days since TRY start")
    for ax in axes:
        ax.legend()
        ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(output / "ptes_comparison.png", dpi=150)
    plt.close(fig)
    return comparison


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("variant", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("results/tempelhof_direct_buffer/comparison"),
    )
    args = parser.parse_args()
    compare(args.baseline, args.variant, args.output)
