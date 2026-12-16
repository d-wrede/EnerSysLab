"""Semantic selection, native accounting and interchangeable result sources."""

import json
from dataclasses import replace

import numpy as np
import pytest

from enersyslab.plot_definitions import (
    COMPONENT_PLOTS,
    ComponentPlots,
    SignalDefinition,
    TraceSource,
    hydraulic_aliases,
    prepare_diagrams,
    signal_definition,
)
from enersyslab.plotting import Trace, plot_run
from enersyslab.results import channel_metadata


def source(channels=None):
    data = {
        "time_s": np.array([0.0, 1.0, 3.0, 6.0]),
        "dt_s": np.array([0.0, 1.0, 2.0, 3.0]),
        "outlet_temperature_k": np.array([300.0, 310.0, 315.0, 320.0]),
        "charge_actual_temperature_k": np.array([300.0, 310.0, 315.0, 320.0]),
        "collector_outlet_temperature_k": np.array(
            [300.0, 310.0, 315.0, 320.0]
        ),
        "diagnostic_outlet_temperature_k": np.array(
            [np.nan, 310.0, 315.0, 320.0]
        ),
        "mass_flow_kg_per_s": np.array([0.0, 1.0, 1.0, 1.0]),
        "collector_energy_j": np.array([0.0, 20.0, 60.0, 120.0]),
        "solar_operating_state": np.array([0.0, 1.0, 2.0, 1.0]),
        "coupling_error_energy_j": np.zeros(4),
    }
    if channels:
        data = {
            k: v
            for k, v in data.items()
            if k in channels or k in ("time_s", "dt_s")
        }
    component = {
        "kind": "solar_thermal",
        "model": "quadratic_collector",
        "medium": "water",
    }
    return TraceSource(
        {"duration_s": 6.0, "plant": {"components": {"field": component}}},
        {"unchanged": True},
        [Trace("field", data, {})],
    )


def signals(diagrams):
    return {
        (s["component"], s["channel"]) for d in diagrams for s in d.signals
    }


def test_profiles_are_additive_and_semantic_aliases_preserve_distinct_values():
    src = source()
    results = [
        prepare_diagrams(src, profile=p, full_resolution=True)
        for p in ("overview", "detailed", "debug")
    ]
    overview, detailed, debug = [signals(d) for d, _ in results]
    assert overview <= detailed <= debug
    assert ("field", "solar_operating_state") in detailed - overview
    assert ("field", "dt_s") in debug - detailed
    assert ("field", "charge_actual_temperature_k") not in debug
    # Numerically equal, physically upstream of the pipe: must survive.
    assert ("field", "collector_outlet_temperature_k") in debug
    assert ("field", "diagnostic_outlet_temperature_k") in debug
    assert results[-1][1][0]["alias_of"] == "field.outlet_temperature_k"
    raw, _ = prepare_diagrams(src, raw_channels=True)
    assert ("field", "charge_actual_temperature_k") in signals(raw)
    np.testing.assert_array_equal(
        src.traces[0].data["outlet_temperature_k"], [300, 310, 315, 320]
    )


def test_alias_requires_matching_timing():
    src = source()
    src.traces[0].metadata["channels"] = {
        "charge_actual_temperature_k": {
            "timing": "interval_end",
            "unit": "K",
            "kind": "continuous",
        }
    }
    diagrams, _ = prepare_diagrams(src, profile="debug")
    assert ("field", "charge_actual_temperature_k") in signals(diagrams)


def topology(branch=False):
    return {
        "plant": {
            "components": {
                name: {"model": "stationary_thermal_pipe", "medium": "water"}
                for name in ("a", "b", "c")
            },
            "connections": [
                {"from": "a.outlet", "to": "b.inlet"},
                {
                    "from": "a.outlet" if branch else "b.outlet",
                    "to": "c.inlet",
                },
            ],
        }
    }


def test_serial_and_parallel_topology_and_unknown_model():
    assert hydraulic_aliases(topology()) == {"b": "a", "c": "a"}
    assert hydraulic_aliases(topology(True)) == {}
    manifest = topology()
    manifest["plant"]["components"]["b"]["model"] = "unknown"
    assert hydraulic_aliases(manifest) == {}


def test_flow_and_step_aliases_use_native_grids():
    src = source(["mass_flow_kg_per_s"])
    src.manifest = topology()
    original = src.traces[0]
    src.traces = [replace(original, name=n) for n in ("c", "b", "a")]
    diagrams, aliases = prepare_diagrams(src, profile="debug")
    assert (
        len([s for s in signals(diagrams) if s[1] == "mass_flow_kg_per_s"])
        == 1
    )
    assert len([a for a in aliases if a["channel"] == "dt_s"]) == 2
    changed = {
        **original.data,
        "time_s": np.array([0.0, 2.0, 4.0, 6.0]),
        "dt_s": np.array([0.0, 2.0, 2.0, 2.0]),
    }
    src.traces[-1] = replace(src.traces[-1], data=changed)
    diagrams, _ = prepare_diagrams(src, profile="debug")
    assert len([s for s in signals(diagrams) if s[1] == "dt_s"]) == 2
    src.manifest = topology(True)
    diagrams, _ = prepare_diagrams(src, profile="debug")
    assert (
        len([s for s in signals(diagrams) if s[1] == "mass_flow_kg_per_s"])
        == 3
    )


def test_component_extension_and_event_metadata(monkeypatch):
    owner = ComponentPlots(
        signals={
            "switch": SignalDefinition(
                "custom", temporal="discrete_event", preserve_events=True
            )
        }
    )
    monkeypatch.setitem(COMPONENT_PLOTS, "new_model", owner)
    definition = signal_definition("switch", {}, {"model": "new_model"})
    assert definition.group == "custom"
    assert definition.preserve_events
    assert channel_metadata("irradiance_w_per_m2")["unit"] == "W/m²"
    assert (
        signal_definition(
            "threshold_0_energy_j",
            channel_metadata("threshold_0_energy_j"),
            {},
        ).role
        == "limit"
    )


def test_calendar_ratios_use_native_report_and_reduction_preserves_extrema():
    src = source()
    src.manifest["thermal_metrics"] = {
        "calendar": {
            "months": [
                {
                    "start_s": 0,
                    "end_s": 6,
                    "components": {
                        "field": {
                            "collector_efficiency_fraction": 0.123,
                            "exchanges": {"collector_energy_j": 120},
                        }
                    },
                }
            ]
        }
    }
    diagrams, _ = prepare_diagrams(src, max_points=2)
    monthly = next(d for d in diagrams if d.name == "months_solar")
    assert monthly.curves[0].values[0] == 0.123
    assert (
        next(
            s
            for d in diagrams
            for s in d.signals
            if s["channel"] == "collector_outlet_temperature_k"
        )["native_maximum_si"]
        == 320
    )
    cropped, _ = prepare_diagrams(src, start_s=1, end_s=5)
    assert not any(d.name == "months_solar" for d in cropped)


@pytest.mark.parametrize("renderer", ["plotly", "matplotlib"])
def test_direct_generator_source_without_archive(tmp_path, renderer):
    src = source()
    src.traces = iter(src.traces)
    paths = plot_run(
        None,
        output=tmp_path,
        source=src,
        renderer=renderer,
        profile="debug",
        max_points=4,
    )
    assert paths and all(p.exists() for p in paths)
    report = json.loads((tmp_path / "plot_manifest.json").read_text())
    assert report["sha256"] == {}
    assert report["energy_balance"] == {"unchanged": True}
    assert report["profile"] == "debug"


def test_selection_and_missing_signals():
    src = source(["collector_energy_j"])
    diagrams, _ = prepare_diagrams(src, groups=["solar"], components=["field"])
    assert {d.name for d in diagrams} == {"solar"}
    assert not prepare_diagrams(src, components=["absent"])[0]
    with pytest.raises(ValueError, match="profile"):
        prepare_diagrams(src, profile="invalid")


def test_explicit_alias_selection_and_native_power_extrema():
    src = source()
    diagrams, aliases = prepare_diagrams(
        src, channels=["field.charge_actual_temperature_k"]
    )
    assert signals(diagrams) == {("field", "charge_actual_temperature_k")}
    assert not aliases
    src.traces[0].data["collector_energy_j"] = np.array(
        [0.0, 20.0, 80.0, 120.0]
    )
    diagrams, _ = prepare_diagrams(src, max_points=2)
    power = next(
        s
        for d in diagrams
        for s in d.signals
        if s["channel"] == "collector_energy_j:interval_mean"
    )
    assert power["native_maximum_si"] == 30
    assert power["native_unit"] == "W"


def test_solar_coverage_keeps_initial_inventory_assignment_and_raw_arrays():
    src = source()
    src.manifest["plant"]["assemblies"] = {
        "loop": {"storage": "field", "buffer_charge_source": "pellet"}
    }
    data = src.traces[0].data
    for key in (
        "new_direct",
        "existing_direct",
        "ptes_discharge",
        "pellet_direct",
        "buffer_discharge",
        "delivered",
        "unmet",
    ):
        data[f"routing_{key}_energy_j"] = np.zeros(4)
    data["routing_ptes_discharge_energy_j"] = np.array([0.0, 10.0, 20.0, 30.0])
    data["routing_delivered_energy_j"] = np.array([0.0, 20.0, 40.0, 60.0])
    diagrams, _ = prepare_diagrams(src, full_resolution=True)
    coverage = next(
        c
        for d in diagrams
        for c in d.curves
        if c.channel == "solar_coverage_fraction"
    )
    np.testing.assert_allclose(coverage.values[1:], 0.5)
    assert "solar_coverage_fraction" not in data


def test_legacy_irradiance_declaration_repaired_without_mutation():
    src = source()
    trace = src.traces[0]
    trace.data["irradiance_w_per_m2"] = np.array([0.0, 100.0, 500.0, 200.0])
    declared = {"unit": "1", "kind": "interval_mean", "timing": "interval_end"}
    trace.metadata["channels"] = {"irradiance_w_per_m2": declared}
    diagrams, _ = prepare_diagrams(src)
    irradiance = next(
        c
        for d in diagrams
        for c in d.curves
        if c.channel == "irradiance_w_per_m2"
    )
    assert irradiance.unit == "W/m²"
    assert irradiance.style == "interval"
    assert declared["unit"] == "1"


def test_arithmetic_alias_requires_explicit_native_derivation():
    src = source(["collector_energy_j"])
    trace = src.traces[0]
    trace.data["mean_power_w"] = np.array([np.nan, 20.0, 20.0, 20.0])
    trace.metadata["channels"] = {
        "mean_power_w": {
            "unit": "W",
            "kind": "interval_mean",
            "timing": "interval_end",
            "derived_from": "collector_energy_j",
            "derivation": "native_interval_rate",
        }
    }
    diagrams, aliases = prepare_diagrams(src, profile="debug")
    assert ("field", "collector_energy_j:interval_mean") not in signals(
        diagrams
    )
    assert any(a.get("reason") == "native_interval_rate" for a in aliases)
    del trace.metadata["channels"]["mean_power_w"]["derivation"]
    diagrams, _ = prepare_diagrams(src, profile="debug")
    assert ("field", "collector_energy_j:interval_mean") in signals(diagrams)


def test_mixed_storage_aliases_are_model_specific():
    src = source(["outlet_temperature_k"])
    component = src.manifest["plant"]["components"]["field"]
    component.update(kind="thermal_storage", model="mixed_water_tank")
    trace = src.traces[0]
    for key in (
        "mean_temperature_k",
        "top_temperature_k",
        "bottom_temperature_k",
        "layer_0_temperature_k",
    ):
        trace.data[key] = trace.data["outlet_temperature_k"]
    diagrams, aliases = prepare_diagrams(src)
    assert ("field", "mean_temperature_k") in signals(diagrams)
    assert ("field", "layer_0_temperature_k") not in signals(diagrams)
    assert len(aliases) == 3
    component["model"] = "stratified_water_1d"
    diagrams, aliases = prepare_diagrams(src)
    assert ("field", "layer_0_temperature_k") in signals(diagrams)
    assert not aliases
