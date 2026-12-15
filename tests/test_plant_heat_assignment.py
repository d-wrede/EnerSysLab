"""Plant assignment uses receiver exchanges independently of origin pools."""

import pytest

from enersyslab.heat_origin import assigned_network


def test_saved_annual_receiver_regression():
    result = assigned_network(131.381, 701.092, 449.463, 7.058, "pellet")
    assert result["solar_network"] == pytest.approx(832.473)
    assert result["pellet_network"] == pytest.approx(456.521)
    assert 100 * result["solar_network"] / 1289 == pytest.approx(
        64.58, abs=0.005
    )


def test_ambiguous_source_is_unavailable():
    assert assigned_network(1, 2, 3, 4, "mixed") is None


def test_solar_buffer_counts_discharge_once():
    assert assigned_network(1, 2, 3, 4, "solar") == {
        "solar_network": 7,
        "pellet_network": 3,
    }
