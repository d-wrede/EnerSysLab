"""Joint external execution group with a prepare-before-install barrier.

The audited TES and analytic-buffer adapters are supported. PathSim
acceptance is atomic with respect to validation failures; process crashes and
concurrent access are outside the contract.
"""

from dataclasses import dataclass

from enersyslab.analytic_buffer import AnalyticBuffer
from enersyslab.experiments.external_interval import ExternalTES
from enersyslab.experiments.interval_contract import Exchange, GroupBoundary


@dataclass
class GroupCandidate:
    members: tuple
    boundary: GroupBoundary

    @property
    def end_time_s(self):
        return self.members[0].end_time_s

    @property
    def endpoint_observations_k(self):
        return tuple(
            v for c in self.members for v in c.endpoint_observations_k
        )

    @property
    def withdrawal_means_k(self):
        return tuple(v for c in self.members for v in c.withdrawal_means_k)

    @property
    def substeps(self):
        return sum(c.substeps for c in self.members)

    @property
    def exchange(self):
        return Exchange(
            tuple(v for c in self.members for v in c.exchange.mass_kg),
            tuple(v for c in self.members for v in c.exchange.enthalpy_j),
            sum(c.exchange.loss_j for c in self.members),
        )


class IntervalGroup:
    """Compose independent models into one joint residual and acceptance unit.

    Logical members remain independent of topology and PathSim. The assembly
    must gate each member's component and inter-model exchange separately.
    No external candidate is published as a PathSim signal.
    """

    def __init__(self, members):
        self.members = tuple(members)
        if (
            not self.members
            or len({id(m) for m in self.members}) != len(self.members)
            or any(
                type(m) not in (ExternalTES, AnalyticBuffer)
                for m in self.members
            )
        ):
            raise ValueError("Distinct audited storage adapters required")

    @property
    def energy_j(self):
        return sum(m.energy_j for m in self.members)

    @property
    def loss_j(self):
        return sum(m.loss_j for m in self.members)

    @property
    def copies(self):
        return sum(m.copies for m in self.members)

    @property
    def advances(self):
        return sum(m.advances for m in self.members)

    @property
    def internal_substeps(self):
        return sum(m.internal_substeps for m in self.members)

    def fingerprint(self):
        return tuple(m.fingerprint() for m in self.members)

    def reset(self):
        for member in self.members:
            member.reset()

    def observe(self):
        return tuple(v for m in self.members for v in m.observe())

    def trial(self, dt, boundary, *, explicit_single=False):
        if len(boundary.members) != len(self.members):
            raise ValueError("Boundary/member cardinality differs")
        candidates = []
        try:
            for member, held in zip(
                self.members, boundary.members, strict=True
            ):
                candidates.append(
                    member.trial(dt, held, explicit_single=explicit_single)
                )
            if (
                max(c.end_time_s for c in candidates)
                - min(c.end_time_s for c in candidates)
                > 1e-10
            ):
                raise ValueError("Joint endpoint times differ")
        except Exception:
            for member, candidate in zip(
                self.members, candidates, strict=False
            ):
                member.discard(candidate)
            raise
        return GroupCandidate(tuple(candidates), boundary)

    def prepare_commit(self, candidate):
        if len(candidate.members) != len(self.members):
            raise ValueError("Candidate/member cardinality differs")
        if (
            max(c.end_time_s for c in candidate.members)
            - min(c.end_time_s for c in candidate.members)
            > 1e-10
        ):
            raise ValueError("Joint endpoint times differ")
        # All potentially failing computations precede every physical write.
        try:
            prepared = tuple(
                m.prepare_commit(c)
                for m, c in zip(self.members, candidate.members, strict=True)
            )
        except Exception:
            for trial in candidate.members:
                trial.active = False
            raise
        return prepared

    def _install_commit(self, candidate, prepared):
        for member, trial, ready in zip(
            self.members, candidate.members, prepared, strict=True
        ):
            member._install_commit(trial, ready)

    def commit(self, candidate):
        self._install_commit(candidate, self.prepare_commit(candidate))

    def discard(self, candidate):
        if candidate is not None:
            for member, trial in zip(
                self.members, candidate.members, strict=True
            ):
                member.discard(trial)
