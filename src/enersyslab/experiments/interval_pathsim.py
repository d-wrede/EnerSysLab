"""Thin transactional PathSim integration of the external thermal contract."""

import numpy as np
from pathsim.blocks import Block
from scipy.optimize import root

from enersyslab.experiments.interval_contract import ThermalIntervalModel


class IntervalCoordinator(Block):
    """Coordinate one external response with an injected memoryless assembly.

    The assembly returns held boundary, actual interface and independent net
    circuit power. It contains topology; ExternalTES
    does not. SciPy's existing root solver closes interval means. This is not
    a scheduler or an automatic strategy selector. No external LTE is claimed.
    """

    requires_candidate = True

    def __init__(
        self,
        external: ThermalIntervalModel,
        assembly,
        strategy,
        *,
        tolerance_k=1e-10,
    ):
        if strategy not in ("explicit-single", "iterative"):
            raise ValueError("Unknown coupling strategy")
        self.tolerance_k = tolerance_k
        super().__init__()
        # Opt into native buffer/step/revert lifecycle.
        self.initial_value = 0.0
        self.external, self.assembly, self.strategy = (
            external,
            assembly,
            strategy,
        )
        self.reset()

    def __len__(self):
        return 0  # Held data and private interval candidates.

    def reset(self):
        super().reset()
        self.external.reset()
        self.pending = None
        self.interface_signed_j = self.interface_absolute_j = 0.0
        self.circuit_interface_signed_j = np.zeros(0)
        self.circuit_interface_absolute_j = np.zeros(0)
        self.mass_residual_kg = 0.0
        self.throughput_j = self.storage_throughput_j = 0.0
        self.evaluations = self.iterations = 0
        self.maximum_temperature_residual_k = 0.0
        self.accepted = []
        self.boundaries = []

    def buffer(self, dt):
        super().buffer(dt)
        if self.pending is not None:
            self.external.discard(self.pending[0])
        self.pending = None

    def update(self, t):
        # Evaluation/rollback/initialization never advances the external model.
        observations = self.external.observe()
        energy, loss = self.external.energy_j, self.external.loss_j
        if self.pending is not None and t >= self.pending[0].end_time_s:
            candidate = self.pending[0]
            observations = candidate.endpoint_observations_k
            energy += sum(candidate.exchange.enthalpy_j)
            loss += candidate.exchange.loss_j
        self.outputs.update_from_array(
            [
                *observations,
                energy,
                loss,
            ]
        )

    def step(self, t, dt):
        if self.pending is not None:
            return True, 0.0, None
        observation = self.external.observe()
        initial = np.array(observation)
        explicit = self.strategy == "explicit-single"

        def evaluate(guess, advance):
            self.evaluations += 1
            boundary = self.assembly(guess, observation).boundary
            candidate = (
                self.external.trial(dt, boundary, explicit_single=explicit)
                if advance
                else None
            )
            withdrawal = (
                candidate.withdrawal_means_k if advance else observation
            )
            try:
                assembled = self.assembly(guess, withdrawal)
                return (
                    np.array(assembled.interface_k) - guess,
                    candidate,
                    assembled,
                )
            except Exception:
                self.external.discard(candidate)
                raise

        candidate = None
        try:

            def residual_only(guess):
                residual, trial, _ = evaluate(guess, not explicit)
                self.external.discard(trial)
                return residual

            solution = root(
                residual_only,
                initial,
                method="hybr",
                options={"xtol": 1e-10},
            )
            self.iterations += solution.nfev
            residual, candidate, assembled = evaluate(solution.x, True)
            if (
                not np.all(np.isfinite(residual))
                or max(abs(residual)) > self.tolerance_k
            ):
                raise ValueError("Interval interface did not converge")
            if assembled.member_powers_w:
                members = getattr(candidate, "members", (candidate,))
                if len(members) != len(
                    assembled.member_powers_w
                ) or not np.all(np.isfinite(assembled.member_powers_w)):
                    raise ValueError("Member power cardinality differs")
                for member, power in zip(
                    members, assembled.member_powers_w, strict=True
                ):
                    actual = sum(member.exchange.enthalpy_j)
                    expected = dt * power
                    if abs(actual - expected) > (
                        1e-3 + 1e-8 * max(abs(actual), abs(expected))
                    ):
                        raise ValueError(
                            "Member interface conservation gate failed"
                        )
            exchange = sum(candidate.exchange.enthalpy_j)
            powers = dt * np.asarray(assembled.powers_w)
            errors = dt * np.asarray(assembled.interface_residuals_w)
            if (
                powers.shape != errors.shape
                or not powers.size
                or not (
                    np.all(np.isfinite(powers)) and np.all(np.isfinite(errors))
                )
            ):
                raise ValueError("Invalid assembly interface exchange")
            if self.circuit_interface_signed_j.size and (
                errors.shape != self.circuit_interface_signed_j.shape
            ):
                raise ValueError("Assembly interface ordering changed")
            individual_tolerance = 1e-3 + 1e-8 * np.maximum(
                np.abs(powers), np.abs(powers + errors)
            )
            if np.any(np.abs(errors) > individual_tolerance):
                raise ValueError("Circuit interface conservation gate failed")
            power = sum(assembled.powers_w)
            mismatch = exchange - dt * power
            tolerance = 1e-3 + 1e-8 * max(abs(exchange), abs(dt * power))
            if abs(mismatch) > tolerance:
                raise ValueError("Interval interface conservation gate failed")
            self.maximum_temperature_residual_k = max(
                self.maximum_temperature_residual_k, float(max(abs(residual)))
            )
            self.pending = candidate, mismatch, errors, float(sum(abs(powers)))
        except Exception:
            self.external.discard(candidate)
            self.revert()
            raise
        return True, 0.0, None

    def prepare_sample(self, t, dt):
        """Prepare physical installation and accepted ledger increments."""
        if self.pending is None:
            return None
        candidate, mismatch, errors, throughput = self.pending
        if abs(candidate.end_time_s - t) > 1e-10:
            raise ValueError("External and PathSim endpoint times differ")
        physical = self.external.prepare_commit(candidate)
        signed = self.circuit_interface_signed_j
        absolute = self.circuit_interface_absolute_j
        if not signed.size:
            signed = np.zeros_like(errors)
            absolute = np.zeros_like(errors)
        return (
            candidate,
            physical,
            self.interface_signed_j + mismatch,
            self.interface_absolute_j + abs(mismatch),
            signed + errors,
            absolute + abs(errors),
            self.mass_residual_kg + abs(sum(candidate.exchange.mass_kg)),
            self.throughput_j + throughput,
            self.storage_throughput_j
            + abs(sum(candidate.exchange.enthalpy_j)),
            (t, dt, candidate.substeps),
            (
                t,
                dt,
                candidate.boundary.net_mass_flow_kg_per_s,
                candidate.boundary.inlet_temperature_k,
            ),
        )

    def install_sample(self, ready):
        if ready is None:
            return
        (
            candidate,
            physical,
            self.interface_signed_j,
            self.interface_absolute_j,
            self.circuit_interface_signed_j,
            self.circuit_interface_absolute_j,
            self.mass_residual_kg,
            self.throughput_j,
            self.storage_throughput_j,
            accepted,
            boundary,
        ) = ready
        self.external._install_commit(candidate, physical)
        self.accepted.append(accepted)
        self.boundaries.append(boundary)
        self.pending = None

    def sample(self, t, dt):
        self.install_sample(self.prepare_sample(t, dt))

    def revert(self):
        super().revert()
        self.discard_pending()

    def discard_pending(self):
        if self.pending is not None:
            self.external.discard(self.pending[0])
        self.pending = None
