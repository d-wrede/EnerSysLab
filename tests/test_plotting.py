"""Saved-run portability, native timing and rendering semantics."""

import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402

from enersyslab.cli import main  # noqa: E402
from enersyslab.config import load_configuration  # noqa: E402
from enersyslab.plotting import (  # noqa: E402
    Trace,
    build_figures,
    interval_mean,
    load_run,
    plot_run,
)
from enersyslab.simulation import build_simulation  # noqa: E402
from tests.test_thermal_system import synthetic_case  # noqa: E402


def saved_run(directory, *, optional=True):
    directory.mkdir()
    columns = ["time_s", "dt_s", "temperature_k"]
    rows = [[0, 0, 300], [10, 10, 301], [40, 30, 302], [45, 5, 303]]
    if optional:
        columns += ["flow_energy_j", "pump_command"]
        for row, energy, command in zip(
            rows, [0, 100000, 700000, 750000], [0, 1, 0, 1], strict=True
        ):
            row += [energy, command]
    with (directory / "another_store.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(rows)
    (directory / "manifest.json").write_text(
        json.dumps(
            {
                "scenario": {"plant": "/does/not/exist.yaml"},
                "sha256": {"/missing/weather.csv": "old-hash"},
            }
        )
    )
    (directory / "energy_balance.json").write_text('{"another_store": {}}')
    return directory


@pytest.mark.parametrize(
    "mean_channel", ["temperature_k", "mean_temperature_k"]
)
def test_native_points_steps_and_interval_mean_semantics(
    tmp_path, mean_channel
):
    run = saved_run(tmp_path / "run")
    _, _, traces = load_run(run)
    traces[0].data[mean_channel] = traces[0].data.pop("temperature_k")
    figures = build_figures(traces[0])
    temperature = figures["signals_K"].axes[0].lines[0]
    np.testing.assert_array_equal(
        temperature.get_xdata() * 3600, [0, 10, 40, 45]
    )
    np.testing.assert_allclose(
        temperature.get_ydata(), [26.85, 27.85, 28.85, 29.85]
    )
    assert temperature.get_label() == "Mean Temperature"
    assert figures["signals_K"].axes[0].get_ylabel() == "°C"
    command = figures["signals_1"].axes[0].lines[0]
    assert command.get_drawstyle() == "steps-post"
    steps = figures["steps"].axes[0].lines[0]
    np.testing.assert_array_equal(steps.get_ydata(), [0, 10, 30, 5])
    edges, powers = interval_mean(
        traces[0].times, traces[0].data["flow_energy_j"]
    )
    np.testing.assert_array_equal(edges, [0, 10, 40, 45])
    np.testing.assert_array_equal(powers, [10000, 20000, 10000])
    artist = figures["power"].axes[0].lines[0]
    vertices = artist.get_xdata().reshape(-1, 3) * 3600
    np.testing.assert_allclose(vertices[:, 0], edges[:-1])
    np.testing.assert_allclose(vertices[:, 1], edges[1:])
    np.testing.assert_array_equal(artist.get_ydata()[::3], powers / 1000)
    plt.close("all")


def test_copied_legacy_headless_run_does_not_import_runtime(tmp_path):
    source = saved_run(tmp_path / "source")
    copied = Path(shutil.copytree(source, tmp_path / "copied"))
    shutil.rmtree(source)
    script = """
import sys
class NoRuntime:
    def find_spec(self, fullname, *args):
        if fullname.startswith(('pathsim', 'thermal_energy_storage_model',
                                'enersyslab.simulation')):
            raise AssertionError('Plot imported runtime: ' + fullname)
sys.meta_path.insert(0, NoRuntime())
from enersyslab.cli import main
args = ['plot', sys.argv[1], '--format', 'png',
        '--start-s', '12', '--end-s', '42']
raise SystemExit(main(args))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(copied)],
        env={**os.environ, "MPLBACKEND": "Agg", "DISPLAY": ""},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    pngs = sorted((copied / "plots").glob("*.png"))
    assert len(pngs) == 5
    before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in pngs]
    plot_run(copied, start_s=12, end_s=42, format="png")
    assert before == [hashlib.sha256(p.read_bytes()).hexdigest() for p in pngs]
    assert not plt.get_fignums()


def test_optional_channels_range_validation_and_show(tmp_path, monkeypatch):
    run = saved_run(tmp_path / "minimal", optional=False)
    assert len(plot_run(run, format="png")) == 2
    for start, end in [(40, 10), (-1, 40), (0, 46), (float("nan"), 40)]:
        with pytest.raises(ValueError, match="Time"):
            plot_run(run, start_s=start, end_s=end)
    shown = []
    monkeypatch.setattr(plt, "show", lambda: shown.append(True))
    assert main(["plot", str(run), "--show", "--format", "png"]) == 0
    assert shown == [True]
    assert not plt.get_fignums()
    manifest = json.loads((run / "manifest.json").read_text())
    manifest["result_version"] = "99.0"
    (run / "manifest.json").write_text(json.dumps(manifest))
    assert main(["plot", str(run)]) == 1


def test_all_thermal_loop_models_export_and_plot(tmp_path):
    path = (
        Path(__file__).parents[1]
        / "examples/thermal_loop/scenarios/synthetic.yaml"
    )
    plant, scenario = load_configuration(path)
    runtime = build_simulation(plant, scenario).run()
    run = tmp_path / "result"
    runtime.export(run)
    manifest, _, traces = load_run(run)
    assert manifest["result_version"] == "2.0"
    assert set(manifest["results"]) == set(plant.components)
    assert {t.name for t in traces} == set(plant.components)
    outputs = plot_run(run, format="png", raw_channels=True)
    for component in plant.components:
        assert any(p.name.startswith(component + "_") for p in outputs)


def test_weather_signals_exported_at_accepted_points(tmp_path):
    runtime = build_simulation(*load_configuration(synthetic_case(tmp_path)))
    runtime.run().export(tmp_path / "run")
    _, _, traces = load_run(tmp_path / "run")
    by_name = {trace.name: trace for trace in traces}
    demand = by_name["consumers"].data
    assert np.all(demand["supply_setpoint_temperature_k"] > 300)
    # The actual supply is the inlet after the upstream boiler, not the tank.
    np.testing.assert_array_equal(
        demand["supply_actual_temperature_k"],
        by_name["boiler"].data["outlet_temperature_k"],
    )
    assert "mass_flow_command" in by_name["solar_pump"].data
    for trace in traces:
        np.testing.assert_array_equal(trace.times, runtime.scope.read()[0])
    assert all(plot_run(tmp_path / "run"))


def test_layer_plot_preserves_height_order_and_native_times():
    trace = Trace(
        "stratified",
        {
            "time_s": np.array([0, 5, 20]),
            "dt_s": np.array([0, 5, 15]),
            "layer_0_temperature_k": np.array([350, 348, 345]),
            "layer_1_temperature_k": np.array([300, 305, 310]),
        },
        {
            "layers": {
                "channels": ["layer_0_temperature_k", "layer_1_temperature_k"],
                "heights_m": [1.5, 0.5],
            }
        },
    )
    figures = build_figures(trace)
    lines = figures["layers"].axes[0].lines
    assert [line.get_label() for line in lines] == ["1.5 m", "0.5 m"]
    np.testing.assert_array_equal(lines[0].get_xdata() * 3600, [0, 5, 20])
    plt.close("all")


def test_small_1d_run_exports_layers_and_held_signals(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    import yaml

    from enersyslab.config import Plant, read_yaml

    path = synthetic_case(tmp_path)
    scenario = load_configuration(path)[1].model_dump()
    project = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"
    plant = Plant.model_validate(
        read_yaml(project / "plant_stratified.yaml")
    ).model_dump(by_alias=True)
    plant["components"]["ptes"]["parameters"].update(
        layers=4, volume_m3=10.0, ua_w_per_k=200.0
    )
    (tmp_path / "plant.yaml").write_text(yaml.safe_dump(plant))
    scenario["duration_s"] = 60.0
    scenario["solver"]["max_dt_s"] = 15.0
    scenario["initial_state"]["ptes"] = {
        "temperatures_k": [343.15, 333.15, 323.15, 313.15]
    }
    path.write_text(yaml.safe_dump(scenario))
    runtime = build_simulation(*load_configuration(path)).run()
    runtime.export(tmp_path / "run")
    manifest, _, traces = load_run(tmp_path / "run")
    layers = manifest["results"]["ptes"]["layers"]
    height = plant["components"]["ptes"]["parameters"]["height_m"]
    np.testing.assert_allclose(
        layers["heights_m"], np.array([3.5, 2.5, 1.5, 0.5]) * height / 4
    )
    trace = next(t for t in traces if t.name == "ptes")
    np.testing.assert_array_equal(
        [trace.data[c][0] for c in layers["channels"]],
        [343.15, 333.15, 323.15, 313.15],
    )
    boiler = next(t for t in traces if t.name == "boiler")
    assert (
        boiler.metadata["channels"]["inlet_temperature_k"]["timing"]
        == "interval_end"
    )
    # The first completed interval used the initial upper withdrawal layer.
    assert boiler.data["inlet_temperature_k"][1] == pytest.approx(343.15)
    outputs = plot_run(tmp_path / "run", format="png", raw_channels=True)
    assert tmp_path / "run/plots/ptes_layers.png" in outputs


def test_corrupt_native_timing_is_rejected(tmp_path):
    run = saved_run(tmp_path / "run")
    path = run / "another_store.csv"
    path.write_text(path.read_text().replace("40,30,", "40,29,"))
    with pytest.raises(ValueError, match="accepted-step"):
        load_run(run)


def test_legacy_layers_without_heights_are_plotted_in_numeric_order(tmp_path):
    run = saved_run(tmp_path / "legacy", optional=False)
    path = run / "another_store.csv"
    with path.open(newline="") as stream:
        rows = list(csv.reader(stream))
    rows[0] += ["layer_10_temperature_k", "layer_2_temperature_k"]
    for row in rows[1:]:
        row += ["300", "350"]
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)
    _, _, traces = load_run(run)
    fig = build_figures(traces[0])["layers"]
    lines = fig.axes[0].lines
    assert [line.get_label() for line in lines] == ["Layer 2", "Layer 10"]
    np.testing.assert_allclose(lines[0].get_ydata(), 76.85)
    np.testing.assert_array_equal(lines[0].get_xdata() * 3600, [0, 10, 40, 45])
    plt.close("all")
    assert run / "plots/another_store_layers.png" in plot_run(
        run, format="png"
    )
