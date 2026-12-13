"""Prescribed independent storage circuits and held air boundaries, in SI.

This is a storage-specific assembly, not a topology compiler or flow solver.
Physical upper/lower connections carry only net flow. Immediate mixing and
bypass between charge/discharge circuits belong to the external headers.
"""

from dataclasses import dataclass
from math import isfinite

from enersyslab.experiments.interval_contract import (
    AssemblyEvaluation,
    GroupBoundary,
    HeldBoundary,
)
from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import ThermalJunction
from enersyslab.weather import WeatherProvider


@dataclass(frozen=True)
class StorageStreams:
    """Two independent circuits at the same upper/lower physical connections.

    Charge enters the upper header and returns from the lower header;
    discharge enters the lower header and returns from the upper header.
    Nonnegative circuit rates determine the signed physical net flow c-d.
    Circuit inlet temperatures are required even at standstill, but transport
    no enthalpy there. These are commands, never actual withdrawal means.
    """

    charge_mass_flow_kg_per_s: float
    charge_inlet_temperature_k: float
    discharge_mass_flow_kg_per_s: float
    discharge_inlet_temperature_k: float

    def __post_init__(self):
        if any(
            not isfinite(v) or v < 0
            for v in (
                self.charge_mass_flow_kg_per_s,
                self.discharge_mass_flow_kg_per_s,
            )
        ):
            raise ValueError("Circuit flows must be finite and nonnegative")
        if any(
            not isfinite(v) or v <= 0
            for v in (
                self.charge_inlet_temperature_k,
                self.discharge_inlet_temperature_k,
            )
        ):
            raise ValueError("Circuit inlet temperatures must be positive SI")

    def evaluate(self, junction, withdrawal_means_k):
        """Return header means and actual circuit/physical powers.

        Use the candidate's upper/lower mass-weighted interval means here,
        not its endpoint layer temperatures. At zero net flow the circuits
        bypass storage through the headers, even with both circuits running.
        """
        return two_header_storage(
            junction,
            self.charge_mass_flow_kg_per_s,
            self.discharge_mass_flow_kg_per_s,
            self.charge_inlet_temperature_k,
            self.discharge_inlet_temperature_k,
            *withdrawal_means_k,
        )


@dataclass(frozen=True)
class StorageEnvironment:
    """Constant air or existing hourly weather, without changing soil/design.

    Weather time is scenario-relative seconds plus an explicit offset since
    January 1 00:00 MEZ. WeatherProvider owns coverage and interpolation.
    Call at the committed interval start once, before a coupling solve.
    """

    ambient_temperature_k: float = 293.15
    weather: WeatherProvider | None = None
    weather_offset_s: float = 0.0

    def __post_init__(self):
        if (
            not isfinite(self.ambient_temperature_k)
            or self.ambient_temperature_k <= 0
            or not isfinite(self.weather_offset_s)
            or self.weather_offset_s < 0
        ):
            raise ValueError("Invalid storage environment")

    def at(self, time_s):
        if not isfinite(time_s) or time_s < 0:
            raise ValueError("Invalid scenario time")
        return (
            self.ambient_temperature_k
            if self.weather is None
            else self.weather.at(time_s + self.weather_offset_s).temperature_k
        )


@dataclass(frozen=True)
class IndependentStorageAssembly:
    """One independent header pair per member, in stable group order.

    All inputs are immutable values held across an attempted interval. Build
    a new assembly after accepted sampling when forcing changes. For connected
    circuits, reuse StorageStreams.evaluate in the owning plant assembly and
    gate each shared exchange there. No flow is inferred from temperatures.
    """

    junctions: tuple[ThermalJunction, ...]
    streams: tuple[StorageStreams, ...]
    ambient_temperatures_k: tuple[float | None, ...]

    def __post_init__(self):
        for name in ("junctions", "streams", "ambient_temperatures_k"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not self.streams or not (
            len(self.junctions)
            == len(self.streams)
            == len(self.ambient_temperatures_k)
        ):
            raise ValueError("Storage input/member cardinality differs")
        for ambient in self.ambient_temperatures_k:
            HeldBoundary(0, 293.15, ambient)

    def __call__(self, interface, withdrawal):
        size = 2 * len(self.streams)
        if len(interface) != size or len(withdrawal) != size:
            raise ValueError("Storage interface cardinality differs")
        boundaries, headers, powers, errors, member_powers = [], [], [], [], []
        for i, (junction, streams, ambient) in enumerate(
            zip(
                self.junctions,
                self.streams,
                self.ambient_temperatures_k,
                strict=True,
            )
        ):
            upper, lower = interface[2 * i : 2 * i + 2]
            means = withdrawal[2 * i : 2 * i + 2]
            result = streams.evaluate(junction, means)
            net = result.storage_mass_flow_kg_per_s
            boundaries.append(
                HeldBoundary(net, upper if net > 0 else lower, ambient)
            )
            headers.extend(
                (
                    result.hot.mixed_temperature_k or means[0],
                    result.cold.mixed_temperature_k or means[1],
                )
            )
            cp = junction.properties.specific_heat_j_per_kg_k
            charge = (
                streams.charge_mass_flow_kg_per_s
                * cp
                * (streams.charge_inlet_temperature_k - lower)
            )
            discharge = (
                streams.discharge_mass_flow_kg_per_s
                * cp
                * (upper - streams.discharge_inlet_temperature_k)
            )
            powers.extend((charge, -discharge))
            errors.extend(
                (
                    result.charge_power_w - charge,
                    discharge - result.discharge_power_w,
                )
            )
            member_powers.append(charge - discharge)
        return AssemblyEvaluation(
            GroupBoundary(tuple(boundaries)),
            tuple(headers),
            tuple(powers),
            tuple(errors),
            tuple(member_powers),
        )
