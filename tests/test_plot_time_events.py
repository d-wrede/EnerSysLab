"""Calendar coordinates and lossless mandatory display events."""

import numpy as np
import pytest

from enersyslab.plot_definitions import plot_event_indices, signal_definition
from enersyslab.plot_downsampling import coordinated_indices
from enersyslab.plotting import (
    Trace,
    axis_values,
    build_html_figure,
    interval_segments,
    prepare_curves,
)


def calendar_trace():
    return Trace(
        "weather",
        {},
        {
            "time_reference": {
                "origin": "January 1 00:00 MEZ of an abstract 365-day year",
                "source_time_offset_s": 86400,
            }
        },
    )


@pytest.mark.parametrize("days", [1, 31, 365, 4 * 365])
def test_calendar_offsets_and_repeated_nonleap_years(days):
    trace = calendar_trace()
    x = axis_values(trace, np.array([0.0, days * 86400]))
    assert x[0] == np.datetime64("2001-01-02")
    assert x[-1] > x[0]
    if days == 4 * 365:
        assert x[-1] == np.datetime64("2005-01-01")
        assert x[-1] - x[0] == np.timedelta64(4 * 365, "D")
    # No DST shift on the March transition.
    x = axis_values(trace, np.array([89.0, 90.0]) * 86400)
    assert x[1] - x[0] == np.timedelta64(24, "h")


def test_explicit_origin_relative_override_and_missing_time():
    trace = Trace(
        "state",
        {},
        {
            "time_reference": {
                "start_datetime": "2025-08-01T00:00:00+01:00",
                "source_time_offset_s": 3600,
            }
        },
    )
    x = axis_values(trace, np.array([7200.0, np.nan]))
    assert x[0] == np.datetime64("2025-08-01T03:00")
    assert np.isnat(x[1])
    trace.metadata["relative_time"] = True
    assert axis_values(trace, np.array([7200.0]))[0] == 2


def test_coordinated_selection_is_bounded_and_keeps_each_signal_peak():
    times = np.arange(1000.0)
    signals = [np.zeros(1000), np.zeros(1000)]
    signals[0][123], signals[1][777] = 4, -5
    indices = coordinated_indices(times, signals, 20)
    assert len(indices) <= 20
    assert {123, 777} <= set(indices)


def test_all_missing_boundaries_survive_tiny_budget():
    times = np.arange(100.0)
    values = np.ones(100) * 300
    values[20:25] = np.nan
    values[70:72] = np.nan
    trace = Trace(
        "tank",
        {"time_s": times, "dt_s": times * 0, "temperature_k": values},
        {},
    )
    log = []
    curves = prepare_curves(trace, max_points=2, reduction_log=log)
    curve = curves[0]
    assert {19, 20, 24, 25, 69, 70, 71, 72} <= set(curve.native_times)
    assert log[0]["budget_exceeded"]


def test_reduced_intervals_never_extend_into_omitted_intervals():
    times = np.arange(100.0)
    trace = Trace(
        "solar",
        {"time_s": times, "dt_s": times * 0, "heat_power_w": times**2},
        {"channels": {"heat_power_w": {"unit": "W", "kind": "interval_mean"}}},
    )
    curve = prepare_curves(trace, max_points=8)[0]
    x, y = interval_segments(curve)
    assert np.isnan(x[2::3]).all()
    np.testing.assert_array_equal(x[1::3] - x[::3], np.ones(len(curve.values)))
    assert np.isnan(y[2::3]).all()
    figure = build_html_figure(trace, [curve])
    assert figure.layout.hovermode == "closest"
    assert "Native time" not in figure.data[0].hovertemplate
    trace.metadata["debug"] = True
    assert (
        "Native interval"
        in build_html_figure(trace, [curve]).data[0].hovertemplate
    )


def test_multiple_reference_crossings_in_one_bin_are_retained():
    times = np.arange(100.0)
    actual = np.ones(100) * 350
    actual[[20, 22, 24]] = 290
    data = {
        "time_s": times,
        "dt_s": times * 0,
        "supply_temperature_k": actual,
        "supply_setpoint_temperature_k": np.ones(100) * 330,
    }
    trace = Trace("network", data, {})
    keys = list(data)[2:]
    definitions = {k: signal_definition(k, {"unit": "K"}, {}) for k in keys}
    events = plot_event_indices(trace, definitions, keys)
    curves = prepare_curves(trace, max_points=2, event_indices=events)
    assert {19, 20, 21, 22, 23, 24, 25} <= set(curves[0].native_times)


def test_calendar_renderer_uses_adaptive_date_ticks():
    trace = calendar_trace()
    times = np.arange(10.0) * 86400
    trace.data = {
        "time_s": times,
        "dt_s": np.r_[0, np.diff(times)],
        "temperature_k": times * 0 + 300,
    }
    figure = build_html_figure(trace, prepare_curves(trace))
    assert figure.layout.xaxis.type == "date"
    assert len(figure.layout.xaxis.tickformatstops) == 4
    assert "Synthetic" in figure.layout.xaxis2.title.text
    assert "%Y-%m-%d %H:%M:%S" in figure.data[0].hovertemplate


def test_activity_edges_keep_multiple_short_operating_intervals():
    times = np.arange(100.0)
    power = np.zeros(100)
    power[[20, 23, 27]] = 100
    trace = Trace(
        "boiler",
        {"time_s": times, "dt_s": times * 0, "heat_power_w": power},
        {"channels": {"heat_power_w": {"unit": "W", "kind": "interval_mean"}}},
    )
    curve = prepare_curves(trace, max_points=2)[0]
    assert {20, 23, 27} <= set(curve.native_times)
    assert {19, 22, 26} <= set(curve.interval_starts)


def test_different_component_grids_never_create_synchronous_samples():
    from enersyslab.plot_definitions import TraceSource, prepare_diagrams

    traces = []
    native = {}
    for component, step in [("a", 7.0), ("b", 11.0)]:
        times = np.arange(0, 1000, step)
        native[component] = times
        traces.append(
            Trace(
                component,
                {
                    "time_s": times,
                    "dt_s": np.r_[0, np.diff(times)],
                    "temperature_k": 300 + np.sin(times),
                },
                {},
            )
        )
    diagrams, _ = prepare_diagrams(TraceSource({}, {}, traces), max_points=8)
    for diagram in diagrams:
        for curve in diagram.curves:
            assert set(curve.native_times) <= set(native[diagram.name])
