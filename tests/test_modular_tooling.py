"""Modular tooling preserves identities, timing and physical state."""

import csv
import json
import pickle
import runpy
from pathlib import Path

import numpy as np
import pytest
import yaml

pytest.importorskip("thermal_energy_storage_model")

from enersyslab.cli import main
from enersyslab.modular_config import (
    ModularConfiguration,
    load_modular,
)
from enersyslab.modular_runtime import build_modular
from enersyslab.plotting import load_run, plot_run, prepare_curves
from enersyslab.replay import build_replay, export_replay
from enersyslab.results import read_result_json

ROOT = Path(__file__).parents[1]
ENTRY = ROOT / "examples/modular_routing/scenario.yaml"


@pytest.fixture
def saved(tmp_path):
    runtime = build_modular(load_modular(ENTRY))
    result = runtime.export(tmp_path)
    return tmp_path, runtime, result["assemblies"]["thermal"]


def test_shared_results_profiles_exchanges_and_existing_reports(saved):
    directory, runtime, result = saved
    manifest, balances, traces = load_run(directory)
    native = {t.name: t for t in traces}
    rows = result["intervals"]
    expected_times = [0, *[r["time_s"] for r in rows]]
    assert all(t.times.tolist() == expected_times for t in traces)
    assert all(
        t.data["dt_s"].tolist() == [0, *[r["dt_s"] for r in rows]]
        for t in traces
    )
    assert all(b["within_tolerance"] for b in balances.values())
    assert "ptes.ground" in balances
    assert (
        manifest["results"]["ptes"]["channels"]["upper_port_power_w"]["kind"]
        == "interval_mean"
    )
    assert (
        manifest["results"]["ptes"]["channels"]["layer_0_temperature_k"][
            "kind"
        ]
        == "continuous"
    )
    for i, row in enumerate(rows, 1):
        obs = row["storages"]["ptes"]
        assert native["ptes"].data["upper_port_power_w"][i] == pytest.approx(
            obs["port_energy_j"][0] / row["dt_s"]
        )
        assert native["ptes"].data["upper_withdrawal_temperature_k"][
            i
        ] == pytest.approx(obs["withdrawal_means_k"][0])
        assert native["ptes"].data["layer_0_temperature_k"][
            i
        ] == pytest.approx(obs["temperatures_k"][0])
    soil = (
        runtime.assemblies["thermal"]
        .view.coordinator.external.members[0]
        .state.loss_state[1:, :-1]
    )
    np.testing.assert_allclose(
        native["ptes"].data["ground_layer_2_cell_3_temperature_k"][-1],
        soil[2, 3] + 273.15,
    )
    for key in ("demand", "delivered", "unmet", "pellet"):
        assert native["ptes"].data[f"routing_{key}_energy_j"][
            -1
        ] == pytest.approx(result["energies_j"][key])
    report = json.loads(
        (directory / "calendar_energy_report.json").read_text()
    )
    assert report["annual"]["demand_mwh"] == pytest.approx(
        result["energies_j"]["demand"] / 3.6e9
    )
    assert abs(report["annual"]["system_residual_mwh"]) < 1e-8
    # Existing reports consume the same report and balance files.
    reference_report = runpy.run_path(
        ROOT / "scripts/report_tempelhof_solar_70.py"
    )["report"]

    reference_report(directory)
    assert (directory / "reference_comparison.json").exists()
    snapshot = json.loads(
        (directory / "modular_configuration.json").read_text()
    )
    assert ModularConfiguration.model_validate(snapshot) == runtime.config


def test_shared_plot_preparation_and_offline_replay(saved):
    directory, _, result = saved
    _, _, traces = load_run(directory)
    for trace in traces:
        log = []
        prepare_curves(trace, max_points=5, reduction_log=log)
        assert all(
            r["displayed_points"] <= 5 or r["budget_exceeded"] for r in log
        )
    paths = plot_run(directory, max_points=5)
    assert paths and all(p.suffix == ".html" for p in paths)
    plot_manifest = json.loads(
        (directory / "plots/plot_manifest.json").read_text()
    )
    assert plot_manifest["max_points"] == 5
    replay = build_replay(directory, step_s=130)
    assert replay["roles"]["storage"] == "ptes"
    assert replay["roles"]["boilers"] == ["boiler", "boiler_2"]
    assert all(
        c is not None
        for row in replay["traces"]["ptes"]["ground"]["channels"]
        for c in row
    )
    grid = np.asarray(replay["time_s"])
    for metric, source in (
        ("delivered", "delivered"),
        ("boiler", "pellet"),
        ("solar", "solar"),
    ):
        values = replay["metrics"][f"{metric}_energy_j:mean"]["values"]
        assert np.dot(values[:-1], np.diff(grid)) == pytest.approx(
            result["energies_j"][source]
        )
    assert "react" in export_replay(directory).read_text().lower()


def test_physical_restart_restores_profiles_and_resets_books(saved):
    directory, runtime, _ = saved
    config = load_modular(ENTRY, initial_state_from=directory, duration_s=75)
    for name in ("ptes", "buffer"):
        original = next(t for t in load_run(directory)[2] if t.name == name)
        for i, temperature in enumerate(
            config.scenario.initial_state[name].temperatures_k
        ):
            assert temperature == pytest.approx(
                original.data[f"layer_{i}_temperature_k"][-1]
            )
    prior = runtime.assemblies["thermal"].view.coordinator.external.members[0]
    np.testing.assert_allclose(
        config.scenario.initial_state["ptes"].ground_temperatures_k,
        prior.state.loss_state[1:, :-1] + 273.15,
    )
    restarted = build_modular(config)
    block = restarted.assemblies["thermal"].view.coordinator
    assert block.time_s == 0
    assert block.energies == {}
    assert all(
        s.useful_energy_j == s.fuel_energy_j == s.starts == 0
        for s in block.states
    )
    assert all(m.energy_j == m.loss_j == 0 for m in block.external.members)
    assert restarted.run()["passed"]
    bad = directory / "bad-restart.yaml"
    bad.write_text(
        yaml.safe_dump(
            dict(
                schema_version="0.2",
                initial_state={"boiler": {"temperatures_deg_c": [20, 20]}},
            )
        )
    )
    with pytest.raises(ValueError, match="unknown storage"):
        load_modular(ENTRY, initial_state_from=bad)


@pytest.mark.parametrize("command", ["simulate", "simulate-modular"])
def test_cli_profile_and_overrides_are_numerically_identical(
    tmp_path, command, monkeypatch
):
    from enersyslab.experiments.native_pathsim import AuditSimulation

    # Ordinary CLI runs must not create full rollback snapshots per attempt.
    original = AuditSimulation._timestep

    def attempt(self, *args, **kwargs):
        assert not self.capture_audits
        return original(self, *args, **kwargs)

    monkeypatch.setattr(AuditSimulation, "_timestep", attempt)
    plain, measured = tmp_path / "plain", tmp_path / "measured"
    args = [command, str(ENTRY), "--duration", "150s"]
    assert main([*args, "--output", str(plain)]) == 0
    assert main([*args, "--profile", "--output", str(measured)]) == 0
    assert json.loads(
        (plain / "modular_result.json").read_text()
    ) == json.loads((measured / "modular_result.json").read_text())
    manifest = read_result_json(measured / "manifest.json")
    assert manifest["run_overrides"]["configured_target_duration_s"] == 1800
    assert manifest["scenario"]["duration_s"] == 150
    assert manifest["performance_run"]["source_sha256"]
    assert manifest["performance_run"]["git_revision"]
    stats = json.loads(
        (measured / "diagnostics/solver_statistics.json").read_text()
    )
    assert stats["accepted_steps"] == 2
    with (measured / "diagnostics/component_timings.csv").open() as stream:
        operations = {r["operation"] for r in csv.DictReader(stream)}
    assert {
        "tes.copy_trial_model",
        "tes.advance_trial_model",
        "group.routing",
        "group.prepare_sample",
        "group.install_sample",
    } <= operations
    assert (
        main(["validate", str(ENTRY), "--initial-state-from", str(measured)])
        == 0
    )


@pytest.mark.parametrize(
    "extra",
    [
        ["--duration", "1d"],
        ["--duration-s", "nan"],
        ["--profiler", "pyinstrument"],
    ],
)
def test_cli_reports_invalid_overrides(tmp_path, extra, capsys):
    output = tmp_path / "absent"
    assert main(["simulate", str(ENTRY), "--output", str(output), *extra]) == 1
    assert "invalid:" in capsys.readouterr().err
    assert not output.exists()


def test_replay_explicit_roles_and_source_calendar(saved):
    directory, _, _ = saved
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    # Rename every component without changing the saved physical channels.
    roles = manifest["modular_roles"]["thermal"]
    renamed = {
        n: f"unit_{i}" for i, n in enumerate(manifest["plant"]["components"])
    }
    manifest["plant"]["components"] = {
        renamed[n]: spec for n, spec in manifest["plant"]["components"].items()
    }
    for edge in manifest["plant"]["connections"]:
        for side in ("from", "to"):
            identity, port = edge[side].split(".")
            edge[side] = f"{renamed[identity]}.{port}"
    manifest["results"] = {
        renamed.get(n, n): spec for n, spec in manifest["results"].items()
    }
    for key, value in roles.items():
        roles[key] = (
            [renamed[n] for n in value]
            if isinstance(value, list)
            else renamed[value]
        )
    offset = 181 * 86400
    manifest["time_reference"]["source_time_offset_s"] = offset
    manifest_path.write_text(json.dumps(manifest))
    replay = build_replay(directory, step_s=150)
    assert replay["roles"] == roles
    assert replay["time_s"][0] == offset
    assert replay["time_s"][-1] == offset + 1800
    from enersyslab.solar import sun_vector

    assert replay["sun"]["up"][0] == pytest.approx(
        sun_vector(offset, 49.12812418, 10.20565679)[2]
    )


def test_audit_fingerprint_does_not_copy_historical_rows(saved):
    _, runtime, _ = saved
    b = runtime.assemblies["thermal"].view.coordinator
    size = len(pickle.dumps(runtime.simulation.audit()))
    b.rows *= 10000
    assert len(pickle.dumps(runtime.simulation.audit())) < size + 10


@pytest.mark.parametrize(
    "entry",
    [
        "modular_plant/scenario.yaml",
        "modular_thermal/charging.yaml",
        "modular_heat_supply/scenario.yaml",
    ],
)
def test_short_reference_entries_use_common_saved_run_tools(tmp_path, entry):
    scenario = ROOT / "examples" / entry
    assert main(["validate", str(scenario)]) == 0
    assert (
        main(
            [
                "simulate",
                str(scenario),
                "--duration-s",
                "10",
                "--profile",
                "--output",
                str(tmp_path),
            ]
        )
        == 0
    )
    _, balances, traces = load_run(tmp_path)
    assert traces
    assert all(b["within_tolerance"] for b in balances.values())
    assert all(t.times[0] == 0 and t.times[-1] == 10 for t in traces)


def test_weather_replay_uses_verified_source_hour_and_offset(tmp_path):
    from enersyslab.solar import Geometry, prepare_solar
    from enersyslab.weather import import_try

    inputs, output = tmp_path / "inputs", tmp_path / "run"
    import_try(
        ROOT / "tests/fixtures/weather/synthetic_try.dat",
        inputs,
        expected_hours=3,
    )
    weather = inputs / "weather.csv"
    solar = inputs / "solar.csv"
    prepare_solar(
        weather,
        solar,
        Geometry(
            latitude_deg=49,
            longitude_deg=10,
            tilt_deg=30,
            azimuth_deg=180,
            albedo=0.2,
        ),
    )
    demand = inputs / "demand.csv"
    demand.write_text(
        "interval_start_s,demand_power_w,supply_temperature_k,"
        "return_temperature_k\n"
        + "".join(f"{i * 3600},0,333.15,318.15\n" for i in range(3))
    )
    data = load_modular(ENTRY, duration_s=150).model_dump()
    data["scenario"]["sources"] = dict(
        thermal=dict(
            weather_csv=str(weather),
            solar_csv=str(solar),
            demand_csv=str(demand),
            time_offset_s=3550,
        )
    )
    data["scenario"]["storage_inputs"]["ptes"] = dict(
        ambient_temperature_source="weather", far_ground_temperature_k=283.15
    )
    build_modular(ModularConfiguration.model_validate(data)).export(output)
    replay = build_replay(output, step_s=130)
    assert replay["time_s"] == [3550, 3600, 3680, 3700]
    assert (
        replay["weather"]["ghi_w_per_m2"][0]
        != replay["weather"]["ghi_w_per_m2"][1]
    )
    assert not replay["warnings"]
    weather.write_text(weather.read_text() + "\n")
    assert build_replay(output)["weather"] is None


def test_calendar_offset_counters_and_partial_months():
    from enersyslab.annual_report import calendar_report

    times = np.asarray([0, 40, 100])
    data = {
        f"{name}_energy_j": np.asarray([0, 0, 0])
        for name in ("solar", "boiler", "demand", "delivered", "unmet", "loss")
    }
    data.update(
        layer_0_temperature_k=np.asarray([300, 300, 300]),
        stored_energy_j=np.asarray([1000, 1000, 1000]),
        boiler_fuel_energy_j=np.asarray([0, 400, 1000]),
        boiler_starts=np.asarray([0, 1, 2]),
    )
    report = calendar_report(
        times,
        list(data),
        list(data.values()),
        0,
        time_offset_s=31 * 86400 - 50,
        extra_energy_channels=("boiler_fuel_energy_j",),
        counter_channels=("boiler_starts",),
    )
    assert [m["month"] for m in report["months"]] == [1, 2]
    assert [m["boiler_starts"] for m in report["months"]] == [1, 1]
    assert [m["boiler_fuel_mwh"] for m in report["months"]] == pytest.approx(
        [500 / 3.6e9] * 2
    )


def test_thermal_diagnostics_without_csv_and_shared_replay(saved):
    from enersyslab.units import convert_document

    directory, runtime, result = saved
    native = runtime.thermal_diagnostic_report
    assert native["calendar"]["annual"]["components"]["ptes"][
        "storage_efficiency_status"
    ]
    exported = convert_document(
        json.loads((directory / "thermal_metrics.json").read_text()),
        to_si=True,
    )
    assert exported["calendar"]["annual"]["components"]["ptes"][
        "inventory_change_energy_j"
    ] == pytest.approx(
        native["calendar"]["annual"]["components"]["ptes"][
            "inventory_change_energy_j"
        ]
    )
    calendar = json.loads(
        (directory / "calendar_energy_report.json").read_text()
    )
    assert calendar["thermal_diagnostics"]["months"]
    # These summaries exist in run() before any export writer is invoked.
    assert runtime.thermal_diagnostic_report is native
    replay = build_replay(directory, step_s=600)
    component = replay["roles"]["solar"]
    channels = replay["traces"][component]["channels"]
    energy = np.asarray(channels["collector_energy_j"]["values"])
    incident = np.asarray(channels["irradiation_energy_j"]["values"])
    actual = np.asarray(
        channels["collector_efficiency_fraction"]["values"][:-1], dtype=float
    )
    valid = np.diff(incident) > 0
    np.testing.assert_allclose(
        actual[valid], np.diff(energy)[valid] / np.diff(incident)[valid]
    )
    assert channels["solar_operating_state"]["kind"] == "discrete"
    assert (
        replay["thermal_metric_references"]["ptes"]["reference_temperature_k"]
        == 273.15
    )


def test_thermal_diagnostics_integrated_in_shared_profiles(saved):
    directory, _, _ = saved
    manifests = []
    for renderer in ("plotly", "matplotlib"):
        output = directory / renderer
        paths = plot_run(
            directory,
            output=output,
            renderer=renderer,
            profile="detailed",
            max_points=30,
        )
        assert paths
        report = json.loads((output / "plot_manifest.json").read_text())
        manifests.append(report)
        names = {d["name"] for d in report["diagrams"]}
        assert {
            "solar",
            "storage_energy",
            "storage_exergy",
            "storage_thresholds",
            "storage_stratification",
            "storage_exchanges",
            "solar_operation",
        } <= names
        assert not any(p.name.startswith("diagnostics_") for p in paths)
    assert manifests[0]["diagrams"] == manifests[1]["diagrams"]
    assert manifests[0]["curves"] == manifests[1]["curves"]


def test_thermal_calendar_available_without_any_file_export(monkeypatch):
    import enersyslab.results as writers

    def no_export(*args, **kwargs):
        pytest.fail("run() must not write detailed result files")

    monkeypatch.setattr(writers, "write_trace", no_export)
    runtime = build_modular(load_modular(ENTRY))
    result = runtime.run()
    calendar = result["thermal_metrics"]["calendar"]
    assert (
        calendar["annual"]["components"]["ptes"]["inventory_change_energy_j"]
        is not None
    )
    assert calendar["months"]
