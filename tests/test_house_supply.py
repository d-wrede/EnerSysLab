"""Conservative variable-flow house supply and isolated backup operation."""

import itertools

import pytest
import yaml

from enersyslab.config import Controls, Plant, load_configuration, read_yaml
from enersyslab.controllers import house_supply_command
from enersyslab.simulation import _flows, build_simulation
from enersyslab.thermal import circuit_paths, circuit_powers
from tests.test_thermal_system import PROJECT, synthetic_case


def evaluate(
    hot=363.15,
    demand=30000.0,
    minimum=0.1,
    maximum=8.0,
    rating=500000.0,
    boiler_limit=353.15,
    enabled=True,
    ambient=300.0,
):
    plant = Plant.model_validate(read_yaml(PROJECT / "plant.yaml"))
    plant.components["consumers"].parameters["base_demand_w"] = demand
    plant.components["boiler"].parameters["nominal_heat_power_w"] = rating
    config = Controls.model_validate(read_yaml(PROJECT / "controls.yaml"))
    control = config.controllers["house"]
    control.minimum_mass_flow_kg_per_s = minimum
    control.maximum_mass_flow_kg_per_s = maximum
    config.controllers["biomass"].maximum_temperature_k = boiler_limit
    config.controllers["biomass"].enabled = enabled
    owners = {c.actuator: c for c in config.controllers.values()}
    observations = {}
    _, paths, _ = circuit_paths(plant)
    powers, streams = circuit_powers(
        plant,
        paths,
        owners,
        _flows(plant),
        hot,
        ambient,
        0.0,
        solar_pump_on=False,
        observations=observations,
    )
    return powers, streams, observations


def test_summer_load_and_hot_storage_mixing():
    powers, streams, obs = evaluate()
    pump, load = obs["load_pump"], obs["consumers"]
    assert pump["mass_flow_command"] == pytest.approx(30000 / (4180 * 10))
    assert pump["mass_flow_command"] < 8 / 10
    assert load["supply_actual_temperature_k"] == pytest.approx(318.15)
    assert load["return_temperature_k"] == pytest.approx(308.15)
    assert streams[1][0] == pytest.approx(30000 / (4180 * 55))
    assert powers[1:] == pytest.approx((0, 30000, 30000, 0))


def test_cold_storage_is_isolated_from_boiler():
    powers, streams, obs = evaluate(hot=283.15)
    assert streams[1][0] == 0
    assert powers[1:] == pytest.approx((30000, 30000, 30000, 0))
    assert obs["consumers"]["supply_actual_temperature_k"] == pytest.approx(
        318.15
    )
    assert obs["load_pump"]["storage_bypass_command"] == 1


def test_design_demand_cannot_exceed_available_total_power():
    powers, streams, obs = evaluate(hot=298.15, ambient=261.15)
    assert powers[1:] == pytest.approx((500000, 670000, 500000, 170000))
    assert streams[1][0] == 0
    heater = obs["boiler"]
    assert heater["boiler_enable_command"] == 1
    assert heater["supply_setpoint_temperature_k"] == pytest.approx(343.15)
    assert heater["heat_power_command"] == pytest.approx(670000)
    assert heater["heat_power_w"] == pytest.approx(500000)
    assert heater["outlet_temperature_k"] < 343.15


def test_warm_storage_requires_only_residual_boiler_heat():
    powers, streams, obs = evaluate(hot=318.15, ambient=261.15)
    storage_heat = streams[1][0] * 4180 * (318.15 - streams[1][1])
    assert storage_heat > 0
    assert powers[1] == pytest.approx(670000 - storage_heat)
    assert 0 < powers[1] < 500000
    assert powers[3:] == pytest.approx((670000, 0))
    assert obs["boiler"]["heat_power_command"] == pytest.approx(powers[1])


@pytest.mark.parametrize("hot", [283.15, 313.15, 363.15])
def test_boiler_enable_is_independent_of_house_supply(hot):
    powers, streams, obs = evaluate(hot=hot, enabled=False)
    assert powers[1] == 0
    assert obs["boiler"]["boiler_enable_command"] == 0
    assert obs["boiler"]["heat_power_command"] == 0
    assert powers[3] + powers[4] == pytest.approx(powers[2])
    assert streams[1][0] * (hot - streams[1][1]) >= -1e-10
    if hot <= 308.15:
        assert streams[1][0] == 0
        assert powers[3] == 0


@pytest.mark.parametrize(
    "hot,demand,minimum,maximum,rating,limit",
    list(
        itertools.product(
            (283.15, 308.15, 313.15, 318.15, 363.15),
            (0.0, 1000.0, 30000.0, 1000000.0),
            (0.0, 0.2),
            (0.3, 8.0),
            (5000.0, 500000.0),
            (310.15, 353.15),
        )
    ),
)
def test_house_mass_and_energy_balances(
    hot, demand, minimum, maximum, rating, limit
):
    powers, streams, obs = evaluate(
        hot, demand, minimum, maximum, rating, limit
    )
    _, boiler, requested, delivered, unmet = powers
    pump, heater, load = (obs[n] for n in ("load_pump", "boiler", "consumers"))
    flow = pump["mass_flow_kg_per_s"]
    storage, returned = streams[1]
    bypass = pump["bypass_mass_flow_kg_per_s"]
    mixed = heater["inlet_temperature_k"]
    supply = load["inlet_temperature_k"]
    assert flow == pytest.approx(storage + bypass)
    assert flow * mixed == pytest.approx(storage * hot + bypass * returned)
    assert flow * 4180 * (supply - mixed) == pytest.approx(boiler, abs=1e-7)
    assert flow * 4180 * (supply - returned) == pytest.approx(
        delivered, abs=1e-7
    )
    assert storage * 4180 * (hot - returned) + boiler == pytest.approx(
        delivered, abs=1e-7
    )
    assert requested == pytest.approx(delivered + unmet)
    assert returned >= 308.15 - 1e-10
    assert supply <= 318.15 + 1e-10
    assert 0 <= boiler <= rating
    assert 0 <= storage <= flow <= maximum
    assert flow >= minimum if demand else flow == 0


def test_controller_and_configuration_limits():
    assert house_supply_command(0, 318, 308, 360, 4180, 0.1, 8) == (0, 0)
    assert house_supply_command(1e9, 318, 308, 300, 4180, 0.1, 8) == (8, 0)
    raw = read_yaml(PROJECT / "controls.yaml")
    raw["controllers"]["house"]["minimum_mass_flow_kg_per_s"] = 9
    with pytest.raises(ValueError, match="minimum flow"):
        Controls.model_validate(raw)
    config = Controls.model_validate(read_yaml(PROJECT / "controls.yaml"))
    plant = Plant.model_validate(read_yaml(PROJECT / "plant.yaml"))
    plant.components["load_pump"].parameters["mixing_bypass"] = False
    with pytest.raises(ValueError, match="physical mixing/bypass"):
        config.validate_for(plant)
    plant.components["load_pump"].parameters["mixing_bypass"] = True
    config.controllers["house"].maximum_mass_flow_kg_per_s = 9
    with pytest.raises(ValueError, match="nominal"):
        config.validate_for(plant)


@pytest.mark.parametrize("stratified", [False, True])
@pytest.mark.parametrize("temperature", [25.0, 90.0])
def test_yaml_house_supply_conserves_energy_and_restarts(
    tmp_path, stratified, temperature
):
    if stratified:
        pytest.importorskip("thermal_energy_storage_model")
    path = synthetic_case(tmp_path, house=True)
    scenario = read_yaml(path)
    scenario["duration_s"] = 60.0
    if stratified:
        plant = read_yaml(PROJECT / "plant_stratified.yaml")
        plant["components"]["boiler"]["parameters"][
            "nominal_heat_power_kw"
        ] = 50.0
        (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
        scenario["initial_state"]["ptes"] = {
            "temperatures_deg_c": [temperature] * 5
        }
    else:
        scenario["initial_state"]["ptes"] = {"temperature_deg_c": temperature}
    path.write_text(yaml.safe_dump(scenario))
    runtime = build_simulation(*load_configuration(path)).run()
    assert runtime.export(tmp_path / "result")["ptes"]["within_tolerance"]
    rows = runtime.scope.observations
    if temperature < 35:
        assert all(
            row["load_pump"]["storage_mass_flow_kg_per_s"] == 0 for row in rows
        )
        assert all(row["consumers"]["unmet_power_w"] > 0 for row in rows)
    else:
        for row in rows:
            load = row["consumers"]
            assert load["supply_actual_temperature_k"] == pytest.approx(
                load["supply_setpoint_temperature_k"]
            )
    first = runtime.scope.read()[1].copy()
    runtime.run()
    assert (runtime.scope.read()[1] == first).all()
