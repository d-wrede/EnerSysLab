"""Pure aggregate counterflow heat exchanger with demand-limited transfer."""

from dataclasses import dataclass
from functools import lru_cache
from math import expm1, isfinite


@dataclass(frozen=True)
class AggregateSubstation:
    """Constant cp, fixed secondary inlet/rate, no inventory or losses.

    Demand modulation bypasses/throttles exchanger duty. The primary water
    balance uses the full specified flow, including any bypassed water.
    """

    ua_w_per_k: float
    secondary_return_temperature_k: float
    secondary_capacity_rate_w_per_k: float

    def __post_init__(self):
        if not all(isfinite(v) and v > 0 for v in vars(self).values()):
            raise ValueError(
                "Substation parameters must be finite and positive"
            )

    def conductance(self, mass_flow_kg_per_s, cp):
        """Return epsilon * C_min in W/K using counterflow epsilon-NTU."""
        if not all(isfinite(v) for v in (mass_flow_kg_per_s, cp)):
            raise ValueError("Flow and cp must be finite")
        if mass_flow_kg_per_s < 0 or cp <= 0:
            raise ValueError("Require flow >= 0 and cp > 0")
        if mass_flow_kg_per_s == 0:
            return 0.0
        primary = mass_flow_kg_per_s * cp
        minimum = min(primary, self.secondary_capacity_rate_w_per_k)
        ratio = minimum / max(primary, self.secondary_capacity_rate_w_per_k)
        ntu = self.ua_w_per_k / minimum
        if abs(1 - ratio) < 1e-10:
            effectiveness = ntu / (1 + ntu)
        else:
            difference = -expm1(-ntu * (1 - ratio))
            effectiveness = difference / (1 - ratio + ratio * difference)
        return effectiveness * minimum

    def evaluate(self, supply_temperature_k, mass_flow_kg_per_s, cp, demand_w):
        """Return primary return K, delivered W, unmet W and capacity W."""
        if not all(isfinite(v) for v in (supply_temperature_k, demand_w)):
            raise ValueError("Supply and demand must be finite")
        # Finite trial temperatures may overshoot during adaptive RK stages;
        # accepted water temperatures are checked by runtime validation.
        if demand_w < 0:
            raise ValueError("Require demand >= 0")
        capacity = self.conductance(mass_flow_kg_per_s, cp) * max(
            0.0, supply_temperature_k - self.secondary_return_temperature_k
        )
        delivered = min(demand_w, capacity)
        returned = supply_temperature_k
        if mass_flow_kg_per_s > 0:
            returned -= delivered / (mass_flow_kg_per_s * cp)
        return returned, delivered, demand_w - delivered, capacity

    @lru_cache(maxsize=256)  # noqa: B019 - bounded, immutable value keys
    def operating_flow(self, supply_temperature_k, cp, demand_w, low, high):
        """Smallest admissible primary flow meeting duty at the setpoint.

        The bounded process-local cache keys on this immutable station and
        all five arguments. It may safely survive a runtime reset: no state,
        time or controller decisions enter the calculation. cache_clear()
        explicitly discards it when required by diagnostics.

        Saturate at maximum if exchanger capacity is insufficient. Off means
        zero flow, independent of the positive active-operation minimum.
        """
        if demand_w <= 0:
            return 0.0
        lift = max(
            0.0, supply_temperature_k - self.secondary_return_temperature_k
        )
        if self.conductance(high, cp) * lift < demand_w:
            return high
        if self.conductance(low, cp) * lift >= demand_w:
            return low
        for _ in range(60):
            middle = (low + high) / 2
            if self.conductance(middle, cp) * lift >= demand_w:
                high = middle
            else:
                low = middle
        return high


def substation(component):
    """Build the pure model from validated canonical component parameters."""
    return AggregateSubstation(
        **{
            name: component.parameters[name]
            for name in (
                "ua_w_per_k",
                "secondary_return_temperature_k",
                "secondary_capacity_rate_w_per_k",
            )
        }
    )


@dataclass(frozen=True)
class CirculationCommand:
    return_reference_temperature_k: float
    requested_mass_flow_kg_per_s: float
    mass_flow_kg_per_s: float
    pump_limited: bool
    invalid_temperature_lift: bool


def circulation_command(
    parameters,
    supply,
    cp,
    demand,
    low,
    high,
    *,
    outdoor=None,
    return_reference=None,
):
    """Pure flow selection; actual return still follows finite-UA physics."""
    from bisect import bisect_right

    if not all(isfinite(v) for v in (supply, cp, demand, low, high)) or not (
        cp > 0 and demand >= 0 and 0 <= low <= high
    ):
        raise ValueError("Invalid circulation inputs")
    strategy = parameters.get("flow_strategy", "minimum_flow")
    reference = parameters["secondary_return_temperature_k"]
    if strategy == "return_curve":
        if (
            outdoor is None
            or not isfinite(outdoor)
            or return_reference is not None
        ):
            raise ValueError(
                "Curve requires outdoor temperature and no return signal"
            )
        x, y = (
            parameters["outdoor_temperatures_k"],
            parameters["return_temperatures_k"],
        )
        i = bisect_right(x, outdoor)
        reference = y[0] if i == 0 else y[-1]
        if 0 < i < len(x):
            reference = y[i - 1] + (y[i] - y[i - 1]) * (outdoor - x[i - 1]) / (
                x[i] - x[i - 1]
            )
    elif strategy == "return_signal":
        if (
            return_reference is None
            or not isfinite(return_reference)
            or return_reference <= 0
        ):
            raise ValueError(
                "Return signal requires finite positive reference"
            )
        reference = return_reference
    elif strategy != "minimum_flow" or return_reference is not None:
        raise ValueError("Invalid strategy or competing return signal")
    invalid = supply <= reference
    if strategy == "minimum_flow":
        model = AggregateSubstation(
            **{
                k: parameters[k]
                for k in (
                    "ua_w_per_k",
                    "secondary_return_temperature_k",
                    "secondary_capacity_rate_w_per_k",
                )
            }
        )
        requested = model.operating_flow(supply, cp, demand, low, high)
    else:
        requested = (
            (demand / (cp * (supply - reference)) if not invalid else high)
            if demand
            else 0.0
        )
    actual = min(high, max(low, requested)) if demand else 0.0
    return CirculationCommand(
        reference, requested, actual, requested > high, invalid and demand > 0
    )
