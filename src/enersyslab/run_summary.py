"""Compact CLI reporting from exported, consumption-assigned run totals."""

import json
from math import isfinite
from pathlib import Path


def failed_checks(balances):
    """Include storage, interface and system tolerance gates."""
    return [
        name
        for name, result in balances.items()
        if any(
            not passed
            for key, passed in result.items()
            if key.endswith("within_tolerance")
        )
    ]


def summary_lines(balances, directory):
    """Missing metrics stay absent; generation alone is never coverage."""
    directory = Path(directory)
    totals = {}
    if (directory / "routing_summary.json").exists():
        totals = json.loads((directory / "routing_summary.json").read_text())
    else:
        # Single-store weather runtime already exports these energies in SI.
        for metric, channel in (
            ("demand", "demand_energy_j"),
            ("delivered", "delivered_energy_j"),
            ("unmet", "unmet_energy_j"),
            ("pellet", "boiler_energy_j"),
        ):
            if balances and all(channel in b for b in balances.values()):
                totals[metric] = (
                    sum(b[channel] for b in balances.values()) / 3.6e9
                )

    def available(key):
        return key in totals and isfinite(totals[key])

    if "pellet_network" in totals:
        totals["pellet"] = totals["pellet_network"]
    lines = []
    for key, label in (
        ("demand", "Heat demand"),
        ("delivered", "Delivered heat"),
        ("unmet", "Unmet heat"),
        (
            "non_boiler_network",
            "Solar network heat (incl. initial storage heat)",
        ),
        ("pellet", "Pellet heat"),
        ("solar_network", "Solar network heat (pooled origin accounting)"),
        (
            "unknown_network",
            "Network heat from unknown initial/environmental inventory",
        ),
    ):
        if available(key):
            lines.append(f"{label}: {totals[key]:.3f} MWh")
    if available("supply_below_setpoint_time_s"):
        hours = totals["supply_below_setpoint_time_s"] / 3600
        lines.append(f"Hours below supply setpoint: {hours:.2f} h")
    # Numerators must describe heat/electricity assigned to consumption.
    # PV production is deliberately insufficient: exports are not coverage.
    for numerator, denominator, label in (
        ("solar_network", "demand", "Solar thermal coverage / heat demand"),
        (
            "non_boiler_network",
            "demand",
            "Solar thermal coverage / heat demand",
        ),
        (
            "pv_consumed_mwh",
            "electricity_demand_mwh",
            "PV coverage / electricity demand",
        ),
    ):
        if (
            available(numerator)
            and available(denominator)
            and totals[denominator] > 0
        ):
            coverage = 100 * totals[numerator] / totals[denominator]
            lines.append(f"{label}: {coverage:.1f} %")
    failures = failed_checks(balances)
    status = "FAILED (" + ", ".join(failures) + ")" if failures else "OK"
    lines.extend((f"Balance checks: {status}", f"Results: {directory}"))
    return lines
