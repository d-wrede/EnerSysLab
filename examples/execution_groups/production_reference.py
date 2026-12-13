"""Joint fixture evaluated by the unchanged production damped Newton method.

This test/benchmark adapter only composes two production four-port residuals.
It is not a second solver or a production-runtime modification.
"""

import numpy as np

from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage
from enersyslab.experiments.native_pathsim import WATER


class ProductionJointReference(TwoCircuitStorage):
    """Use the production Newton implementation on a four-variable residual."""

    def __init__(self, transfer=1.0, solver="implicit"):
        parameters = dict(
            volume_m3=1,
            height_m=2,
            layers=6,
            charge_in_height_m=2,
            charge_out_height_m=0,
            discharge_in_height_m=0,
            discharge_out_height_m=2,
            ua_w_per_k=0,
            effective_conductivity_w_per_m_k=0.6,
            advection_scheme="upwind",
            loss_model="constant_ambient",
        )
        initial = np.linspace(60, 30, 6) + 273.15
        self.transfer = transfer
        self.joint_outlets = np.array([303.15, 333.15, 303.15, 333.15])

        def boundary_first(t, top, outlets):
            c1, h1, c2, h2 = self.joint_outlets
            source = 3 * 4180 * 12
            exchange = transfer * 4180 * (h1 - c2)
            return (
                (source, 0, exchange, exchange, 0),
                ((3, c1 + 12), (transfer, c2)),
                0,
            )

        def boundary_second(t, top, outlets):
            c1, h1, c2, h2 = self.joint_outlets
            cold = 303.15 + 0.5 * (h2 - 303.15)
            exchange = transfer * 4180 * (h1 - c2)
            load = 0.5 * 4180 * (h2 - cold)
            return (
                (exchange, 0, load, load, 0),
                ((transfer, h1), (0.5, cold)),
                0,
            )

        self.other = TwoCircuitStorage(
            parameters, WATER, initial, 293.15, boundary_second
        )
        super().__init__(parameters, WATER, initial, 293.15, boundary_first)
        self.model.config.solver = self.other.model.config.solver = solver

    def interval_outlets(self):
        return np.concatenate(
            (super().interval_outlets(), self.other.interval_outlets())
        )

    def evaluate_interval(self, outlets, dt):
        self.joint_outlets = outlets
        first, trial = super().evaluate_interval(outlets[:2], dt)
        second, self.other_trial = self.other.evaluate_interval(
            outlets[2:], dt
        )
        return np.concatenate((first, second)), trial

    def coupling_capacity_rates(self, trial):
        return np.array([3, self.transfer, self.transfer, 0.5]) * 4180

    def trial_layers(self, dt):
        self.buffer(dt)
        self.other.buffer(dt)
        self.step(0, dt)
        return (
            np.array(
                [
                    self.candidate.state.temperatures,
                    self.other_trial[1].state.temperatures,
                ]
            )
            + 273.15
        )
