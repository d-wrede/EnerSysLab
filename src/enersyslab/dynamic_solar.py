"""Conservative lumped solar physics, independent of PathSim; SI units.

The collector temperature is its mixed fluid/absorber temperature, so its
steady limit differs from a mean-inlet/outlet tested collector curve. Capacity
must include absorber and fluid. Pipes are tanks in series, not plug flow.
"""

from dataclasses import dataclass
from math import isfinite

import numpy as np


@dataclass(frozen=True)
class DynamicCollector:
    area_m2: float
    eta_0: float
    a1_w_per_m2_k: float
    a2_w_per_m2_k2: float
    capacity_j_per_k: float

    def __post_init__(self):
        if not all(isfinite(x) and x >= 0 for x in vars(self).values()):
            raise ValueError("Invalid collector parameters")
        if min(self.area_m2, self.capacity_j_per_k) <= 0 or self.eta_0 > 1:
            raise ValueError("Require positive area/capacity and eta <= 1")

    def powers(self, temperature_k, inlet_k, ambient_k, irradiance, flow, cp):
        delta = temperature_k - ambient_k
        absorbed = self.area_m2 * self.eta_0 * irradiance
        # Signed quadratic loss, also well-defined below ambient.
        loss = self.area_m2 * (
            self.a1_w_per_m2_k * delta
            + self.a2_w_per_m2_k2 * delta * abs(delta)
        )
        transported = flow * cp * (temperature_k - inlet_k)
        return absorbed, loss, transported


@dataclass(frozen=True)
class DynamicPipe:
    volume_m3: float
    ua_w_per_k: float
    cells: int = 3
    density_kg_per_m3: float = 1000.0

    def __post_init__(self):
        if (
            not isinstance(self.cells, int)
            or self.cells < 1
            or not all(isfinite(x) for x in vars(self).values())
            or min(self.volume_m3, self.density_kg_per_m3) <= 0
            or self.ua_w_per_k < 0
        ):
            raise ValueError("Invalid pipe design")

    def capacity_per_cell(self, cp):
        return self.volume_m3 * self.density_kg_per_m3 * cp / self.cells

    def derivative(self, temperatures, inlet_k, ambient_k, flow, cp):
        if len(temperatures) != self.cells or flow < 0 or cp <= 0:
            raise ValueError("Invalid pipe state, flow or cp")
        upstream = np.r_[inlet_k, temperatures[:-1]]
        losses = (
            self.ua_w_per_k
            / self.cells
            * (np.asarray(temperatures) - ambient_k)
        )
        derivative = (flow * cp * (upstream - temperatures) - losses) / (
            self.capacity_per_cell(cp)
        )
        return derivative, float(sum(losses))


@dataclass(frozen=True)
class DynamicSolarCircuit:
    collector: DynamicCollector
    supply_pipe: DynamicPipe
    return_pipe: DynamicPipe
    cp: float = 4180.0

    def __post_init__(self):
        if not isfinite(self.cp) or self.cp <= 0:
            raise ValueError("Specific heat must be positive and finite")

    @property
    def capacities(self):
        return np.array(
            [
                *(
                    [self.return_pipe.capacity_per_cell(self.cp)]
                    * self.return_pipe.cells
                ),
                self.collector.capacity_j_per_k,
                *(
                    [self.supply_pipe.capacity_per_cell(self.cp)]
                    * self.supply_pipe.cells
                ),
            ]
        )

    def evaluate(self, temperatures, inputs, command, *, permitted=True):
        """Return dT/dt and independent absorbed/lost/delivered powers.

        Bypass connects actual supply to return without heat extraction.
        A physical ideal admission valve vetoes cold delivery on every trial;
        this does not change the held pump or controller state. Its branch is
        algebraic, including during rejected RK stages. No heat is discarded.
        """
        n = self.return_pipe.cells
        if len(temperatures) != len(self.capacities):
            raise ValueError("Wrong circuit state shape")
        mass, cp = command.mass_flow_kg_per_s, self.cp
        supply = temperatures[-1]
        delivery = (
            command.mode == "DELIVERY"
            and permitted
            and supply >= inputs.required_temperature_k
            and supply > inputs.return_temperature_k
        )
        inlet = inputs.return_temperature_k if delivery else supply
        dr, lr = self.return_pipe.derivative(
            temperatures[:n], inlet, inputs.ambient_temperature_k, mass, cp
        )
        absorbed, lc, transported = self.collector.powers(
            temperatures[n],
            temperatures[n - 1],
            inputs.ambient_temperature_k,
            inputs.irradiance_w_per_m2,
            mass,
            cp,
        )
        dc = (absorbed - lc - transported) / self.collector.capacity_j_per_k
        ds, ls = self.supply_pipe.derivative(
            temperatures[n + 1 :],
            temperatures[n],
            inputs.ambient_temperature_k,
            mass,
            cp,
        )
        delivered = mass * cp * (supply - inlet)
        return np.r_[dr, dc, ds], np.array(
            [
                absorbed,
                lc,
                lr + ls,
                delivered,
                lr + ls if mass > 0 and not delivery else 0.0,
                transported,
            ]
        )
