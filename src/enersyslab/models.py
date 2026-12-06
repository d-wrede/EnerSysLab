"""Pure SI water-model equations, with no numerical engine dependency."""

from dataclasses import dataclass
from math import exp, expm1


@dataclass(frozen=True)
class MixedWaterTank:
    """Constant mass, balanced flows, perfect mixing, constant cp/rho.

    Positive stream power enters the tank; positive loss leaves it.
    No stratification, pressure dynamics, phase change or wall heat capacity.
    """

    volume_m3: float
    density_kg_per_m3: float
    specific_heat_j_per_kg_k: float
    ua_w_per_k: float

    @property
    def capacity_j_per_k(self) -> float:
        return (
            self.volume_m3
            * self.density_kg_per_m3
            * self.specific_heat_j_per_kg_k
        )

    def powers(
        self,
        temperature_k: float,
        streams: tuple[tuple[float, float], ...],
        ambient_temperature_k: float,
    ) -> tuple[float, float]:
        """Streams are (mass_flow_kg_per_s, inlet_temperature_k) pairs."""
        flow_w = sum(
            flow * self.specific_heat_j_per_kg_k * (inlet - temperature_k)
            for flow, inlet in streams
        )
        loss_w = self.ua_w_per_k * (temperature_k - ambient_temperature_k)
        return flow_w, loss_w

    def derivative(self, temperature_k, streams, ambient_temperature_k):
        flow_w, loss_w = self.powers(
            temperature_k, streams, ambient_temperature_k
        )
        return (flow_w - loss_w) / self.capacity_j_per_k

    def constant_power_temperature(
        self,
        time_s,
        initial_temperature_k,
        heat_power_w,
        ambient_temperature_k,
    ):
        """Exact mixed-tank state for held exchanger power and surroundings.

        Heat exchangers transfer power without water inventory exchange. The
        same constant heat capacity and signed UA loss as ``powers`` apply.
        """
        net = heat_power_w - self.ua_w_per_k * (
            initial_temperature_k - ambient_temperature_k
        )
        factor = (
            -expm1(-self.ua_w_per_k * time_s / self.capacity_j_per_k)
            / self.ua_w_per_k
            if self.ua_w_per_k
            else time_s / self.capacity_j_per_k
        )
        return initial_temperature_k + net * factor

    def constant_inlet_temperature(
        self, time_s, initial_temperature_k, streams, ambient_temperature_k
    ):
        """Analytical reference for constant inlet temperatures and flows."""
        conductance = self.ua_w_per_k + sum(
            flow * self.specific_heat_j_per_kg_k for flow, _ in streams
        )
        if conductance == 0:
            return initial_temperature_k
        equilibrium = (
            self.ua_w_per_k * ambient_temperature_k
            + sum(
                flow * self.specific_heat_j_per_kg_k * inlet
                for flow, inlet in streams
            )
        ) / conductance
        return equilibrium + (initial_temperature_k - equilibrium) * exp(
            -conductance * time_s / self.capacity_j_per_k
        )


def heated_outlet(temperature_k, heat_power_w, mass_flow_kg_per_s, cp):
    """Ideal zero-capacity heater/load; negative power extracts heat."""
    return temperature_k + heat_power_w / (mass_flow_kg_per_s * cp)


def boiler_heat_power(parameters, requested_power_w, mass_flow_kg_per_s):
    """Actual water-side W of an ideal modulating boiler, without lag.

    Zero minimum load and zero thermal capacity are the simple model's
    assumptions. A future cycling/dynamic model can retain the request/actual
    interface while owning its minimum-load behavior and thermal state.
    Efficiency affects fuel use, not the nominal water-side thermal rating.
    """
    if mass_flow_kg_per_s <= 0:
        return 0.0
    return min(parameters["nominal_heat_power_w"], max(0.0, requested_power_w))


def collector_power(parameters, irradiance_w_per_m2, inlet_k, ambient_k):
    """Linear collector efficiency at inlet; no thermal capacity."""
    return parameters["aperture_area_m2"] * max(
        0.0,
        parameters["optical_efficiency"] * irradiance_w_per_m2
        - parameters["loss_w_per_m2_k"] * (inlet_k - ambient_k),
    )


def heating_demand(parameters, outdoor_k):
    """Synthetic steady building load and linear, clipped heating curve."""
    p = parameters
    space = (
        p["heat_loss_w_per_k"]
        * max(0.0, p["indoor_temperature_k"] - outdoor_k)
        if outdoor_k < p["heating_limit_k"]
        else 0.0
    )
    fraction = max(
        0.0,
        min(
            1.0,
            (p["heating_limit_k"] - outdoor_k)
            / (p["heating_limit_k"] - p["design_outdoor_temperature_k"]),
        ),
    )
    supply = p["minimum_supply_temperature_k"] + fraction * (
        p["design_supply_temperature_k"] - p["minimum_supply_temperature_k"]
    )
    return p["base_demand_w"] + space, supply


def delivered_heat(demand_w, inlet_k, required_k, return_k, flow, cp):
    """Derate output below required supply; cap by enthalpy flow."""
    fraction = max(
        0.0, min(1.0, (inlet_k - return_k) / (required_k - return_k))
    )
    return min(demand_w * fraction, max(0.0, flow * cp * (inlet_k - return_k)))
