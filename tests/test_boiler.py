"""Local reheater request and physical water-side limits."""

import pytest

from enersyslab.controllers import boiler_command
from enersyslab.models import boiler_heat_power


@pytest.mark.parametrize(
    "inlet,required,maximum,flow,enabled,expected_request,actual",
    [
        (350, 340, 360, 1, True, 0, 0),
        (320, 340, 360, 1, True, 83600, 83600),
        (320, 340, 330, 1, True, 41800, 41800),
        (300, 340, 360, 4, True, 668800, 500000),
        (300, 340, 360, 0, True, 0, 0),
        (300, 340, 360, 4, False, 0, 0),
    ],
)
def test_request_and_actual_power(
    inlet, required, maximum, flow, enabled, expected_request, actual
):
    requested = boiler_command(
        inlet, required, maximum, flow, 4180, enabled=enabled
    )
    assert requested == pytest.approx(expected_request)
    assert boiler_heat_power(
        {"nominal_heat_power_w": 500000}, requested, flow
    ) == pytest.approx(actual)


def test_heater_cannot_extract_heat_or_heat_stagnant_water():
    parameters = {"nominal_heat_power_w": 500000}
    assert boiler_heat_power(parameters, -1000, 1) == 0
    assert boiler_heat_power(parameters, 1000, 0) == 0
