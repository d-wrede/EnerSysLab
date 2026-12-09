"""Functional names retain the exact legacy physical operating points."""

import pytest

from enersyslab.component_roles import PUMP_ALIASES, role_name
from enersyslab.config import Controls, Plant, read_yaml
from enersyslab.solar_routing import route_heat
from tests.test_solar_routing import PROJECT


def test_aliases_preserve_operating_points_and_topology():
    raw = read_yaml(PROJECT / "plant_tempelhof_solar_70.yaml")
    controls = Controls.model_validate(
        read_yaml(PROJECT / "controls_tempelhof_solar_70.yaml")
    )
    current = Plant.model_validate(raw)
    for legacy, preferred in PUMP_ALIASES.items():
        raw["components"][legacy] = raw["components"].pop(preferred)
        for edge in raw["connections"]:
            for key in ("from", "to"):
                edge[key] = edge[key].replace(preferred + ".", legacy + ".")
    old = Plant.model_validate(raw)
    controls.validate_for(current)
    controls.validate_for(old)
    for poa in (0, 400, 900):
        args = (
            controls.routing,
            (310.15, 320.15, 330.15, 325.15),
            293.15,
            poa,
            200000,
            333.15,
            313.15,
        )
        assert route_heat(current, *args) == route_heat(old, *args)
    current.components["load_pump"] = current.components["network_supply_pump"]
    with pytest.raises(ValueError, match="Ambiguous pump role"):
        role_name(current, "load_pump")
