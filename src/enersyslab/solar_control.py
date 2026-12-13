"""Pure sampled solar control, independent of plant fidelity and execution.

All values use SI. Observation temperatures are instantaneous sensor values;
interval-mean returns used by a coupling residual are not controller ticks.
"""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class SolarObservation:
    irradiance_w_per_m2: float
    estimated_power_w: float
    return_temperature_k: float
    supply_temperature_k: float
    required_temperature_k: float
    permitted: bool = True

    def __post_init__(self):
        values = tuple(vars(self).values())[:-1]
        if not all(isfinite(x) for x in values) or min(values[2:]) <= 0:
            raise ValueError("Invalid instantaneous solar observation")
        if min(values[:2]) < 0:
            raise ValueError("Irradiance and estimated power must be >= 0")


@dataclass(frozen=True)
class SampledSolarConfig:
    strategy: str = "feedforward_pi"
    minimum_flow_kg_per_s: float = 0.01
    maximum_flow_kg_per_s: float = 2.0
    proportional_kg_per_s_k: float = 0.002
    integral_kg_per_s_k_s: float = 0.000002
    target_reserve_k: float = 5.0
    on_irradiance_w_per_m2: float = 150.0
    off_irradiance_w_per_m2: float = 100.0
    startup_reserve_k: float = 2.0

    def __post_init__(self):
        if self.strategy not in (
            "feedforward",
            "pi",
            "feedforward_pi",
            "differential",
        ):
            raise ValueError("Unknown solar control strategy")
        if not all(
            isfinite(v) and v >= 0
            for k, v in vars(self).items()
            if k != "strategy"
        ):
            raise ValueError("Controller parameters must be finite and >= 0")
        if not 0 < self.minimum_flow_kg_per_s <= self.maximum_flow_kg_per_s:
            raise ValueError("Invalid flow bounds")
        if self.off_irradiance_w_per_m2 >= self.on_irradiance_w_per_m2:
            raise ValueError("Require off irradiance < on irradiance")


@dataclass(frozen=True)
class SampledSolarState:
    mode: str = "OFF"
    integral_kg_per_s: float = 0.0
    mass_flow_kg_per_s: float = 0.0


@dataclass(frozen=True)
class SampledSolarController:
    config: SampledSolarConfig = SampledSolarConfig()

    def decide(self, observation, state, sample_period_s, cp=4180.0):
        """Return a candidate; no mutation, scheduler or inverse flow search.

        Higher outlet temperature increases flow. Conditional integration
        blocks windup at either actuator limit. WARMUP is a physical bypass
        request only for a model with inventory; stationary adapters must use
        strict admission at the prescribed flow and stop on failed admission.
        """
        if not all(isfinite(x) and x > 0 for x in (sample_period_s, cp)):
            raise ValueError("Require positive finite sample period and cp")
        c, o = self.config, observation
        threshold = (
            c.off_irradiance_w_per_m2
            if state.mode != "OFF"
            else c.on_irradiance_w_per_m2
        )
        if o.irradiance_w_per_m2 < threshold:
            return SampledSolarState()
        target = o.required_temperature_k + c.target_reserve_k
        lift = max(target - o.return_temperature_k, 1.0)
        ff = o.estimated_power_w / (cp * lift)
        error = o.supply_temperature_k - target
        if c.strategy == "differential":
            # Track an externally required temperature lift; no hidden 10 K
            # target that could admit water below the receiver requirement.
            error = (o.supply_temperature_k - o.return_temperature_k) - lift
        base = (
            ff
            if c.strategy in ("feedforward", "feedforward_pi")
            else ((c.minimum_flow_kg_per_s + c.maximum_flow_kg_per_s) / 2)
        )
        integral = state.integral_kg_per_s
        feedback = c.strategy != "feedforward"
        proportional = c.proportional_kg_per_s_k * error if feedback else 0
        raw = base + proportional + integral
        increment = c.integral_kg_per_s_k_s * error * sample_period_s
        if feedback and (
            c.minimum_flow_kg_per_s <= raw <= c.maximum_flow_kg_per_s
            or raw > c.maximum_flow_kg_per_s
            and increment < 0
            or raw < c.minimum_flow_kg_per_s
            and increment > 0
        ):
            integral += increment
        flow = min(
            c.maximum_flow_kg_per_s,
            max(c.minimum_flow_kg_per_s, base + proportional + integral),
        )
        reserve = c.startup_reserve_k if state.mode != "DELIVERY" else 0.0
        mode = (
            "DELIVERY"
            if (
                o.permitted
                and o.supply_temperature_k
                >= (o.required_temperature_k + reserve)
            )
            else "WARMUP"
        )
        return SampledSolarState(mode, integral, flow)
