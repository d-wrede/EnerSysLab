"""Plot budgets, extrema, native timing and CLI overrides."""

import hashlib
import json
from pathlib import Path

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402

from enersyslab.cli import main  # noqa: E402
from enersyslab.plot_downsampling import (  # noqa: E402
    minmax_indices,
    point_budget,
    select_indices,
)
from enersyslab.plotting import (  # noqa: E402
    Trace,
    build_figures,
    interval_mean,
    load_run,
    plot_run,
)
from tests.test_plotting import saved_run  # noqa: E402


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (1, 500),
        (28, 2688),
        (30, 2880),
        (31, 2976),
        (60, 2976),
        (365, 8760),
        (5 * 365, 43800),
        (10 * 365, 50000),
    ],
)
def test_automatic_budget(days, expected):
    assert point_budget(days * 86400) == expected


@pytest.mark.parametrize("years", [1, 10])
def test_large_native_trace_preserves_extrema_and_budget(years):
    times = np.arange(0, years * 365 * 86400 + 1, 75.0)
    assert len(times) > 400_000
    values = np.sin(times / 86400)
    values[12345], values[12346] = 50, -40
    budget = point_budget(times[-1])
    indices = minmax_indices(times, values, budget)
    assert len(indices) <= budget
    assert indices[0] == 0 and indices[-1] == len(times) - 1
    assert {12345, 12346} <= set(indices)
    assert np.all(np.diff(indices) > 0)


def test_irregular_time_bins_keep_local_extrema_not_sample_count_bins():
    # Most samples lie in the first second, but both temporal bins must retain
    # their own extrema, including the sparsely sampled second half.
    times = np.r_[np.linspace(0, 1, 1000), 51, 60, 70, 80, 90, 100]
    values = np.zeros(len(times))
    values[20], values[50], values[-5], values[-3] = 20, -10, 4, -3
    indices = minmax_indices(times, values, 6)
    np.testing.assert_array_equal(values[indices], [0, 20, -10, 4, -3, 0])
    np.testing.assert_array_equal(
        times[indices][-4:], [times[50], 60, 80, 100]
    )


def test_nan_gaps_duplicates_and_tiny_budgets():
    times = np.repeat(np.arange(100.0), 2)
    values = np.sin(times)
    values[50:54] = np.nan
    for budget in [2, 3, 4, 5, 6, 9, 20]:
        indices = minmax_indices(times, values, budget)
        assert len(indices) <= budget
        assert indices[0] == 0 and indices[-1] == len(times) - 1
        assert np.all(np.diff(indices) > 0)
    indices = minmax_indices(times, values, 20)
    assert np.isnan(values[indices]).any()
    all_nan = minmax_indices(times, np.full(len(times), np.nan), 20)
    assert len(all_nan) <= 20
    duplicate_only = minmax_indices(np.zeros(200), values, 20)
    assert len(duplicate_only) <= 20
    edges, rates = interval_mean(np.array([0, 1, 1, 2]), np.arange(4.0))
    np.testing.assert_array_equal(edges, [0, 1, 1, 2])
    np.testing.assert_array_equal(rates, [1, np.nan, 1])


def test_switches_and_chattering_warn_only_when_transitions_exceed_budget():
    times = np.arange(1000.0)
    values = ((times >= 100) & (times < 500)).astype(float)
    indices, method = select_indices(times, values, 10, discrete=True)
    np.testing.assert_array_equal(indices, [0, 100, 500, 999])
    assert method == "transitions"
    with pytest.warns(
        UserWarning, match="switching points exceed plot budget"
    ):
        indices, method = select_indices(
            times, times % 2, 10, discrete=True, name="pump"
        )
    assert len(indices) == len(times)
    assert method == "transitions_budget_exceeded"


def test_cropping_precedes_reduction_and_keeps_cumulative_native_values():
    times = np.arange(10001.0)
    temperature = np.zeros(len(times)) + 300
    temperature[5001] = 400
    trace = Trace(
        "tank",
        {
            "time_s": times,
            "dt_s": np.r_[0, np.ones(10000)],
            "temperature_k": temperature,
            "flow_energy_j": times**2,
        },
        {},
    )
    log = []
    figures = build_figures(
        trace, start_s=5000, end_s=5100, max_points=10, reduction_log=log
    )
    line = figures["signals_K"].axes[0].lines[0]
    assert len(line.get_xdata()) <= 10
    assert max(line.get_ydata()) == pytest.approx(126.85)
    energy = figures["energies_J"].axes[0].lines[0]
    np.testing.assert_allclose(
        energy.get_ydata()[[0, -1]], np.array([5000, 5100]) ** 2 / 3.6e9
    )
    assert all(row["original_points"] <= 101 for row in log)
    plt.close("all")
    figures = build_figures(trace, full_resolution=True)
    np.testing.assert_array_equal(
        figures["signals_K"].axes[0].lines[0].get_xdata(), times / 3600
    )
    plt.close("all")


@pytest.mark.parametrize("kind", ["discrete", "interval_mean"])
def test_reduced_stairs_preserve_interval_start_semantics(kind):
    times = np.arange(101.0)
    values = np.zeros(101)
    values[21:41] = 10
    trace = Trace(
        "pump",
        {
            "time_s": times,
            "dt_s": np.r_[0, np.ones(100)],
            "applied": values,
        },
        {
            "channels": {
                "applied": {
                    "kind": kind,
                    "unit": "1",
                    "timing": "interval_end",
                }
            }
        },
    )
    figures = build_figures(trace, start_s=10.5, end_s=70.5, max_points=10)
    line = figures["signals_1"].axes[0].lines[0]
    from types import SimpleNamespace

    vertices = line.get_xdata().reshape(-1, 3) * 3600
    stairs = SimpleNamespace(
        edges=np.r_[vertices[:, 0], vertices[-1, 1]] / 3600,
        values=line.get_ydata().reshape(-1, 3)[:, 0],
    )
    assert np.isnan(vertices[:, 2]).all()
    assert np.all(vertices[:, 1] - vertices[:, 0] == pytest.approx(1))
    assert len(stairs.edges) <= 10
    assert stairs.edges[0] * 3600 == pytest.approx(10)
    assert stairs.edges[-1] * 3600 == pytest.approx(71)
    assert 20 in np.round(stairs.edges * 3600)
    assert 40 in np.round(stairs.edges * 3600)
    np.testing.assert_array_equal(
        stairs.values,
        values[np.rint(stairs.edges[:-1] * 3600).astype(int) + 1],
    )
    plt.close("all")


def test_loader_allows_nan_gaps_and_zero_duration_event_rows(tmp_path):
    run = saved_run(tmp_path / "run", optional=False)
    csv_path = run / "another_store.csv"
    csv_path.write_text(
        "time_s,dt_s,temperature_k\n0,0,300\n10,10,nan\n10,0,301\n20,10,302\n"
    )
    _, _, traces = load_run(run)
    assert np.isnan(traces[0].data["temperature_k"][1])
    assert len(plot_run(run, format="png")) == 2


@pytest.mark.parametrize("format", ["html", "png"])
def test_cli_modes_manifest_and_original_files_unchanged(
    tmp_path, capsys, format
):
    run = saved_run(tmp_path / "run")
    originals = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in run.iterdir()
    }
    for options, budget in [
        (["--max-points", "2"], 2),
        (["--full-resolution"], None),
    ]:
        assert main(["plot", str(run), "--format", format, *options]) == 0
        report = json.loads((run / "plots/plot_manifest.json").read_text())
        assert report["max_points"] == budget
        assert report["curves"]
        for curve in report["curves"]:
            if budget is None:
                assert curve["original_points"] == curve["displayed_points"]
                assert curve["method"] == "none"
            else:
                assert (
                    curve["displayed_points"] <= budget
                    or curve["budget_exceeded"]
                )
                assert (curve["displayed_edges"] or 0) <= budget + 1 or curve[
                    "budget_exceeded"
                ]
    assert originals == {
        name: hashlib.sha256((run / name).read_bytes()).hexdigest()
        for name in originals
    }
    assert (
        main(["plot", str(run), "--full-resolution", "--max-points", "10"])
        == 1
    )
    assert "cannot be combined" in capsys.readouterr().err
    assert main(["plot", str(run), "--max-points", "1"]) == 1
    assert main(["plot", str(run), "--max-points", "50001"]) == 1


def test_each_csv_is_parsed_once_for_multiple_plots(tmp_path, monkeypatch):
    run = saved_run(tmp_path / "run")
    calls = []
    original = np.loadtxt

    def load(*args, **kwargs):
        calls.append(Path(args[0].name).name)
        return original(*args, **kwargs)

    monkeypatch.setattr(np, "loadtxt", load)
    assert len(plot_run(run, format="png")) == 5
    assert calls == ["another_store.csv"]


@pytest.mark.parametrize("years", [1, 10])
def test_all_curve_types_obey_automatic_budget_in_large_figures(years):
    times = np.linspace(0, years * 365 * 86400, 420_481)
    temperature = 300 + np.sin(times / 86400)
    temperature[100] = 400
    trace = Trace(
        "storage",
        {
            "time_s": times,
            "dt_s": np.r_[0, np.diff(times)],
            "temperature_k": temperature,
            "layer_0_temperature_k": temperature,
            "flow_energy_j": times * 1000,
            "pump_command": (times > times[-1] / 2),
            "irradiance": np.sin(times / 86400) ** 2,
        },
        {
            "channels": {
                "irradiance": {
                    "kind": "interval_mean",
                    "unit": "W/m²",
                }
            }
        },
    )
    log = []
    figures = build_figures(trace, reduction_log=log)
    budget = point_budget(times[-1])
    assert log and {row["kind"] for row in log} == {
        "continuous",
        "discrete",
        "interval_mean",
        "cumulative",
    }
    for fig in figures.values():
        for line in fig.axes[0].lines:
            assert (
                np.count_nonzero(np.isfinite(line.get_xdata())) <= 2 * budget
            )
        for patch in fig.axes[0].patches:
            assert len(patch.get_data().edges) <= budget
    assert max(
        figures["layers"].axes[0].lines[0].get_ydata()
    ) == pytest.approx(126.85)
    plt.close("all")


def test_monthly_window_uses_four_points_per_hour_budget():
    times = np.arange(0, 365 * 86400 + 1, 75.0)
    trace = Trace(
        "tank",
        {
            "time_s": times,
            "dt_s": np.r_[0, np.diff(times)],
            "temperature_k": 300 + np.sin(times / 3600),
        },
        {},
    )
    log = []
    figures = build_figures(
        trace, start_s=100 * 86400, end_s=130 * 86400, reduction_log=log
    )
    curve = figures["signals_K"].axes[0].lines[0]
    assert 2190 < len(curve.get_xdata()) <= 2880
    assert all(row["source_points"] > 400_000 for row in log)
    assert all(row["original_points"] == 34561 for row in log)
    plt.close("all")
