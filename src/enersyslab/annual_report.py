"""Calendar energy summaries from native cumulative accepted-step records."""

import calendar

import numpy as np

MWH_J = 3.6e9


def calendar_report(
    times,
    channels,
    data,
    capacity_j_per_k,
    *,
    house=False,
    time_offset_s=0,
    extra_energy_channels=(),
    counter_channels=(),
):
    """Difference cumulative integrals at month edges; preserve inventory.

    Linear interpolation only splits an interval crossing a calendar boundary;
    it does not integrate endpoint powers or resample the native result.
    Stored inventory is sensible water energy relative to 0 degrees Celsius.
    Non-boiler delivery is a source proxy only with an isolated backup boiler.
    No thermal source tracer is claimed for the initial inventory.
    """
    times = np.asarray(times)
    values = dict(zip(channels, data, strict=True))
    layers = [c for c in channels if c.startswith("layer_")]
    temperatures = layers or [
        "mean_temperature_k"
        if "mean_temperature_k" in values
        else "temperature_k"
    ]

    def state(time):
        profile = [
            float(np.interp(time, times, values[c])) for c in temperatures
        ]
        inventory = (
            float(np.interp(time, times, values["stored_energy_j"]))
            if "stored_energy_j" in values
            else capacity_j_per_k * (sum(profile) / len(profile) - 273.15)
        )
        return {
            "temperatures_deg_c": [t - 273.15 for t in profile],
            "stored_energy_relative_0_deg_c_mwh": (inventory / MWH_J),
        }

    def period(start, end):
        energies = {
            c.removesuffix("_energy_j") + "_mwh": float(
                np.interp(end, times, values[c])
                - np.interp(start, times, values[c])
            )
            / MWH_J
            for c in (
                "solar_energy_j",
                "boiler_energy_j",
                "demand_energy_j",
                "delivered_energy_j",
                "unmet_energy_j",
                "loss_energy_j",
                *extra_energy_channels,
            )
        }
        energies.update(
            {
                c: float(
                    values[c][np.searchsorted(times, end, side="right") - 1]
                    - values[c][
                        np.searchsorted(times, start, side="right") - 1
                    ]
                    if c.endswith("_starts")
                    else np.interp(end, times, values[c])
                    - np.interp(start, times, values[c])
                )
                for c in counter_channels
            }
        )
        initial, final = state(start), state(end)
        energies["stored_energy_change_mwh"] = (
            final["stored_energy_relative_0_deg_c_mwh"]
            - initial["stored_energy_relative_0_deg_c_mwh"]
        )
        for role in ("ptes", "buffer"):
            channel = f"{role}_inventory_energy_j"
            if channel in values:
                endpoints = np.interp([start, end], times, values[channel])
                energies[f"{role}_inventory_change_mwh"] = (
                    float(endpoints[1] - endpoints[0]) / MWH_J
                )
        energies["system_residual_mwh"] = (
            energies["stored_energy_change_mwh"]
            - energies["solar_mwh"]
            - energies["boiler_mwh"]
            + energies["delivered_mwh"]
            + energies["loss_mwh"]
        )
        if house:
            energies["non_boiler_network_heat_mwh"] = energies[
                "delivered_mwh"
            ] - energies.get(
                "routing_pellet_network_mwh", energies["boiler_mwh"]
            )
        if "routing_solar_network_mwh" in energies:
            energies["solar_thermal_demand_coverage_percent"] = (
                100
                * energies["routing_solar_network_mwh"]
                / energies["demand_mwh"]
                if energies["demand_mwh"]
                else None
            )
        return dict(
            start_s=start,
            end_s=end,
            **energies,
            initial_state=initial,
            final_state=final,
        )

    months = []
    start = 0.0
    calendar_end = 0.0
    for month in range(1, 13):
        calendar_end += calendar.monthrange(2001, month)[1] * 86400
        end = min(calendar_end - time_offset_s, float(times[-1]))
        if end > start:
            months.append(dict(month=month, **period(start, end)))
            start = end
    from enersyslab.heat_origin import ATTRIBUTION

    return {
        "time_reference": "non-leap TRY calendar, fixed MEZ, no DST",
        "temperature_order": temperatures,
        "source_time_offset_s": time_offset_s,
        "source_attribution": (
            ATTRIBUTION
            if "routing_solar_network_energy_j" in values
            else "Non-boiler network heat = delivered minus boiler heat; "
            "includes initial PTES inventory; no solar-origin tracer."
            if house
            else "Network source attribution unavailable."
        ),
        "annual": period(0.0, float(times[-1])),
        "months": months,
    }
