"""Experimental receiver-independent solar operation; all quantities are SI.

No routing, scheduling, integration or mutable controller state belongs here.
The bounded search resolves sampled feasible regions, not arbitrary hidden
islands or discontinuities. See docs/solar_operating_point_investigation.md.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from math import isclose, isfinite, nextafter
from types import MappingProxyType
from typing import Protocol

import numpy as np
from scipy.optimize import bisect, brentq, minimize_scalar

from enersyslab.models import collector_effective_irradiance, collector_outlet
from enersyslab.pipes import ThermalPipe


class CollectorModel(Protocol):
    """Prescribed positive-flow heating model: return outlet K and useful W."""

    def evaluate(self, irradiance, inlet_k, ambient_k, mass_flow, cp): ...


@dataclass(frozen=True)
class NativeCollector:
    """Immutable snapshot of existing validated collector parameters.

    Use existing SolarParameters/QuadraticSolarParameters validation at the
    configuration boundary. This adapter adds no registry or physical ports.
    """

    parameters: Mapping[str, object]

    def __post_init__(self):
        parameters = dict(self.parameters)
        if parameters.get("iam_table") is not None:
            parameters["iam_table"] = tuple(
                map(tuple, parameters["iam_table"])
            )
        object.__setattr__(self, "parameters", MappingProxyType(parameters))

    def evaluate(self, irradiance, inlet_k, ambient_k, mass_flow, cp):
        return collector_outlet(
            self.parameters, irradiance, inlet_k, ambient_k, mass_flow, cp
        )

    def target_flow(self, irradiance, inlet_k, ambient_k, target_k, cp):
        """Exact unpiped flow; legacy b0 cases retain numerical search."""
        p = self.parameters
        if target_k <= inlet_k:
            return None
        if "eta_0" not in p:
            _, power = self.evaluate(irradiance, inlet_k, ambient_k, 1.0, cp)
        elif p.get("iam_b0") is None:
            effective = collector_effective_irradiance(p, irradiance)
            if effective <= 0:
                return 0.0
            delta = (inlet_k + target_k) / 2 - ambient_k
            power = p["reference_area_m2"] * max(
                0.0,
                p["eta_0"] * effective
                - p["a1_w_per_m2_k"] * delta
                - p["a2_w_per_m2_k2"] * delta**2,
            )
        else:
            return None
        return power / (cp * (target_k - inlet_k))


@dataclass(frozen=True)
class OperatingInputs:
    irradiance_w_per_m2: float
    ambient_temperature_k: float
    return_temperature_k: float
    required_temperature_k: float
    minimum_mass_flow_kg_per_s: float
    maximum_mass_flow_kg_per_s: float
    maximum_temperature_k: float
    specific_heat_j_per_kg_k: float = 4180.0

    def __post_init__(self):
        if not all(isfinite(x) for x in vars(self).values()):
            raise ValueError("Operating inputs must be finite")
        if self.irradiance_w_per_m2 < 0 or any(
            v <= 0 for k, v in vars(self).items() if k != "irradiance_w_per_m2"
        ):
            raise ValueError("Require positive temperatures, cp and flows")
        if self.minimum_mass_flow_kg_per_s > self.maximum_mass_flow_kg_per_s:
            raise ValueError("Minimum flow exceeds maximum")


@dataclass(frozen=True)
class SolverOptions:
    flow_absolute_tolerance_kg_per_s: float = 1e-13
    flow_relative_tolerance: float = 1e-12
    temperature_reserve_k: float = 1e-10
    scan_points: int = 65
    maximum_iterations: int = 100

    def __post_init__(self):
        for value in (
            self.flow_absolute_tolerance_kg_per_s,
            self.flow_relative_tolerance,
            self.temperature_reserve_k,
        ):
            if not isfinite(value) or value <= 0:
                raise ValueError("Solver tolerances must be finite and > 0")
        if self.flow_relative_tolerance < 4 * np.finfo(float).eps:
            raise ValueError("Relative tolerance is below SciPy's minimum")
        if (
            not isinstance(self.scan_points, int)
            or self.scan_points < 3
            or not isinstance(self.maximum_iterations, int)
            or self.maximum_iterations < 1
        ):
            raise ValueError("Require >= 3 scan points and >= 1 iterations")


@dataclass(frozen=True)
class NumericalDiagnostics:
    method: str
    collector_evaluations: int
    pipe_evaluations: int
    root_iterations: int
    fallbacks: int
    root_converged: bool | None
    temperature_residual_k: float | None
    feasible_regions: int
    search_scope: str
    scalar_residual_evaluations: int = 0


@dataclass(frozen=True)
class OperatingPoint:
    mass_flow_kg_per_s: float
    collector_inlet_temperature_k: float | None
    collector_outlet_temperature_k: float | None
    delivered_temperature_k: float | None
    collector_power_w: float
    delivered_power_w: float
    return_pipe_loss_w: float
    supply_pipe_loss_w: float
    curtailed_power_w: float
    feasible: bool
    limiting_constraint: str
    diagnostics: NumericalDiagnostics


@dataclass(frozen=True)
class SolarCircuit:
    collector: CollectorModel
    supply_pipe: ThermalPipe | None = None
    return_pipe: ThermalPipe | None = None

    def solve(self, inputs: OperatingInputs, options=SolverOptions()):
        """Select highest resolved feasible flow, with strict admission.

        Clipping represents ideal source curtailment, not unaccounted cooling.
        An infeasible result has zero transported power and no temperatures.
        """
        i = inputs
        cp = i.specific_heat_j_per_kg_k
        lo, hi = i.minimum_mass_flow_kg_per_s, i.maximum_mass_flow_kg_per_s
        evaluations = pipes = iterations = fallbacks = 0
        converged = None
        cache = {}
        method, scope, regions = "bounds", "upper_bound", 0

        def evaluate(mass):
            nonlocal evaluations, pipes
            if mass in cache:
                return cache[mass]
            inlet, back_loss = i.return_temperature_k, 0.0
            if self.return_pipe:
                inlet, back_loss = self.return_pipe.evaluate(inlet, mass, cp)
                pipes += 1
            raw, potential = self.collector.evaluate(
                i.irradiance_w_per_m2,
                inlet,
                i.ambient_temperature_k,
                mass,
                cp,
            )
            evaluations += 1
            if (
                not all(isfinite(x) for x in (raw, potential))
                or raw < inlet
                or potential < 0
                or not isclose(
                    potential,
                    mass * cp * (raw - inlet),
                    rel_tol=1e-10,
                    abs_tol=1e-7,
                )
            ):
                raise ValueError("Invalid heating collector response")
            # Never turn the heating-only collector into an active cooler.
            outlet = max(inlet, min(i.maximum_temperature_k, raw))
            power = mass * cp * (outlet - inlet)
            delivered, loss = outlet, 0.0
            if self.supply_pipe:
                delivered, loss = self.supply_pipe.evaluate(outlet, mass, cp)
                pipes += 1
            net = mass * cp * (delivered - i.return_temperature_k)
            feasible = (
                outlet <= i.maximum_temperature_k
                and delivered >= i.required_temperature_k
                and net > 0
                and power > 0
            )
            point = (
                inlet,
                outlet,
                delivered,
                power,
                net,
                back_loss,
                loss,
                max(0.0, potential - power),
                feasible,
            )
            if not all(isfinite(x) for x in point[:-1]):
                raise ValueError("Nonfinite collector/circuit response")
            cache[mass] = point
            return point

        def result(mass, reason):
            p = evaluate(mass) if mass else None
            diagnostic = NumericalDiagnostics(
                method,
                evaluations,
                pipes,
                iterations,
                fallbacks,
                converged,
                p[2] - i.required_temperature_k if p else None,
                regions,
                scope,
            )
            if p is None:
                return OperatingPoint(
                    0.0,
                    None,
                    None,
                    None,
                    0.0,
                    0.0,
                    0.0,
                    0.0,
                    0.0,
                    False,
                    reason,
                    diagnostic,
                )
            return OperatingPoint(
                mass,
                *p[:3],
                p[3],
                p[4],
                p[5],
                p[6],
                p[7],
                p[8],
                reason,
                diagnostic,
            )

        if evaluate(hi)[8]:
            regions = 1
            return result(hi, "maximum_flow")
        if (
            isinstance(self.collector, NativeCollector)
            and i.irradiance_w_per_m2 == 0
        ):
            return result(0, "no_irradiance")
        if lo == hi:
            return result(0, "fixed_flow_infeasible")
        lossless = all(
            p is None or p.length_m * p.linear_loss_w_per_m_k == 0
            for p in (self.supply_pipe, self.return_pipe)
        )
        if (
            lossless
            and isinstance(self.collector, NativeCollector)
            and i.return_temperature_k >= i.ambient_temperature_k
            and i.required_temperature_k <= i.maximum_temperature_k
        ):
            mass = self.collector.target_flow(
                i.irradiance_w_per_m2,
                i.return_temperature_k,
                i.ambient_temperature_k,
                i.required_temperature_k,
                cp,
            )
            if mass is not None and "eta_0" not in self.collector.parameters:
                evaluations += 1  # target_flow evaluated native linear power.
            if mass is not None:
                method, scope = "analytical", "native_nonnegative_lift"
                if lo <= mass <= hi:
                    for candidate in (mass, nextafter(mass, lo)):
                        if evaluate(candidate)[8]:
                            regions = 1
                            return result(candidate, "delivery_temperature")
                return result(0, "no_feasible_flow")

        method, scope = "scan+brentq", "sampled_regions"
        # Combine logarithmic and uniform grids to resolve both low-flow pipe
        # attenuation and high-flow temperature boundaries. Refine sampled
        # local maxima with the established bounded scalar optimizer.
        grid = sorted(
            set(np.linspace(lo, hi, options.scan_points))
            | set(np.geomspace(lo, hi, options.scan_points))
        )
        for mass in grid:
            evaluate(mass)
        for a, b, c in zip(grid, grid[1:], grid[2:], strict=False):
            if evaluate(b)[2] > max(evaluate(a)[2], evaluate(c)[2]):
                peak = minimize_scalar(
                    lambda m: -evaluate(m)[2],
                    bounds=(a, c),
                    method="bounded",
                    options={
                        "xatol": options.flow_absolute_tolerance_kg_per_s,
                        "maxiter": options.maximum_iterations,
                    },
                )
                evaluate(float(peak.x))
        samples = sorted(cache)
        previous = False
        for mass in samples:
            active = evaluate(mass)[8]
            regions += int(active and not previous)
            previous = active
        feasible = [m for m in samples if evaluate(m)[8]]
        if not feasible:
            return result(0, "no_resolved_feasible_flow")
        lower = max(feasible)
        upper = min(m for m in samples if m > lower)
        # Keep all decisions outside the scalar residual. A converged root is
        # independently checked for admission, positive power and outlet cap.
        target = i.required_temperature_k + options.temperature_reserve_k
        if evaluate(lower)[2] <= target:
            return result(lower, "resolved_boundary")
        residual = lambda m: evaluate(m)[2] - target  # noqa: E731
        for solver in (brentq, bisect):
            try:
                root, info = solver(
                    residual,
                    lower,
                    upper,
                    xtol=options.flow_absolute_tolerance_kg_per_s,
                    rtol=options.flow_relative_tolerance,
                    maxiter=options.maximum_iterations,
                    full_output=True,
                    disp=False,
                )
                iterations += max(0, info.iterations)
                converged = bool(info.converged)
                if converged and evaluate(root)[8]:
                    return result(root, "delivery_temperature")
            except (ValueError, RuntimeError):
                converged = False
            if solver is brentq:
                fallbacks += 1
                method = "scan+bisect"
        return result(lower, "sampled_feasible_fallback")


@dataclass(frozen=True)
class LocalControllerConfig:
    startup_reserve_k: float = 2.0
    shutdown_reserve_k: float = 0.0

    def __post_init__(self):
        if (
            not all(isfinite(v) for v in vars(self).values())
            or not 0 <= self.shutdown_reserve_k <= self.startup_reserve_k
        ):
            raise ValueError(
                "Require 0 <= shutdown reserve <= startup reserve"
            )


@dataclass(frozen=True)
class ControllerState:
    running: bool = False


@dataclass(frozen=True)
class SolarDecision:
    """Trial value; commit by replacing the caller-owned committed state.

    Discard by dropping this value. The runtime must commit it atomically with
    the physical interval that used it; no implicit commit or clock exists.
    """

    operating_point: OperatingPoint | None
    next_state: ControllerState
    reason: str


@dataclass(frozen=True)
class LocalSolarController:
    config: LocalControllerConfig = LocalControllerConfig()

    def decide(self, circuit, observation, state, *, permitted=True):
        if not permitted:
            return SolarDecision(None, ControllerState(), "not_permitted")
        reserve = (
            self.config.shutdown_reserve_k
            if state.running
            else self.config.startup_reserve_k
        )
        point = circuit.solve(
            replace(
                observation,
                required_temperature_k=observation.required_temperature_k
                + reserve,
            )
        )
        return SolarDecision(
            point, ControllerState(point.feasible), point.limiting_constraint
        )
