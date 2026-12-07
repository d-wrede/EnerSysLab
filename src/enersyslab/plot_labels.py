"""Display names for SI result channels; display units belong on the axes."""

import re

CHANNEL_LABELS = {
    "mean_temperature_k": "Mean Temperature",
    "temperature_k": "Mean Temperature",  # Historical storage result name.
    "top_temperature_k": "Top Temperature",
    "charge_outlet_temperature_k": "Charge Outlet Temperature",
    "charge_port_temperature_k": "Charge Outlet Temperature",
    "discharge_outlet_temperature_k": "Discharge Outlet Temperature",
    "discharge_port_temperature_k": "Discharge Outlet Temperature",
    "charge_outlet_mean_temperature_k": (
        "Charge Outlet Temperature (Interval Mean)"
    ),
    "discharge_outlet_mean_temperature_k": (
        "Discharge Outlet Temperature (Interval Mean)"
    ),
    "buffer_temperature_k": "Buffer Temperature",
    "inlet_temperature_k": "Inlet Temperature",
    "outlet_temperature_k": "Outlet Temperature",
    "lid_ambient_temperature_k": "Air Temperature at Lid",
    "ground_far_temperature_k": "Far Ground Temperature",
    "dt_s": "Accepted Step Size",
}


def channel_label(name, *, interval_mean=False):
    """Keep raw channel names in data and readable names in plot legends."""
    if name in CHANNEL_LABELS and not interval_mean:
        return CHANNEL_LABELS[name]
    if match := re.fullmatch(r"layer_(\d+)_temperature_k", name):
        return f"Water Layer {match[1]} Temperature"
    if match := re.fullmatch(r"ground_near_wall_(\d+)_temperature_k", name):
        return f"Ground near Water Layer {match[1]}"
    for suffix in (
        "_j_per_m2",
        "_kg_per_s",
        "_w_per_m2",
        "_k",
        "_j",
        "_w",
        "_s",
    ):
        if name.endswith(suffix):
            name = name.removesuffix(suffix)
            break
    if interval_mean:
        name = name.replace("energy", "power")
    return name.replace("_", " ").title()
