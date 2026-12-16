"""Analytical native calendar, availability and component-accounting cases."""

from types import SimpleNamespace

import numpy as np
import pytest

from enersyslab.runtime_thermal import evaluate
from enersyslab.thermal_reporting import (
    calendar_metrics,
    component_period,
    solar_states,
    storage_efficiency,
)


def solar_trace(times, power, irradiance, area=1, **flags):
    times = np.asarray(times, float)
    dt = np.r_[0, np.diff(times)]
    data = dict(
        heat_power_w=np.asarray(power, float),
        irradiance_w_per_m2=np.asarray(irradiance, float),
        mass_flow_kg_per_s=np.where(np.asarray(power) > 0, 1.0, 0.0),
        **flags,
    )
    trace = (times, dt, data, set())
    report = evaluate(
        {"solar": trace},
        {
            "solar": SimpleNamespace(
                kind="solar_thermal", parameters={"reference_area_m2": area}
            )
        },
        {},
        {},
    )
    return trace, report


def test_calendar_splits_native_energy_and_weights_field_efficiencies():
    boundary = 31 * 86400
    a, sa = solar_trace(
        [0, boundary - 10, boundary + 10], [0, 20, 40], [0, 100, 100]
    )
    b, sb = solar_trace(
        [0, boundary - 10, boundary + 10], [0, 80, 40], [0, 200, 200]
    )
    report = calendar_metrics(
        {"a": a, "b": b},
        {"a": sa["components"]["solar"], "b": sb["components"]["solar"]},
    )
    feb = report["months"][1]
    assert feb["components"]["a"]["exchanges"]["collector_energy_j"] == 400
    assert feb["aggregate"]["solar"][
        "collector_efficiency_fraction"
    ] == pytest.approx(800 / 3000)
    assert sum(
        m["aggregate"]["solar"]["exchanges"]["collector_energy_j"]
        for m in report["months"]
    ) == pytest.approx(
        report["annual"]["aggregate"]["solar"]["exchanges"][
            "collector_energy_j"
        ]
    )


def test_suspicion_days_cross_midnight_and_union_across_fields():
    times = [0, 86390, 86410]
    trace, summary = solar_trace(
        times, [0, 0, 0], [0, 0, 500], no_heat_sink=np.array([0, 0, 1])
    )
    p = summary["calendar"]["annual"]["components"]["solar"]
    assert p["flag_hours"]["stagnation_suspected_active"] == pytest.approx(
        20 / 3600
    )
    assert p["stagnation_suspected_days"] == 2
    report = calendar_metrics(
        {"a": trace, "b": trace},
        {
            "a": summary["components"]["solar"],
            "b": summary["components"]["solar"],
        },
    )
    assert (
        report["annual"]["aggregate"]["solar"]["stagnation_suspected_days"]
        == 2
    )


@pytest.mark.parametrize(
    "flag,code",
    [
        (None, 2),
        ("temperature_unreachable", 3),
        ("no_heat_sink", 4),
        ("storage_temperature_limited", 5),
        ("thermal_curtailment_active", 6),
    ],
)
def test_causes_and_unknown_limits(flag, code):
    data = dict(
        irradiance_w_per_m2=np.array([0, 0 if flag is None else 500]),
        heat_power_w=np.zeros(2),
        mass_flow_kg_per_s=np.zeros(2),
    )
    if flag:
        data[flag] = np.array([0, 1])
    result = solar_states(data, [0, 60])
    assert result["solar_operating_state"][1] == code
    if flag != "storage_temperature_limited":
        assert np.isnan(result["storage_temperature_limit_active"][1])


def test_active_supply_takes_priority_but_retains_curtailment_flag():
    data = dict(
        irradiance_w_per_m2=np.array([0, 500]),
        heat_power_w=np.array([0, 100]),
        mass_flow_kg_per_s=np.ones(2),
        thermal_curtailment_active=np.array([0, 1]),
    )
    result = solar_states(data, [0, 60])
    assert result["solar_operating_state"][1] == 1
    assert result["plant_limit_active"][1] == 1


def test_inventory_adjusted_efficiency_and_invalid_periods():
    assert storage_efficiency(100, 70, 20, 10) == (
        pytest.approx(0.875),
        "defined",
    )
    assert storage_efficiency(0, 90, -100, 10) == (
        pytest.approx(0.9),
        "defined",
    )
    assert storage_efficiency(100, 0, 90, 10)[0] is None
    assert storage_efficiency(100, 110, 0, -10)[0] is None
    t = np.array([0.0, 10.0, 20.0])
    data = dict(
        diagnostic_stored_energy_j=np.array([50, 60, 70.0]),
        charge_energy_j=np.array([0, 50, 100.0]),
        discharge_energy_j=np.array([0, 35, 70.0]),
        loss_energy_j=np.array([0, 5, 10.0]),
    )
    period = component_period((t, np.array([0, 10, 10]), data, set()), 5, 15)
    assert period["inventory_change_energy_j"] == 10
    assert period["storage_efficiency_fraction"] == pytest.approx(0.875)
    assert period["coupling_residual_energy_j"] == 0


def test_variable_network_reference_and_geometry():
    t = np.array([0.0, 60.0, 120.0])
    dt = np.array([0.0, 60.0, 60.0])
    store = dict(
        layer_0_temperature_k=np.full(3, 343.15),
        layer_1_temperature_k=np.full(3, 323.15),
        stored_energy_j=np.full(3, 1e9),
        loss_energy_j=np.zeros(3),
    )
    network = dict(
        supply_setpoint_temperature_k=np.array([np.nan, 333.15, 353.15]),
        return_temperature_k=np.array([np.nan, 313.15, 313.15]),
    )
    traces = {
        "store": (t, dt, store, set()),
        "network": (t, dt, network, set(network)),
    }
    component = SimpleNamespace(
        kind="thermal_storage", medium="water", parameters={"volume_m3": 4}
    )
    report = evaluate(
        traces,
        {"store": component},
        {
            "water": SimpleNamespace(
                density_kg_per_m3=1000, specific_heat_j_per_kg_k=4180
            )
        },
        {},
        {"store": {"network_component": "network"}},
        volumes={"store": [1, 3]},
    )
    assert store["direct_energy_j"][1] == pytest.approx(1000 * 4180 * 30)
    assert store["direct_energy_j"][2] == 0
    assert (
        report["components"]["store"]["references"]["supply_temperature_k"][
            "source_channel"
        ]
        == "supply_setpoint_temperature_k"
    )
    assert (
        report["components"]["store"]["references"]["supply_temperature_k"][
            "source_component"
        ]
        == "network"
    )
    assert (
        report["calendar"]["annual"]["components"]["store"][
            "storage_efficiency_fraction"
        ]
        is None
    )


def test_multiple_calendar_years_with_partial_coverage():
    year = 365 * 86400
    _, report = solar_trace([0, year, year + 60], [0, 10, 10], [0, 100, 100])
    assert len(report["calendar"]["years"]) == 2
    assert len(report["calendar"]["months"]) == 13
    assert (
        report["calendar"]["years"][1]["aggregate"]["solar"]["exchanges"][
            "collector_energy_j"
        ]
        == 600
    )


def test_state_summary_units_roundtrip_and_missing_values():
    from enersyslab.units import convert_document

    t = np.array([0.0, 60.0])
    data = {
        "diagnostic_stored_energy_j": np.array([3.6e6, 7.2e6]),
        "diagnostic_mean_temperature_k": np.array([273.15, 333.15]),
        "temperature_standard_deviation_k": np.array([0.0, 5.0]),
        "mean_temperature_k": np.array([np.nan, np.nan]),
    }
    native = component_period((t, np.array([0, 60]), data, set()), 0, 60)
    portable = convert_document(native)
    assert portable["states"]["diagnostic_stored_energy_kwh"]["final"] == 2
    assert (
        portable["states"]["diagnostic_mean_temperature_deg_c"]["final"] == 60
    )
    assert portable["states"]["temperature_standard_deviation_k"]["final"] == 5
    assert portable["states"]["mean_temperature_deg_c"]["initial"] is None
    assert convert_document(portable, to_si=True) == native


def test_fractional_state_period_boundaries_do_not_include_future_extrema():
    t = np.array([0.0, 10.0, 20.0])
    trace = (
        t,
        np.array([0, 10, 10]),
        {"diagnostic_mean_temperature_k": np.array([300.0, 310.0, 400.0])},
        set(),
    )
    stats = component_period(trace, 5, 15)["states"][
        "diagnostic_mean_temperature_k"
    ]
    assert stats["minimum"] == 305
    assert stats["maximum"] == 355
    assert stats["time_mean"] == pytest.approx(320)


def test_diagnostic_yaml_temperature_unit_roundtrip():
    from enersyslab.modular_config import PlantScenario
    from enersyslab.units import convert_document

    settings = {
        "schema_version": "0.2",
        "thermal_diagnostics": {
            "store": {
                "reference_temperature_k": 273.15,
                "supply_temperature_k": 333.15,
                "return_temperature_k": 318.15,
                "network_component": "network",
            }
        },
    }
    portable = convert_document(settings)
    normalized = PlantScenario.input_units(portable)
    assert normalized["thermal_diagnostics"] == settings["thermal_diagnostics"]


def test_aggregated_storage_mass_weighting_thresholds_and_references():
    time = np.array([0.0, 10.0])
    dt = np.array([0.0, 10.0])
    traces = {
        name: (time, dt, {"layer_0_temperature_k": np.full(2, temp)}, set())
        for name, temp in [("hot", 353.15), ("cool", 313.15)]
    }
    components = {
        name: SimpleNamespace(
            kind="thermal_storage",
            medium="water",
            parameters={"volume_m3": volume},
        )
        for name, volume in [("hot", 1), ("cool", 3)]
    }
    report = evaluate(
        traces,
        components,
        {
            "water": SimpleNamespace(
                density_kg_per_m3=1000, specific_heat_j_per_kg_k=4180
            )
        },
        {},
        {"cool": {"ambient_temperature_k": 293.15}},
    )
    group = report["calendar"]["annual"]["aggregate"]["storage"]["final"]
    assert group["diagnostic_mean_temperature_k"] == pytest.approx(323.15)
    assert group["temperature_standard_deviation_k"] == pytest.approx(
        np.sqrt(300)
    )
    assert group["thermal_soc_fraction"] == pytest.approx(0.5)
    assert group["threshold_2_volume_fraction"] == pytest.approx(0.25)
    assert group["exergy_energy_j"] is None
    assert group["diagnostic_stored_energy_j"] == pytest.approx(
        4 * 1000 * 4180 * 50
    )


def test_missing_layer_or_network_reference_does_not_invent_direct_heat():
    from enersyslab.thermal_metrics import storage_metrics

    result = storage_metrics(
        [[np.nan, 343.15], [343.15, 323.15]],
        [1, 1],
        supply_temperature_k=[333.15, np.nan],
    )
    assert np.isnan(result["direct_energy_j"]).all()
    assert np.isnan(result["threshold_0_volume_m3"][0])
    assert np.isnan(result["temperature_inversions"][0])


def test_unavailable_stagnation_evidence_has_no_false_zero_day_count():
    _, report = solar_trace([0, 60], [0, 0], [0, 500])
    period = report["calendar"]["annual"]["components"]["solar"]
    assert period["flag_hours"]["stagnation_suspected_active"] is None
    assert period["stagnation_suspected_days"] is None
    assert (
        report["calendar"]["annual"]["aggregate"]["solar"][
            "stagnation_suspected_days"
        ]
        is None
    )


def test_partial_sink_curtailment_is_counted_during_active_production():
    _, report = solar_trace(
        [0, 60],
        [0, 200],
        [0, 500],
        no_heat_sink=np.array([0, 0]),
        sink_curtailment_power_w=np.array([0, 100]),
    )
    period = report["calendar"]["annual"]["components"]["solar"]
    assert period["operating_hours_by_state"][
        "active_heat_supply"
    ] == pytest.approx(60 / 3600)
    assert period["flag_hours"]["no_heat_sink_active"] == 0
    assert period["flag_hours"][
        "heat_sink_curtailment_active"
    ] == pytest.approx(60 / 3600)


def test_coupling_errors_preserve_signed_cancellation_and_absolute_work():
    from enersyslab.thermal_reporting import bind_exchanges

    time = np.array([0.0, 10.0, 20.0])
    dt = np.array([0.0, 10.0, 10.0])
    data = {
        "routing_new_charge_energy_j": np.array([0.0, 100.0, 200.0]),
        "routing_ptes_discharge_energy_j": np.zeros(3),
        "upper_port_power_w": np.array([np.nan, 9.9, 10.2]),
        "lower_port_power_w": np.array([np.nan, 0.0, 0.0]),
    }
    bind_exchanges(
        {"store": (time, dt, data, set())}, {"loop": {"storage": "store"}}
    )
    np.testing.assert_allclose(
        data["coupling_signed_error_energy_j"], [0, -1, 1]
    )
    np.testing.assert_allclose(
        data["coupling_absolute_error_energy_j"], [0, 1, 3]
    )
    np.testing.assert_array_equal(data["charge_energy_j"], [0, 100, 200])


def test_constant_exchange_totals_are_independent_of_native_step_sizes():
    coarse, first = solar_trace([0, 60], [0, 100], [0, 500])
    fine, second = solar_trace(
        [0, 10, 20, 60], [0, 100, 100, 100], [0, 500, 500, 500]
    )
    a = first["calendar"]["annual"]["components"]["solar"]
    b = second["calendar"]["annual"]["components"]["solar"]
    assert a["exchanges"] == b["exchanges"]
    assert (
        a["collector_efficiency_fraction"]
        == b["collector_efficiency_fraction"]
    )
    assert (
        component_period(coarse, 0, 30)["exchanges"]["collector_energy_j"]
        == component_period(fine, 0, 30)["exchanges"]["collector_energy_j"]
    )


def test_stationary_collector_temperatures_only_exist_with_flow():
    t = np.array([0.0, 60.0])
    dt = np.array([0.0, 60.0])
    data = dict(
        heat_power_w=np.array([0.0, 100.0]),
        irradiance_w_per_m2=np.array([0.0, 500.0]),
        mass_flow_kg_per_s=np.array([0.0, 1.0]),
        inlet_temperature_k=np.array([300.0, 300.0]),
        collector_outlet_temperature_k=np.array([340.0, 340.0]),
    )
    evaluate(
        {"field": (t, dt, data, set())},
        {
            "field": SimpleNamespace(
                kind="solar_thermal", parameters={"reference_area_m2": 1}
            )
        },
        {},
        {},
    )
    assert np.isnan(data["diagnostic_inlet_temperature_k"][0])
    assert data["diagnostic_inlet_temperature_k"][1] == 300
    assert data["diagnostic_outlet_temperature_k"][1] == 340
    assert data["mean_temperature_k"][1] == 320
