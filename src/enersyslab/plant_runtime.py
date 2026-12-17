"""Shared PathSim graph construction and transactional plant acceptance.

Assemblies supply numerical blocks, not clocks. Only PathSim calls the barrier
at an accepted endpoint. Preparation must be read-only for committed state;
installation transfers prevalidated assignments without callbacks or solves.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pathsim.blocks import Block
from pathsim.solvers import RKBS32

from enersyslab.experiments.native_pathsim import AuditSimulation
from enersyslab.modular_config import (
    Layout,
    ModularConfiguration,
    RoutedLayout,
)


class AcceptanceParticipant(Protocol):
    """Private candidate lifecycle shared by storage and routed heat groups.

    Returned preparation data may reference private candidate state. It must
    contain all fallible computations and ledger increments. Installation may
    only transfer these assignments and append prepared accepted records.
    Discard drops candidates; it does not revert PathSim's integration engine.
    """

    requires_candidate: bool
    pending: object | None

    def prepare_sample(self, t: float, dt: float) -> object: ...
    def install_sample(self, ready: object) -> None: ...
    def discard_pending(self) -> None: ...


class AcceptanceBarrier(Block):
    """Prepare all candidates before installation."""

    _samples_outputs = True

    def __init__(self, participants):
        super().__init__()
        self.participants = tuple(participants)
        if len({id(p) for p in self.participants}) != len(self.participants):
            raise ValueError("Distinct acceptance participants required")

    def sample(self, t, dt):
        try:
            if (
                t > 0
                and dt > 0
                and any(
                    getattr(p, "requires_candidate", False)
                    and p.pending is None
                    for p in self.participants
                )
            ):
                raise ValueError("Missing plant interval candidate")
            prepared = tuple(
                p.prepare_sample(t, dt) for p in self.participants
            )
        except Exception:
            for participant in self.participants:
                participant.discard_pending()
            raise
        for participant, ready in zip(
            self.participants, prepared, strict=True
        ):
            participant.install_sample(ready)


def plant_simulation(blocks, connections, participants, scenario, audit):
    """Build one native graph and acceptance barrier."""
    simulation = AuditSimulation(
        [AcceptanceBarrier(participants), *blocks],
        connections,
        Solver=RKBS32,
        # PathSim 0.32.1 clips subsequent adaptive steps to the run endpoint,
        # but its initial configured step is used without that clipping.
        dt=min(scenario.max_dt_s, scenario.duration_s),
        dt_max=scenario.max_dt_s,
        tolerance_lte_abs=1e-8,
        tolerance_lte_rel=1e-8,
        log=False,
    )
    simulation.audit = audit
    return simulation


@dataclass
class AssemblyRuntime:
    """Numerical graph contribution with an existing result view."""

    view: object
    blocks: list
    connections: list
    participants: tuple[AcceptanceParticipant, ...]
    audit: object


@dataclass
class PlantRuntime:
    config: ModularConfiguration
    simulation: AuditSimulation
    assemblies: dict[str, AssemblyRuntime]

    def run(self):
        # Release only this runtime's previous preparation; external consumers
        # retain their own references to older results.
        self.result_bundle = None
        self.thermal_diagnostic_traces = None
        self.thermal_diagnostic_report = None
        self.simulation.reset()
        initial = {
            name: part.view.initial_energies()
            for name, part in self.assemblies.items()
            if isinstance(self.config.plant.assemblies[name], Layout)
        }
        self.simulation.run(self.config.scenario.duration_s, reset=False)
        results = {
            name: (
                part.view.result(initial[name])
                if name in initial
                else part.view.result()
            )
            for name, part in self.assemblies.items()
        }
        result = dict(
            result_version="2.0",
            units="SI",
            passed=all(r["passed"] for r in results.values()),
            accepted_intervals=next(iter(results.values()))[
                "accepted_intervals"
            ],
            rejected_attempts=sum(not a[0] for a in self.simulation.attempts),
            assemblies=results,
            numerical_settings=self.numerical_settings(),
        )

        from enersyslab.modular_results import prepare_routed

        self.result_bundle = prepare_routed(self, result)
        self.thermal_diagnostic_report = self.result_bundle.documents[
            "thermal_metrics.json"
        ]
        self.thermal_diagnostic_traces = self.result_bundle.traces
        result["thermal_metrics"] = self.result_bundle.documents[
            "thermal_metrics.json"
        ]
        return result

    def numerical_settings(self):
        """Expose resolved settings, including fixed adapter tolerances."""
        return dict(
            profile=self.config.scenario.numerical_profile,
            max_dt_s=self.config.scenario.max_dt_s,
            pathsim_absolute_tolerance=1e-8,
            pathsim_relative_tolerance=1e-8,
            conservation_absolute_j=1e-3,
            conservation_relative=1e-8,
            approximate_interface_budget=(
                self.config.scenario.routed_numerics.interface_power_budget_w
                > 0
            ),
            routed_numerics=self.config.scenario.routed_numerics.model_dump(),
            routed_numerics_applies_to=[
                name
                for name, layout in self.config.plant.assemblies.items()
                if isinstance(layout, RoutedLayout)
            ],
            pathsim_algebraic_tolerance=self.simulation.tolerance_fpi,
            recording="every accepted interval, actual time and dt",
            execution_groups=[
                dict(
                    **g.model_dump(exclude_none=True),
                    effective_temperature_tolerance_k=(
                        g.temperature_tolerance_k or 1e-10
                    )
                    if (
                        (g.kind == "interval" and g.strategy != "analytic")
                        or any(
                            isinstance(a, Layout) and a.hot in g.members
                            for a in self.config.plant.assemblies.values()
                        )
                    )
                    else None,
                )
                for g in self.config.plant.execution_groups
            ],
        )

    def export(self, output):
        from enersyslab.result_processing import check_export_directory

        check_export_directory(output, self.config.scenario.result_export)
        # The common snapshot uses canonical SI and schema 0.1 throughout;
        # identity mappings are preserved without interpreting ID suffixes.
        result = self.run()
        path = Path(output)
        path.mkdir(parents=True, exist_ok=True)
        (path / "modular_configuration.json").write_text(
            json.dumps(self.config.model_dump(), indent=2) + "\n"
        )
        from enersyslab.result_processing import summary_result

        saved = (
            result
            if self.config.scenario.result_export.profile == "full"
            else summary_result(result)
        )
        (path / "modular_result.json").write_text(
            json.dumps(saved, indent=2) + "\n"
        )
        from enersyslab.modular_results import export_routed

        export_routed(self, result, path)
        from enersyslab.result_processing import render_requested

        render_requested(self, path)
        return result


def build_plant(configuration):
    from enersyslab.heat_supply_runtime import build_supply_assembly
    from enersyslab.modular_runtime import build_solar_assembly
    from enersyslab.routed_assembly import build_routed_assembly

    config = ModularConfiguration.model_validate(configuration.model_dump())
    parts = {}
    for name, layout in config.plant.assemblies.items():
        if isinstance(layout, RoutedLayout):
            parts[name] = build_routed_assembly(config, name)
            continue
        builder = (
            build_solar_assembly
            if isinstance(layout, Layout)
            else build_supply_assembly
        )
        parts[name] = builder(config.assembly_configuration(name))
    simulation = plant_simulation(
        [block for part in parts.values() for block in part.blocks],
        [link for part in parts.values() for link in part.connections],
        tuple(p for part in parts.values() for p in part.participants),
        config.scenario,
        lambda: tuple(part.audit() for part in parts.values()),
    )
    for part in parts.values():
        part.view.simulation = simulation
    return PlantRuntime(config, simulation, parts)
