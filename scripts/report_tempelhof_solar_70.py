"""Compare a saved Tempelhof solar-70 year with Solites aggregate values."""

import argparse
import json
from pathlib import Path

from enersyslab.solar import sha256

REFERENCE = {
    "solar_mwh": 1367.0,
    "non_boiler_network_heat_mwh": 911.0,
    "boiler_mwh": 378.0,
    "loss_mwh": 452.0,
    "stored_energy_change_mwh": 4.0,
    "demand_mwh": 1289.0,
}
LABELS = {
    "solar_mwh": "Admitted collector heat",
    "non_boiler_network_heat_mwh": "Non-boiler network heat (solar proxy)",
    "boiler_mwh": "Pellet heat",
    "loss_mwh": "Storage losses (reference includes connecting pipe)",
    "stored_energy_change_mwh": "Inventory change",
    "demand_mwh": "Requested network heat",
    "delivered_mwh": "Delivered network heat",
    "unmet_mwh": "Unmet heat",
}


def report(directory):
    calendar_path = directory / "calendar_energy_report.json"
    calendar = json.loads(calendar_path.read_text())
    annual = calendar["annual"]
    balances = json.loads((directory / "energy_balance.json").read_text())
    comparison = {
        "reference": "Solites, 28 April 2025, slides 28-30; fifth year",
        "run": "First TRY year; approximate initial profile from slide 30",
        "source_attribution": calendar["source_attribution"],
        "balance_passed": all(
            b["within_tolerance"] for b in balances.values()
        ),
        "sha256": {
            name: sha256(directory / name)
            for name in (
                "calendar_energy_report.json",
                "energy_balance.json",
                "manifest.json",
            )
        },
        "comparison": {
            key: {
                "simulation_mwh": annual[key],
                "reference_mwh": value,
                "difference_mwh": annual[key] - value,
                "difference_percent": 100 * (annual[key] / value - 1),
            }
            for key, value in REFERENCE.items()
            if key in annual
        },
        "initial_state": annual["initial_state"],
        "final_state": annual["final_state"],
    }
    (directory / "reference_comparison.json").write_text(
        json.dumps(comparison, indent=2) + "\n"
    )
    lines = [
        "## Reference run results",
        "",
        "One TRY year from the stated initial profile; Solites reports its "
        "fifth year. All energies below are MWh.",
        "",
        "| Quantity | This run | Solites | Difference |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, label in LABELS.items():
        ref = REFERENCE.get(key)
        suffix = (
            f"{ref:.3f} | {annual[key] - ref:+.3f}"
            if ref is not None
            else "— | —"
        )
        lines.append(f"| {label} | {annual[key]:.3f} | {suffix} |")
    lines += [
        "",
        calendar["source_attribution"],
        "",
        "Layer order is top to bottom; sensible water inventory "
        "uses 0 °C as datum.",
        "",
    ]
    for label, key in (("Start", "initial_state"), ("End", "final_state")):
        state = annual[key]
        temps = ", ".join(f"{t:.3f}" for t in state["temperatures_deg_c"])
        energy = state["stored_energy_relative_0_deg_c_mwh"]
        lines.append(
            f"- {label}: layers [{temps}] °C; inventory {energy:.3f} MWh."
        )
    lines += [
        "",
        "| Month | Load | Collector | Pellet | Non-boiler network | "
        "Loss | Unmet | ΔE store |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    keys = [
        "demand_mwh",
        "solar_mwh",
        "boiler_mwh",
        "non_boiler_network_heat_mwh",
        "loss_mwh",
        "unmet_mwh",
        "stored_energy_change_mwh",
    ]
    for month in calendar["months"]:
        values = " | ".join(f"{month[k]:.3f}" for k in keys)
        lines.append(f"| {month['month']:02d} | {values} |")
    lines += [
        "",
        "Existing conservation and physical gates: "
        f"**{'passed' if comparison['balance_passed'] else 'FAILED'}**.",
    ]
    for name, balance in balances.items():
        system_residual = balance.get(
            "system_residual_kwh", balance["residual_kwh"]
        )
        lines.append(
            f"{name}: storage residual {balance['residual_kwh']:.6g} kWh, "
            f"system residual {system_residual:.6g} kWh, "
            f"existing tolerance {balance['tolerance_kwh']:.6g} kWh."
        )
    lines += [
        "",
        "Machine-readable monthly boundary profiles, balance "
        "details and hashes are retained in the local run directory.",
    ]
    text = "\n".join(lines) + "\n"
    (directory / "reference_comparison.md").write_text(text)
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    args = parser.parse_args()
    print(report(args.run_directory))
