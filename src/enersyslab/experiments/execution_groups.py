"""Explicit algebraic groups, independent of PathSim scheduling."""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import root

from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import ThermalJunction


@dataclass(frozen=True)
class TemperatureLaw:
    """Independent affine component with an optional analytical contract."""

    gain: float
    offset_k: float

    def evaluate(self, inlet_k):
        return self.gain * inlet_k + self.offset_k


class AlgebraicGroup:
    """Evaluate selected callbacks using direct elimination or SciPy.

    Components remain owned by the assembly. Both strategies must satisfy the
    same residual gate; a solver success flag never replaces physical checks.
    Optional numerical seeds never commit physical state and clear on reset.
    """

    def __init__(
        self,
        residual,
        direct,
        strategy="direct",
        *,
        tolerance_k=1e-10,
        alternative_starts=(),
        reuse_solution=False,
    ):
        if strategy not in ("direct", "root"):
            raise ValueError("Unknown algebraic strategy")
        self.residual, self.direct, self.strategy = residual, direct, strategy
        self.tolerance_k = tolerance_k
        self.alternative_starts = alternative_starts
        self.reuse_solution = reuse_solution
        self.reset()

    def reset(self):
        self.evaluations = self.solves = 0
        self.max_residual_k = 0.0
        self.previous = None
        self.retries = 0

    def solve(self, inputs, initial):
        def residual(value):
            self.evaluations += 1
            return np.asarray(self.residual(value, inputs), dtype=float)

        self.solves += 1
        starts = [initial]
        if self.reuse_solution and self.previous is not None:
            starts.insert(0, self.previous)
        starts.extend(self.alternative_starts)
        for start in starts:
            value = (
                self.direct(inputs)
                if self.strategy == "direct"
                else root(
                    residual, start, method="hybr", options={"xtol": 1e-10}
                ).x
            )
            error = residual(value)
            if (
                np.all(np.isfinite(error))
                and np.max(abs(error)) <= self.tolerance_k
            ):
                break
            self.retries += 1
        else:
            raise ValueError("Algebraic group did not converge")
        if self.reuse_solution:
            self.previous = np.array(value, copy=True)
        self.max_residual_k = max(self.max_residual_k, float(max(abs(error))))
        return value


class HeaderCircuit:
    """Two replaceable headers and temperature components; prescribed flows.

    The direct strategy eliminates only the declared affine component laws.
    All physical evaluations, including final conservation checks, use the
    existing ThermalJunction implementation in both numerical strategies.
    """

    def __init__(self, water, source=None, load=None, junction=None):
        self.source = source or TemperatureLaw(1, 12)
        self.load = load or TemperatureLaw(0.5, 151.575)
        self.junction = junction or ThermalJunction("water", water)

    def evaluate(self, interface, inputs):
        charge, discharge, upper, lower = inputs
        hot, cold = interface
        return two_header_storage(
            self.junction,
            charge,
            discharge,
            self.source.evaluate(cold),
            self.load.evaluate(hot),
            upper,
            lower,
        )

    def residual(self, interface, inputs):
        result = self.evaluate(interface, inputs)
        return (
            np.array(
                [
                    result.hot.mixed_temperature_k or 300.0,
                    result.cold.mixed_temperature_k or 300.0,
                ]
            )
            - interface
        )

    def direct(self, inputs):
        c, d, upper, lower = inputs
        if c == d == 0:
            return np.array([300.0, 300.0])
        # These are the mixing coefficients of the two supplied headers.
        a, b = c / max(c, d), d / max(c, d)
        source, load = self.source, self.load
        denominator = 1 - a * source.gain * b * load.gain
        if abs(denominator) < 1e-14:
            raise ValueError("Singular affine header subsystem")
        hot = (
            a * source.gain * (b * load.offset_k + max(a - b, 0) * lower)
            + a * source.offset_k
            + max(b - a, 0) * upper
        ) / denominator
        cold = b * load.evaluate(hot) + max(a - b, 0) * lower
        return np.array([hot, cold])

    def group(self, strategy):
        return AlgebraicGroup(self.residual, self.direct, strategy)
