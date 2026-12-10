"""Analytical balances for prescribed-flow zero-volume junctions."""

import math

import pytest

from enersyslab.config import Water
from enersyslab.junction_reference import two_header_storage
from enersyslab.junctions import JunctionFlow, ThermalJunction


@pytest.fixture
def junction():
    return ThermalJunction(
        "water", Water(density_kg_per_m3=1000, specific_heat_j_per_kg_k=4180)
    )


def boundary(name, mass_flow, temperature=None, medium="water"):
    return JunctionFlow(name, medium, mass_flow, temperature)


def test_multiple_branches(junction):
    result = junction.evaluate(
        (
            boundary("hot", 2, 360),
            boundary("cold", 1, 300),
            boundary("warm", 3, 320),
            boundary("a", -4),
            boundary("b", -2),
        )
    )
    assert result.mixed_temperature_k == pytest.approx(330)
    assert dict(result.outlet_temperatures_k) == {"a": 330, "b": 330}
    assert result.mass_residual_kg_per_s == 0
    assert result.enthalpy_residual_w == 0


def test_idle_and_reversal(junction):
    for rate, upstream, expected in (
        (1, 350, 350),
        (0, None, None),
        (-1, 310, 310),
    ):
        result = junction.evaluate(
            (
                boundary("a", rate, upstream if rate > 0 else None),
                boundary("b", -rate, upstream if rate < 0 else None),
            )
        )
        assert result.mixed_temperature_k == expected
        assert result.enthalpy_residual_w == 0
    assert junction.evaluate((boundary("a", 0),)).outlet_temperatures_k == ()


@pytest.mark.parametrize(
    "flows",
    [
        (),
        (boundary("a", 1, 350), boundary("b", -2)),
        (boundary("a", 1e-14, 350),),
        (boundary("a", 1), boundary("b", -1)),
        (boundary("a", None), boundary("b", -1)),
        (boundary("a", math.nan, 350), boundary("b", -1)),
        (boundary("a", 1, math.inf), boundary("b", -1)),
        (boundary("a", 1, 0), boundary("b", -1)),
        (boundary("a", 1, 350), boundary("a", -1)),
        (boundary("", 0),),
        (boundary("a", 1, 350), boundary("b", -1, medium="glycol")),
        (boundary("a", 0, medium="other_water"),),
    ],
)
def test_invalid_boundaries(junction, flows):
    with pytest.raises(ValueError):
        junction.evaluate(flows)


def test_mass_tolerance_cannot_hide_energy_creation(junction):
    loose = ThermalJunction("water", junction.properties, 0.1)
    with pytest.raises(ValueError, match="enthalpy"):
        loose.evaluate((boundary("a", 1, 350), boundary("b", -1.01)))


@pytest.mark.parametrize("tolerance", [-1, math.inf, math.nan])
def test_invalid_tolerance(junction, tolerance):
    with pytest.raises(ValueError):
        ThermalJunction("water", junction.properties, tolerance)


@pytest.mark.parametrize(
    "charge,discharge,hot,cold,net,power",
    [
        (3, 1, 360, (310 + 2 * 300) / 3, 2, 2 * 4180 * 60),
        (1, 3, 340, 310, -2, -2 * 4180 * 20),
        (2, 2, 360, 310, 0, 0),
        (0, 0, None, None, 0, 0),
        (3, 0, 360, 300, 3, 3 * 4180 * 60),
        (0, 3, 330, 310, -3, -3 * 4180 * 20),
    ],
)
def test_two_headers(junction, charge, discharge, hot, cold, net, power):
    result = two_header_storage(
        junction, charge, discharge, 360, 310, 330, 300
    )
    assert result.hot.mixed_temperature_k == hot
    assert result.cold.mixed_temperature_k == cold
    assert result.storage_mass_flow_kg_per_s == net
    assert result.storage_power_w == pytest.approx(power)
    assert result.charge_power_w - result.discharge_power_w == pytest.approx(
        power, abs=1e-8
    )
    if net == 0:
        assert result.storage_inlet_temperature_k is None


def test_flow_transition_has_no_junction_memory(junction):
    powers = []
    for charge, discharge in ((3, 1), (2, 2), (1, 3), (0, 0), (3, 1)):
        result = two_header_storage(
            junction, charge, discharge, 360, 310, 330, 300
        )
        powers.append(result.storage_power_w)
        assert result.hot.enthalpy_residual_w == pytest.approx(0, abs=1e-7)
        assert result.cold.enthalpy_residual_w == pytest.approx(0, abs=1e-7)
    assert powers[0] == powers[-1]
    assert powers[0] > powers[1] == powers[3] == 0 > powers[2]
