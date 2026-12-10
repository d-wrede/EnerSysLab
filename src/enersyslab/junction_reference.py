"""Two-header storage boundary reduction, without a storage time integrator."""

from dataclasses import dataclass
from math import isfinite

from enersyslab.junctions import JunctionFlow, JunctionResult, ThermalJunction


@dataclass(frozen=True)
class TwoHeaderResult:
    """Positive storage flow enters upper connection and leaves lower one."""

    hot: JunctionResult
    cold: JunctionResult
    storage_mass_flow_kg_per_s: float
    storage_inlet_temperature_k: float | None
    storage_power_w: float
    charge_power_w: float
    discharge_power_w: float


def two_header_storage(
    junction: ThermalJunction,
    charge_flow_kg_per_s: float,
    discharge_flow_kg_per_s: float,
    charge_supply_k: float,
    discharge_return_k: float,
    storage_upper_k: float,
    storage_lower_k: float,
) -> TwoHeaderResult:
    """Evaluate two physical storage connections and independent circuits.

    Outlet temperatures are supplied by the storage model at the same time
    level (or consistent interval means). This pure boundary function has no
    integration, pressure solution, controller or internal storage mixing.
    """
    c, d = charge_flow_kg_per_s, discharge_flow_kg_per_s
    if not all(isfinite(f) and f >= 0 for f in (c, d)):
        raise ValueError("Circuit flows must be finite and nonnegative")
    net = c - d

    def flow(name, rate, temperature=None):
        return JunctionFlow(name, junction.medium, rate, temperature)

    hot = junction.evaluate(
        (
            flow("charge_supply", c, charge_supply_k),
            flow("discharge_supply", -d),
            flow("storage_upper", -net, storage_upper_k),
        )
    )
    cold = junction.evaluate(
        (
            flow("discharge_return", d, discharge_return_k),
            flow("charge_return", -c),
            flow("storage_lower", net, storage_lower_k),
        )
    )
    inlet = (
        hot.mixed_temperature_k
        if net > 0
        else cold.mixed_temperature_k
        if net < 0
        else None
    )
    cp = junction.properties.specific_heat_j_per_kg_k
    charge_power = (
        c * cp * (charge_supply_k - cold.mixed_temperature_k) if c else 0.0
    )
    discharge_power = (
        d * cp * (hot.mixed_temperature_k - discharge_return_k) if d else 0.0
    )
    storage_power = (
        net * cp * (inlet - storage_lower_k)
        if net > 0
        else -net * cp * (inlet - storage_upper_k)
        if net < 0
        else 0.0
    )
    return TwoHeaderResult(
        hot, cold, net, inlet, storage_power, charge_power, discharge_power
    )
