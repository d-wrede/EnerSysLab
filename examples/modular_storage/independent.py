"""Small independent-stream reference; run with uv --extra tes-1d.

The existing C3a YAML supplies validated physical designs only. This Python
assembly demonstrates capabilities awaiting central C3c.4 YAML integration.
"""

import json
from pathlib import Path

from pathsim.blocks import ODE
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.experiments.external_interval import Design, ExternalTES
from enersyslab.experiments.interval_group import IntervalGroup
from enersyslab.experiments.interval_pathsim import IntervalCoordinator
from enersyslab.experiments.native_pathsim import WATER, AuditSimulation
from enersyslab.experiments.storage_interfaces import (
    IndependentStorageAssembly,
    StorageEnvironment,
    StorageStreams,
)
from enersyslab.junctions import ThermalJunction
from enersyslab.modular_config import load_modular
from enersyslab.weather import WeatherHour, WeatherProvider


def streams_at(time_s):
    """PTES only, buffer only, opposing duties, reversal, and equal bypass."""
    phases = (
        ((0.3, 0), (0, 0)),
        ((0, 0), (0.2, 0)),
        ((0.3, 0), (0, 0.1)),
        ((0.1, 0.3), (0.25, 0.05)),
        ((0.2, 0.2), (0, 0)),
    )
    return tuple(
        StorageStreams(charge, 353.15, discharge, 293.15)
        for charge, discharge in phases[min(int(time_s // 10), 4)]
    )


def models():
    config = load_modular(Path(__file__).with_name("coupled.yaml"))
    members = []
    for name in config.plant.layout.stores:
        p = dict(config.plant.components[name].parameters)
        if name == "buffer":
            # Synthetic five-litre fixture exercises actual internal substeps.
            p["volume_m3"] = 0.005
        state = config.scenario.initial_state[name]
        inputs = config.scenario.storage_inputs[name]
        members.append(
            ExternalTES(
                Design(
                    volume_m3=p["volume_m3"],
                    height_m=p["height_m"],
                    layers=p["layers"],
                    parameters=p,
                    initial_temperatures_k=tuple(state.temperatures_k),
                    ambient_temperature_k=inputs.ambient_temperature_k,
                    ground_temperature_k=state.ground_temperature_k,
                    far_ground_temperature_k=inputs.far_ground_temperature_k,
                )
            )
        )
    return members


class ReferenceCoordinator(IntervalCoordinator):
    """Sample pure forcing at the native buffer hook, once per attempt."""

    def __init__(self, group, environments):
        self.environments = environments
        super().__init__(group, None, "iterative")

    def reset(self):
        super().reset()
        self.history = []

    def buffer(self, dt):
        super().buffer(dt)
        time_s = self.external.members[0].state.time
        self.assembly = IndependentStorageAssembly(
            (ThermalJunction("water", WATER),) * len(self.external.members),
            streams_at(time_s),
            tuple(e.at(time_s) for e in self.environments),
        )

    def sample(self, t, dt):
        if self.pending is None:
            return
        candidate = self.pending[0]
        circuit_energies = []
        for streams, junction, member in zip(
            self.assembly.streams,
            self.assembly.junctions,
            candidate.members,
            strict=True,
        ):
            result = streams.evaluate(junction, member.withdrawal_means_k)
            circuit_energies.append(
                (dt * result.charge_power_w, -dt * result.discharge_power_w)
            )
        row = dict(
            time_s=t,
            dt_s=dt,
            ambient_k=self.assembly.ambient_temperatures_k,
            net_flows=candidate.boundary.net_mass_flow_kg_per_s,
            member_port_j=[
                sum(c.exchange.enthalpy_j) for c in candidate.members
            ],
            port_mass_kg=[c.exchange.mass_kg for c in candidate.members],
            port_enthalpy_j=[c.exchange.enthalpy_j for c in candidate.members],
            circuit_energy_j=circuit_energies,
            withdrawal_k=candidate.withdrawal_means_k,
            endpoint_k=candidate.endpoint_observations_k,
        )
        super().sample(t, dt)
        self.history.append(row)


def build(*, reject=False):
    weather = WeatherProvider(
        tuple(
            WeatherHour(i * 3600, (i + 1) * 3600, i * 3600 + 1800, t, 0, 0)
            for i, t in enumerate((273.15, 293.15, 283.15))
        )
    )
    group = IntervalGroup(models())
    block = ReferenceCoordinator(
        group,
        (StorageEnvironment(weather=weather, weather_offset_s=3590),) * 2,
    )
    blocks = [block]
    if reject:
        blocks.append(ODE(lambda x, u, t: -x, 1.0))
    simulation = AuditSimulation(
        blocks,
        events=[Schedule(t_start=10, t_period=10, func_act=lambda t: None)],
        Solver=RKBS32,
        dt=5,
        dt_max=5,
        tolerance_lte_abs=1e-6,
        tolerance_lte_rel=1e-6,
        log=False,
    )
    simulation.audit = lambda: (
        group.fingerprint(),
        tuple(block.accepted),
        block.interface_absolute_j,
    )
    return simulation, block


def run():
    simulation, block = build()
    initial = [
        m.model.get_stored_energy(m.state) for m in block.external.members
    ]
    simulation.run(50)
    balances = [
        m.model.get_stored_energy(m.state) - start - m.energy_j + m.loss_j
        for m, start in zip(block.external.members, initial, strict=True)
    ]
    ptes = block.external.members[0]
    air, transfer, stored, far, *_ = ptes.model.config.loss_model.observations(
        ptes.state.loss_state, ptes.loss_j
    )
    ground_residual = ptes.loss_j - air - stored - far
    if max(map(abs, [*balances, ground_residual])) > 1e-3:
        raise ValueError("Independent inventory conservation gate failed")
    return dict(
        accepted_intervals=len(block.accepted),
        water_residuals_j=balances,
        interface_absolute_j=block.interface_absolute_j,
        circuit_interface_absolute_j=block.circuit_interface_absolute_j.tolist(),
        ptes_ground=dict(
            air_loss_j=air,
            ground_transfer_j=transfer,
            ground_stored_j=stored,
            ground_far_j=far,
            residual_j=ground_residual,
        ),
        history=block.history,
    )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
