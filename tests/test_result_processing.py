"""Export consumers preserve native accounting and accepted-step semantics."""

import json
from pathlib import Path

import numpy as np
import pytest
from pathsim.blocks import ODE

from enersyslab.cli import main
from enersyslab.config import load_configuration
from enersyslab.plotting import load_run, plot_run
from enersyslab.result_processing import (
    AcceptedJournal,
    ColumnRecords,
    ResultBundle,
    ResultExport,
)
from enersyslab.results import channel_metadata

ROOT = Path(__file__).parents[1]
LOOP = ROOT / "examples/thermal_loop/scenarios/synthetic.yaml"
ROUTED = ROOT / "examples/modular_routing/scenario.yaml"


def test_journal_detaches_records_transposes_and_clears():
    journal = AcceptedJournal()
    try:
        for i in range(3):
            journal.append({"nested": {"power": float(i)}, "ports": (i, -i)})
        rows = ColumnRecords(journal)
        assert dict(rows[1]["nested"]) == {"power": 1.0}
        np.testing.assert_array_equal(rows[2]["ports"], (2, -2))
        sample = journal[0]
        sample["nested"]["power"] = 999
        assert journal[0]["nested"]["power"] == 0
        assert [r["nested"]["power"] for r in journal] == [0, 1, 2]
        journal.clear()
        assert len(journal) == 0
    finally:
        journal.close()


def test_synthetic_summary_direct_plots_and_restart(tmp_path):
    out = tmp_path / "summary"
    assert (
        main(
            [
                "simulate",
                str(LOOP),
                "--output",
                str(out),
                "--export-profile",
                "summary",
                "--plots",
                "overview",
            ]
        )
        == 0
    )
    assert not list(out.glob("*.csv"))
    assert list((out / "plots").glob("*.html"))
    assert (out / "restart_state.yaml").exists()
    _, scenario = load_configuration(LOOP, initial_state_from=out)
    assert scenario.initial_state["tank"]["temperature_k"] > 323.15
    with pytest.raises(ValueError, match="Summary|no time series"):
        load_run(out)


def test_reduced_endpoint_export_preserves_peak_gaps_and_native_extrema(
    tmp_path,
):
    times = np.arange(100, dtype=float)
    values = np.full(100, 320.0)
    values[41] = 380
    values[60:65] = np.nan
    steps = np.r_[0, np.ones(99)]
    channel = "mean_temperature_k"
    spec = {
        "file": "tank.csv",
        "model": "mixed_water_tank",
        "channels": {channel: channel_metadata(channel)},
    }
    bundle = ResultBundle(
        {
            "result_version": "2.0",
            "results": {"tank": spec},
            "duration_s": 99,
            "scenario": {"duration_s": 99},
        },
        {},
        {"tank": (times, steps, {channel: values}, set())},
        {},
        {},
    )
    bundle.export(
        tmp_path,
        ResultExport(
            profile="selected",
            channels=[channel],
            max_points=12,
        ),
    )
    _, _, traces = load_run(tmp_path)
    trace = traces[0]
    assert len(trace.times) < len(times)
    assert 41 in trace.times
    assert {59, 60, 64, 65} <= set(trace.times)
    assert trace.metadata["resolution"] == "reduced_endpoint"
    assert (
        trace.metadata["native_extrema"][channel]["native_maximum_si"] == 380
    )
    with pytest.raises(ValueError, match="Native resolution"):
        plot_run(tmp_path, full_resolution=True)
    from enersyslab.result_source import TraceSource

    with pytest.raises(ValueError, match="Native resolution"):
        plot_run(
            None,
            output=tmp_path / "direct",
            full_resolution=True,
            source=TraceSource(bundle.manifest, {}, traces),
        )


def test_profiles_require_selection_and_reduction_requires_selected():
    with pytest.raises(ValueError, match="requires components"):
        ResultExport(profile="selected")
    with pytest.raises(ValueError, match="requires the selected"):
        ResultExport(profile="full", max_points=10)


@pytest.fixture
def routed_builder():
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.modular_config import load_modular
    from enersyslab.modular_runtime import build_modular

    def build(profile, *, reject=False):
        config = load_modular(ROUTED, duration_s=150 if not reject else 2)
        config.scenario.result_export = ResultExport(
            profile=profile,
            components=["buffer"],
            channels=["mean_temperature_k", "stored_energy_j"],
        )
        runtime = build_modular(config)
        if reject:
            runtime.simulation.add_block(ODE(lambda x, u, t: -x, 1.0))
        return runtime

    return build


def test_export_profiles_identical_accounting_restart_and_selected_columns(
    tmp_path,
    routed_builder,
    monkeypatch,
):
    reports = []
    for profile in ("full", "selected", "summary"):
        runtime = routed_builder(profile)
        result = runtime.export(tmp_path / profile)
        reports.append(
            {
                p.name: p.read_bytes()
                for p in (tmp_path / profile).iterdir()
                if p.name
                in (
                    "energy_balance.json",
                    "calendar_energy_report.json",
                    "thermal_metrics.json",
                    "routing_summary.json",
                    "restart_state.yaml",
                )
            }
        )
        if profile != "full":
            assert "intervals" not in result["assemblies"]["thermal"]
            assert isinstance(
                runtime.assemblies["thermal"].view.coordinator.rows,
                AcceptedJournal,
            )
    assert reports[0] == reports[1] == reports[2]
    assert not list((tmp_path / "summary").glob("*.csv"))
    assert [p.name for p in (tmp_path / "selected").glob("*.csv")] == [
        "buffer.csv"
    ]
    _, _, selected = load_run(tmp_path / "selected")
    assert set(selected[0].data) == {
        "time_s",
        "dt_s",
        "mean_temperature_k",
        "stored_energy_j",
    }
    with pytest.raises(ValueError, match="unavailable"):
        plot_run(
            tmp_path / "selected", channels=["ptes.layer_0_temperature_k"]
        )
    from enersyslab.modular_config import load_modular

    restarted = load_modular(ROUTED, initial_state_from=tmp_path / "summary")
    expected = runtime.result_bundle.restart["ptes"]["temperatures_deg_c"]
    np.testing.assert_allclose(
        restarted.scenario.initial_state["ptes"].temperatures_k,
        np.array(expected) + 273.15,
    )
    # Native reports are reused rather than reconstructed from projected data.
    import enersyslab.runtime_thermal as thermal

    monkeypatch.setattr(
        thermal, "evaluate", lambda *a, **k: pytest.fail("recomputed")
    )
    _, _, projected = load_run(
        tmp_path / "full",
        components=["buffer"],
        channels=["mean_temperature_k"],
    )
    assert len(projected) == 1
    assert set(projected[0].data) == {"time_s", "dt_s", "mean_temperature_k"}


def test_rejected_trials_never_enter_journal_and_reset_is_deterministic(
    routed_builder,
):
    runtime = routed_builder("summary", reject=True)
    result = runtime.run()
    assert result["rejected_attempts"] > 0
    coordinator = runtime.assemblies["thermal"].view.coordinator
    rows = list(coordinator.rows)
    assert len(rows) == result["accepted_intervals"]
    np.testing.assert_allclose(
        np.diff([0, *[r["time_s"] for r in rows]]),
        [r["dt_s"] for r in rows],
    )
    assert all(
        before == after
        for ok, before, after in runtime.simulation.attempts
        if not ok
    )
    assert runtime.run() == result


def test_cli_overrides_configured_export_and_native_interval_reduction_refused(
    tmp_path,
    routed_builder,
):
    runtime = routed_builder("summary")
    runtime.config.scenario.result_export = ResultExport(
        profile="selected",
        channels=["heat_power_w"],
        max_points=5,
    )
    runtime.run()
    with pytest.raises(ValueError, match="endpoint states only"):
        runtime.result_bundle.export(
            tmp_path / "invalid", runtime.config.scenario.result_export
        )
    out = tmp_path / "full"
    assert (
        main(
            [
                "simulate",
                str(LOOP),
                "--output",
                str(out),
                "--export-profile",
                "selected",
                "--export-component",
                "tank",
                "--export-channel",
                "mean_temperature_k",
            ]
        )
        == 0
    )
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["result_export"]["profile"] == "selected"


def test_journal_preparation_is_invisible_until_commit():
    journal = AcceptedJournal()
    try:
        abandoned = journal.stage({"time_s": 1})
        assert len(journal) == 0
        assert list(journal) == []
        accepted = journal.stage({"time_s": 2})
        journal.commit(accepted)
        assert journal[0] == {"time_s": 2}
        assert abandoned != accepted
    finally:
        journal.close()


def test_journal_io_failure_precedes_physical_install(
    routed_builder, monkeypatch
):
    runtime = routed_builder("summary")
    coordinator = runtime.assemblies["thermal"].view.coordinator
    before = runtime.simulation.audit()
    coordinator.buffer(75)
    coordinator.step(0, 75)

    def failed_stage(row):
        raise OSError("recording unavailable")

    monkeypatch.setattr(coordinator.rows, "stage", failed_stage)
    with pytest.raises(OSError, match="recording unavailable"):
        runtime.simulation.blocks[0].sample(75, 75)
    assert runtime.simulation.audit() == before
    assert len(coordinator.rows) == 0


def test_window_loading_retains_neighbours_and_full_native_extrema(tmp_path):
    times = np.arange(40000, dtype=float)
    values = np.full(len(times), 320.0)
    values[123] = 380
    channel = "mean_temperature_k"
    spec = {
        "file": "tank.csv",
        "model": "mixed_water_tank",
        "channels": {channel: channel_metadata(channel)},
    }
    bundle = ResultBundle(
        {
            "result_version": "2.0",
            "results": {"tank": spec},
            "duration_s": times[-1],
            "scenario": {"duration_s": times[-1]},
        },
        {},
        {
            "tank": (
                times,
                np.r_[0, np.ones(len(times) - 1)],
                {channel: values},
                set(),
            )
        },
        {},
        {"thermal_metrics.json": {}},
    )
    bundle.export(tmp_path, ResultExport())
    _, _, traces = load_run(
        tmp_path, channels=[channel], start_s=20000, end_s=20010
    )
    trace = traces[0]
    np.testing.assert_array_equal(trace.times, np.arange(19999, 20012))
    assert (
        trace.metadata["native_extrema"][channel]["native_maximum_si"] == 380
    )


def test_protected_archive_rejected_before_snapshot_write(
    tmp_path, routed_builder
):
    (tmp_path / ".keep").touch()
    runtime = routed_builder("full")
    with pytest.raises(ValueError, match="Protected"):
        runtime.export(tmp_path)
    assert list(tmp_path.iterdir()) == [tmp_path / ".keep"]


@pytest.mark.parametrize(
    "entry",
    ["modular_thermal/charging.yaml", "modular_heat_supply/scenario.yaml"],
)
def test_reference_assemblies_summary_omits_native_history(tmp_path, entry):
    pytest.importorskip("thermal_energy_storage_model")
    out = tmp_path / "summary"
    assert (
        main(
            [
                "simulate",
                str(ROOT / "examples" / entry),
                "--duration-s",
                "10",
                "--export-profile",
                "summary",
                "--output",
                str(out),
            ]
        )
        == 0
    )
    assert not list(out.glob("*.csv"))
    result = json.loads((out / "modular_result.json").read_text())
    assert not result.get("intervals")
    assert "dt_s" not in result
    assert result["accepted_intervals"] > 0


def test_saved_read_and_replay_import_without_renderers_or_solver(tmp_path):
    import subprocess
    import sys

    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "results": {"tank": {"file": "tank.csv"}},
            }
        )
    )
    (tmp_path / "energy_balance.json").write_text("{}")
    (tmp_path / "tank.csv").write_text(
        "time_s,dt_s,temperature_k\n0,0,320\n1,1,321\n"
    )
    probe = """
import importlib.abc
import sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = {"enersyslab.plotting", "matplotlib", "plotly", "pathsim"}
        if fullname in blocked:
            raise ImportError("forbidden dependency: " + fullname)
sys.meta_path.insert(0, Block())
from enersyslab.result_source import load_run
from enersyslab import replay
assert len(load_run(sys.argv[1])[2]) == 1
"""
    completed = subprocess.run(
        [sys.executable, "-c", probe, str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_cli_profile_override_preserves_independent_plot_options():
    from argparse import Namespace
    from types import SimpleNamespace

    from enersyslab.result_processing import PlotRequest, apply_cli_requests

    scenario = SimpleNamespace(
        result_export=ResultExport(
            profile="selected", channels=["mean_temperature_k"], max_points=5
        ),
        result_plots=PlotRequest(renderer="matplotlib", components=["tank"]),
    )
    apply_cli_requests(
        scenario, Namespace(export_profile="full", plots="detailed")
    )
    assert scenario.result_export.profile == "full"
    assert scenario.result_export.max_points is None
    assert scenario.result_plots.renderer == "matplotlib"
    assert scenario.result_plots.components == ["tank"]


def test_journal_columns_preserve_fractional_values_after_integer_zero():
    journal = AcceptedJournal()
    try:
        journal.append({"power": 0, "ports": (0, 0)})
        journal.append({"power": 0.125, "ports": (1.25, -0.5)})
        rows = ColumnRecords(journal)
        assert rows[1]["power"] == 0.125
        np.testing.assert_array_equal(rows[1]["ports"], (1.25, -0.5))
    finally:
        journal.close()


def test_solar_transitions_have_identical_native_arrays_for_journal_and_full():
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.modular_config import load_modular
    from enersyslab.modular_runtime import build_modular

    bundles = []
    for profile in ("full", "summary"):
        config = load_modular(ROUTED)
        config.scenario.result_export = ResultExport(profile=profile)
        runtime = build_modular(config)
        runtime.run()
        bundles.append(runtime.result_bundle)
    assert bundles[0].documents == bundles[1].documents
    for name in bundles[0].traces:
        full = bundles[0].traces[name]
        journal = bundles[1].traces[name]
        np.testing.assert_array_equal(full[0], journal[0])
        np.testing.assert_array_equal(full[1], journal[1])
        assert full[2].keys() == journal[2].keys()
        for key in full[2]:
            np.testing.assert_array_equal(full[2][key], journal[2][key])


def test_multi_year_native_reports_survive_summary_and_selected_export(
    tmp_path,
):
    from types import SimpleNamespace

    from enersyslab.results import read_result_json
    from enersyslab.runtime_thermal import evaluate

    year = 365 * 86400
    times = np.array([0, 31 * 86400 - 10, 31 * 86400 + 10, year + 60], float)
    dt = np.r_[0, np.diff(times)]
    data = {
        "heat_power_w": np.array([0, 100, 200, 150], float),
        "irradiance_w_per_m2": np.array([0, 500, 1000, 750], float),
        "mass_flow_kg_per_s": np.array([0, 1, 1, 1], float),
    }
    traces = {"solar": (times, dt, data, set())}
    metrics = evaluate(
        traces,
        {
            "solar": SimpleNamespace(
                kind="solar_thermal", parameters={"reference_area_m2": 1}
            )
        },
        {},
        {},
    )
    spec = {
        "file": "solar.csv",
        "model": "quadratic_collector",
        "channels": {k: channel_metadata(k) for k in data},
    }
    bundle = ResultBundle(
        {
            "result_version": "2.0",
            "results": {"solar": spec},
            "duration_s": times[-1],
            "scenario": {"duration_s": times[-1]},
        },
        {},
        traces,
        {},
        {"thermal_metrics.json": metrics},
    )
    for profile in ("summary", "selected"):
        out = tmp_path / profile
        bundle.export(
            out, ResultExport(profile=profile, channels=["heat_power_w"])
        )
        saved = read_result_json(out / "thermal_metrics.json")
        periods = saved["calendar"]["years"]
        assert len(periods) == 2
        assert sum(
            p["aggregate"]["solar"]["exchanges"]["collector_energy_j"]
            for p in periods
        ) == pytest.approx(np.sum(data["heat_power_w"] * dt))
