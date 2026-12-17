"""Offline HTML export and renderer-independent native timing."""

import hashlib
import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

from enersyslab.cli import main
from enersyslab.plotting import (
    Trace,
    build_html_figure,
    prepare_curves,
)
from tests.test_plotting import saved_run


def timing_trace():
    times = np.arange(101.0)
    temperature = 300 + np.sin(times)
    temperature[30:35] = np.nan
    return Trace(
        "ptes",
        {
            "time_s": times,
            "dt_s": np.r_[0, np.diff(times)],
            "temperature_k": temperature,
            "applied_temperature_k": times + 300,
            "pump_command": (times >= 40).astype(float),
            "flow_energy_j": times**2 * 1000,
            "pump_running_time_s": times,
            "layer_0_temperature_k": times + 300,
            "layer_1_temperature_k": times + 290,
        },
        {
            "channels": {
                "applied_temperature_k": {
                    "unit": "K",
                    "kind": "continuous",
                    "timing": "interval_end",
                },
            },
            "layers": {
                "channels": ["layer_1_temperature_k", "layer_0_temperature_k"],
                "heights_m": [0.5, 1.5],
            },
        },
    )


def test_shared_preparation_and_plotly_native_hover():
    trace = timing_trace()
    log = []
    curves = prepare_curves(
        trace, start_s=10.5, end_s=80.5, max_points=20, reduction_log=log
    )
    by_channel = {c.channel: c for c in curves if c.group != "layers"}
    applied = by_channel["applied_temperature_k"]
    assert applied.style == "interval"
    np.testing.assert_array_equal(applied.native_times, applied.x[:-1] + 1)
    np.testing.assert_allclose(applied.values, applied.native_times + 26.85)
    assert "pump_running_time_s:interval_mean" not in by_channel
    power = by_channel["flow_energy_j:interval_mean"]
    # Native d(E)/dt, even when selected intervals span many omitted samples.
    np.testing.assert_allclose(power.values, 2 * power.x[:-1] + 1)
    assert np.isnan(by_channel["temperature_k"].values).any()
    command = by_channel["pump_command"]
    assert command.style == "post"
    assert command.x[np.flatnonzero(command.values)[0]] == 40
    assert all(c.x[0] == 10 and c.x[-1] == 81 for c in curves)
    assert all(r["displayed_points"] <= 20 for r in log)
    fig = build_html_figure(trace, curves, reduced=True)
    assert fig.layout.hovermode == "closest"
    assert fig.layout.hoversubplots == "single"
    assert len({c.xaxis for c in fig.data}) > 1
    assert len({c.legend for c in fig.data}) > 1
    assert fig.layout.xaxis.matches is not None
    assert "Reduced" in fig.layout.title.text
    layers = [c for c in fig.data if c.name in ("1.5 m", "0.5 m")]
    assert [c.name for c in layers] == ["1.5 m", "0.5 m"]
    assert [c.line.color for c in layers] == ["#b40426", "#3b4cc0"]
    assert "°C" in layers[0].hovertemplate
    for c in fig.data:
        assert "Native time" not in c.hovertemplate
        assert c.connectgaps is False
    held = next(c for c in fig.data if c.name == "Applied Temperature")
    assert held.line.shape == "hv"
    np.testing.assert_array_equal(
        held.customdata[::3, 0], applied.native_times
    )
    np.testing.assert_array_equal(
        held.customdata[::3, 2], applied.interval_ends
    )


@pytest.mark.parametrize("version", [None, "1.0"])
def test_cli_copied_html_offline_without_runtime_or_matplotlib(
    tmp_path, version
):
    source = saved_run(tmp_path / "source")
    manifest_path = source / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if version:
        manifest.update(
            result_version=version,
            results={
                "another_store": {"file": "another_store.csv"},
            },
        )
        manifest_path.write_text(json.dumps(manifest))
    run = tmp_path / "portable"
    shutil.copytree(source, run)
    shutil.rmtree(source)
    hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in run.iterdir()
    }
    script = """
import sys
class NoRuntime:
    def find_spec(self, fullname, *args):
        if fullname.startswith(('pathsim', 'thermal_energy_storage_model',
                                'enersyslab.simulation', 'matplotlib')):
            raise AssertionError('Forbidden HTML import: ' + fullname)
sys.meta_path.insert(0, NoRuntime())
from enersyslab.cli import main
raise SystemExit(main(['plot', sys.argv[1]]))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(run)],
        env={**os.environ, "DISPLAY": ""},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    html = (run / "plots/another_store.html").read_text()
    assert 'src="plotly.min.js"' in html
    assert 'src="https://' not in html
    assert (run / "plots/plotly.min.js").stat().st_size > 1_000_000
    report = json.loads((run / "plots/plot_manifest.json").read_text())
    assert report["format"] == "html"
    assert report["renderer"] == "plotly"
    assert report["renderer_version"]
    assert report["files"] == ["another_store.html"]
    assert hashes == {
        name: hashlib.sha256((run / name).read_bytes()).hexdigest()
        for name in hashes
    }


def test_html_show_opens_local_browser_and_legacy_layer_indices(
    tmp_path, monkeypatch
):
    run = saved_run(tmp_path / "run")
    opened = []

    def open_html(path):
        opened.append(path.resolve().as_uri())
        return True

    monkeypatch.setattr("enersyslab.browser.open_html", open_html)
    assert main(["plot", str(run), "--show", "--full-resolution"]) == 0
    assert opened == [(run / "plots/another_store.html").as_uri()]
    trace = timing_trace()
    del trace.metadata["layers"]
    fig = build_html_figure(trace, prepare_curves(trace))
    assert [c.name for c in fig.data if c.name.startswith("Layer ")] == [
        "Layer 0",
        "Layer 1",
    ]


def test_failed_browser_open_preserves_all_exports(
    tmp_path, monkeypatch, capsys
):
    run = saved_run(tmp_path / "run")
    shutil.copy(run / "another_store.csv", run / "second.csv")
    calls = []

    def fail_open(path):
        calls.append(path)
        # Browser requests happen only after the complete export and manifest.
        assert (run / "plots/second.html").exists()
        assert (run / "plots/plot_manifest.json").exists()
        return False

    monkeypatch.setattr("enersyslab.browser.open_html", fail_open)
    assert main(["plot", str(run), "--show"]) == 0
    assert len(calls) == 1
    assert capsys.readouterr().err.count("Could not open") == 1


@pytest.mark.parametrize(
    ("renderer", "format"), [("matplotlib", "png"), ("plotly", "html")]
)
def test_cli_renderer_selection(tmp_path, monkeypatch, renderer, format):
    run = saved_run(tmp_path / "run", optional=False)
    shown = []
    monkeypatch.setattr("matplotlib.pyplot.show", lambda: shown.append(True))
    monkeypatch.setattr("enersyslab.browser.open_html", lambda path: True)
    assert main(["plot", str(run), "--renderer", renderer, "--show"]) == 0
    report = json.loads((run / "plots/plot_manifest.json").read_text())
    assert report["renderer"] == renderer
    assert report["format"] == format
    assert all(name.endswith("." + format) for name in report["files"])
    assert bool(shown) == (renderer == "matplotlib")
    other = "html" if format == "png" else "png"
    assert (
        main(
            [
                "plot",
                str(run),
                "--renderer",
                renderer,
                "--format",
                other,
            ]
        )
        == 1
    )


def test_panel_order_independent_of_csv_order_and_local_legends():
    trace = timing_trace()
    trace.data["stored_energy_j"] = trace.times * 1e6
    trace.data["charge_interface_energy_j"] = trace.times * 1e-3
    trace.data["ground_near_wall_0_temperature_k"] = trace.times + 290
    fig = build_html_figure(trace, prepare_curves(trace))
    reversed_trace = Trace(
        trace.name, dict(reversed(list(trace.data.items()))), trace.metadata
    )
    reversed_fig = build_html_figure(
        reversed_trace, prepare_curves(reversed_trace)
    )
    titles = [a.text for a in fig.layout.annotations]
    assert titles == [a.text for a in reversed_fig.layout.annotations]
    assert titles[:3] == [
        "Temperature [°C]",
        "Water layer temperature [°C]",
        "Ground temperature [°C]",
    ]
    assert titles[-1] == "Accepted step size [s]"
    assert "Thermal inventory change [MWh]" in titles
    assert "Interface diagnostics [MWh]" in titles
    assert "Interface diagnostics [kW]" in titles
    for trace in fig.data:
        row_suffix = trace.yaxis.removeprefix("y")
        assert trace.legend == "legend" + row_suffix
