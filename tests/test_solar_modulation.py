"""Variable field flow, temperature admission and restart regressions."""

import pytest

from enersyslab.config import Controls, read_yaml
from enersyslab.models import collector_power
from enersyslab.solar_routing import route_heat
from tests.test_solar_routing import PROJECT, configuration


def point(plant, controls, poa, *, demand=100000, running=None):
    return route_heat(
        plant,
        controls.routing,
        (320.15, 321.15, 321.15, 323.15),
        293.15,
        poa,
        demand,
        333.15,
        318.15,
        running=running,
    )[0]


def test_weak_sun_reduces_flow_and_keeps_direct_heat():
    plant, controls = configuration()
    strong = point(plant, controls, 800)
    weak = point(plant, controls, 250)
    for field in ("existing", "new"):
        limits = controls.routing.field_flows[field]
        flow = weak[f"{field}_mass_flow_kg_per_s"]
        assert limits.minimum_mass_flow_kg_per_s <= flow
        assert flow < strong[f"{field}_mass_flow_kg_per_s"]
        assert weak[f"{field}_direct"] > 0
        assert weak[f"{field}_direct_outlet_temperature_k"] >= 335.15
        power = collector_power(
            plant.components[f"{field}_collectors"].parameters,
            250,
            318.15,
            293.15,
        )
        # A greater flow cannot attain the startup temperature requirement.
        assert 318.15 + power / (flow * 1.001 * 4180) < 337.15
    controls.routing.field_flows = {}
    fixed = point(plant, controls, 250)
    assert fixed["existing_direct"] == fixed["new_direct"] == 0


def test_storage_fallback_and_cold_solar_rejection():
    plant, controls = configuration()
    charging = point(plant, controls, 250, demand=0)
    cold = point(plant, controls, 140, demand=0)
    for field, temperature in (("existing", 323.15), ("new", 321.15)):
        assert charging[f"{field}_direct"] == 0
        assert charging[f"{field}_charge"] > 0
        assert charging[f"{field}_charge_outlet_temperature_k"] >= (
            temperature + controls.routing.charge_difference_k
        )
        assert cold[f"{field}_charge"] == 0
        assert cold[f"{field}_mass_flow_kg_per_s"] == 0


def test_hysteresis_retains_running_path_without_admitting_cold_heat():
    plant, controls = configuration()
    # 182 W/m² reaches the operating threshold at minimum flow, but cannot
    # supply the additional 2 K startup reserve. Hot stores block fallback.
    args = (
        plant,
        controls.routing,
        (360, 360, 360, 360),
        293.15,
        182,
        100000,
        333.15,
        318.15,
    )
    stopped = route_heat(*args)[0]
    running = {"existing_direct": True, "new_direct": True}
    retained = route_heat(*args, running=running)[0]
    for field in ("existing", "new"):
        assert stopped[f"{field}_direct"] == 0
        assert retained[f"{field}_direct"] > 0
        assert retained[f"{field}_direct_outlet_temperature_k"] >= 335.15
    args = (*args[:4], 150, *args[5:])
    cold = route_heat(*args, running=running)[0]
    assert cold["existing_direct"] == cold["new_direct"] == 0


@pytest.mark.parametrize("minimum, maximum", [(0, 1), (2, 1), (1, 100)])
def test_invalid_flow_limits(minimum, maximum):
    plant, _ = configuration()
    source = read_yaml(PROJECT / "controls_tempelhof_direct_buffer.yaml")
    source["routing"]["field_flows"]["existing"] = {
        "minimum_mass_flow_kg_per_s": minimum,
        "maximum_mass_flow_kg_per_s": maximum,
    }
    with pytest.raises(ValueError):
        Controls.model_validate(source).validate_for(plant)


def test_restart_profile_is_complete():
    scenario = read_yaml(PROJECT / "scenarios/tempelhof_direct_buffer.yaml")
    state = scenario["initial_state"]["ptes"]
    assert len(state["temperatures_deg_c"]) == 10
    assert len(state["ground_temperatures_deg_c"]) == 10
    assert all(len(row) == 10 for row in state["ground_temperatures_deg_c"])
    assert "ground_temperature_deg_c" not in state
