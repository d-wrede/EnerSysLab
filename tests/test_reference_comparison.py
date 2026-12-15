"""Independent saved-result reference balances without a simulation."""

import csv
import json
from pathlib import Path

import pytest
import yaml

from enersyslab.cli import main
from enersyslab.reference_comparison import (
    EDGES,
    YEAR_S,
    comparison_row,
    load_comparison,
)
from enersyslab.results import iter_trace, write_result_json

ROOT = Path(__file__).parents[1]


def write_yaml(path, content):
    path.write_text(yaml.safe_dump(content), encoding="utf-8")


def fixture(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    monthly = dict(
        demand_mwh=100,
        delivered_mwh=90,
        unmet_mwh=10,
        collector_mwh=80,
        losses_mwh=10,
        stored_energy_change_mwh=10,
        solar_network_mwh=60,
        pellet_network_mwh=30,
        solar_after_mwh=78,
        pipe_losses_mwh=2,
    )
    report = dict(
        source_time_offset_s=0,
        annual=dict(
            start_s=0, end_s=YEAR_S, **{k: 12 * v for k, v in monthly.items()}
        ),
        months=[
            dict(month=m, start_s=EDGES[m - 1], end_s=EDGES[m], **monthly)
            for m in range(1, 13)
        ],
    )
    (run / "calendar_energy_report.json").write_text(json.dumps(report))
    reference = dict(
        schema_version=1,
        annual=dict(
            network_demand_mwh=1200,
            delivered_heat_mwh=1080,
            unmet_heat_mwh=120,
            collector_field_yield_mwh=960,
            storage_and_connection_losses_mwh=120,
            storage_inventory_change_mwh=120,
            solar_heat_to_network_mwh=720,
            pellet_heat_mwh=360,
            solar_demand_coverage_percent=60,
        ),
        monthly=dict(
            months=list(range(1, 13)),
            network_demand_mwh=[100] * 12,
            collector_field_yield_mwh=[80] * 12,
            storage_inventory_change_mwh=[10] * 12,
            heat_losses_mwh=[10] * 12,
            estimated_reading_uncertainty_mwh_per_segment=2,
        ),
    )
    ref = tmp_path / "reference.yaml"
    write_yaml(ref, reference)
    mapping = dict(
        schema_version=1,
        gross_collector_area_m2=1000,
        metrics={
            "collector_field_yield_mwh": dict(report_key="collector_mwh"),
            "storage_and_connection_losses_mwh": dict(report_key="losses_mwh"),
            "solar_heat_after_pipes_mwh": dict(report_key="solar_after_mwh"),
            "solar_pipe_losses_mwh": dict(report_key="pipe_losses_mwh"),
            "solar_heat_to_network_mwh": dict(
                report_key="solar_network_mwh",
                source_attribution="Explicit solar-origin network ledger",
            ),
            "pellet_heat_mwh": dict(
                report_key="pellet_network_mwh",
                source_attribution="Explicit pellet-origin network ledger",
            ),
            "solar_net_yield_mwh": dict(
                sum={
                    "collector_field_yield_mwh": 1,
                    "storage_and_connection_losses_mwh": -1,
                },
                source_attribution="All mapped losses belong to solar stores",
            ),
        },
    )
    mp = tmp_path / "mapping.yaml"
    write_yaml(mp, mapping)
    return run, ref, mp


def rows_for(run, ref, mapping):
    return {
        (r["period"], r["metric"]): r
        for r in load_comparison(run, ref, mapping)[0]
    }


def test_exact_balance_annual_monthly_and_units(tmp_path):
    run, ref, mp = fixture(tmp_path)
    rows = rows_for(run, ref, mp)
    for key in (
        "network_demand_mwh",
        "collector_field_yield_mwh",
        "solar_heat_to_network_mwh",
        "pellet_heat_mwh",
        "storage_inventory_change_mwh",
        "solar_demand_coverage_percent",
    ):
        assert rows["annual", key]["absolute_deviation"] == 0
    assert (
        rows["01", "storage_and_connection_losses_mwh"]["absolute_deviation"]
        == 0
    )
    assert rows["annual", "solar_delivered_share_percent"][
        "simulation"
    ] == pytest.approx(100 * 720 / 1080)
    assert rows["annual", "solar_net_yield_mwh"]["simulation"] == 840
    assert (
        rows["annual", "specific_gross_collector_yield_kwh_per_m2"][
            "simulation"
        ]
        == 960
    )
    assert (
        rows["annual", "solar_demand_coverage_percent"]["percentage_points"]
        == 0
    )
    assert rows["12", "collector_field_yield_mwh"]["simulation"] == 80


def test_percentage_points_zero_and_missing_values():
    row = comparison_row("share", "Share", "%", 70, 72, "annual")
    assert row["percentage_points"] == 2
    assert row["relative_deviation_percent"] == pytest.approx(100 * 2 / 70)
    row = comparison_row("zero", "Zero", "MWh", 0, 5, "annual")
    assert row["absolute_deviation"] == 5
    assert row["relative_deviation_percent"] is None
    assert (
        comparison_row("x", "X", "MWh", 1, None, "annual")[
            "absolute_deviation"
        ]
        is None
    )


def test_boundary_difference_retains_both_values(tmp_path):
    run, ref, mp = fixture(tmp_path)
    mapping = yaml.safe_load(mp.read_text())
    mapping["metrics"]["collector_field_yield_mwh"].update(
        reference_boundary_compatible=False,
        boundary="Only net field heat available",
    )
    write_yaml(mp, mapping)
    row = rows_for(run, ref, mp)["annual", "collector_field_yield_mwh"]
    assert row["reference"] == row["simulation"] == 960
    assert row["absolute_deviation"] is None
    assert "boundary differs" in row["note"]


def test_missing_optional_signals_and_untraced_initial_inventory(tmp_path):
    run, ref, _ = fixture(tmp_path)
    rows = rows_for(run, ref, None)
    assert rows["annual", "network_demand_mwh"]["simulation"] == 1200
    for key in (
        "solar_heat_to_network_mwh",
        "pellet_heat_mwh",
        "solar_demand_coverage_percent",
        "ptes_losses_mwh",
    ):
        assert rows["annual", key]["simulation"] is None
    # Merely naming an untraced delivery counter does not establish provenance.
    mp = tmp_path / "untraced.yaml"
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "solar_heat_to_network_mwh": dict(
                    report_key="solar_network_mwh"
                )
            },
        ),
    )
    assert (
        rows_for(run, ref, mp)["annual", "solar_heat_to_network_mwh"][
            "simulation"
        ]
        is None
    )


@pytest.mark.parametrize(
    "layout,available", [("combined", False), ("separate", True)]
)
def test_collector_fields_never_split_by_area(tmp_path, layout, available):
    run, ref, mp = fixture(tmp_path)
    mapping = yaml.safe_load(mp.read_text())
    mapping["collector_layout"] = layout
    mapping["metrics"]["collector_existing_mwh"] = dict(
        report_key="collector_mwh"
    )
    mapping["metrics"]["collector_new_mwh"] = dict(report_key="missing")
    write_yaml(mp, mapping)
    rows = rows_for(run, ref, mp)
    assert (
        rows["01", "collector_existing_mwh"]["simulation"] is not None
    ) == available
    assert rows["01", "collector_new_mwh"]["simulation"] is None
    assert rows["01", "collector_field_yield_mwh"]["simulation"] == 80


def trace(run, name, headers, rows):
    with (run / name).open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["time_s", "dt_s", *headers])
        writer.writerows(rows)


def test_streamed_inventory_signed_and_irregular_month_boundary(tmp_path):
    run, ref, mp = fixture(tmp_path)
    # No calendar report: monthly exchanges come from accepted cumulative data.
    (run / "calendar_energy_report.json").unlink()
    jan = EDGES[1]
    trace(
        run,
        "storage.csv",
        ["stored_energy_kwh"],
        [
            [0, 0, 100000],
            [jan - 100, jan - 100, 110000],
            [jan + 100, 200, 114000],
            [EDGES[2], EDGES[2] - jan - 100, 90000],
            [YEAR_S, YEAR_S - EDGES[2], 95000],
        ],
    )
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "storage_inventory_change_mwh": dict(
                    traces=[
                        dict(
                            file="storage.csv",
                            channel="stored_energy_j",
                            kind="inventory",
                        )
                    ]
                )
            },
        ),
    )
    rows = rows_for(run, ref, mp)
    assert rows["01", "storage_inventory_change_mwh"][
        "simulation"
    ] == pytest.approx(12)
    assert rows["02", "storage_inventory_change_mwh"][
        "simulation"
    ] == pytest.approx(-22)
    assert rows["annual", "storage_inventory_change_mwh"]["simulation"] == -5
    assert (
        rows["annual", "storage_inventory_change_mwh"]["absolute_deviation"]
        == -125
    )
    assert (
        list(iter_trace(run / "storage.csv"))[0]["stored_energy_j"]
        == 100000 * 3.6e6
    )


def test_pellet_buffer_delayed_discharge_uses_origin_not_generation(tmp_path):
    run, ref, mp = fixture(tmp_path)
    trace(
        run,
        "buffer.csv",
        [
            "solar_network_energy_j",
            "pellet_network_energy_j",
            "useful_energy_j",
        ],
        [
            [0, 0, 0, 0, 0],
            [EDGES[1], EDGES[1], 0, 0, 10 * 3.6e9],
            [EDGES[2], EDGES[2] - EDGES[1], 0, 10 * 3.6e9, 10 * 3.6e9],
            [YEAR_S, YEAR_S - EDGES[2], 0, 10 * 3.6e9, 10 * 3.6e9],
        ],
    )
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "solar_heat_to_network_mwh": dict(
                    source_attribution="Solar origin ledger",
                    traces=[
                        dict(
                            file="buffer.csv", channel="solar_network_energy_j"
                        )
                    ],
                ),
                "pellet_heat_mwh": dict(
                    source_attribution="Pellet origin ledger through buffer",
                    traces=[
                        dict(
                            file="buffer.csv",
                            channel="pellet_network_energy_j",
                        )
                    ],
                ),
                "pellet_generation_mwh": dict(
                    traces=[dict(file="buffer.csv", channel="useful_energy_j")]
                ),
            },
        ),
    )
    rows = rows_for(run, ref, mp)
    assert rows["01", "pellet_generation_mwh"]["simulation"] == 10
    assert rows["01", "pellet_heat_mwh"]["simulation"] == 0
    assert rows["02", "pellet_generation_mwh"]["simulation"] == 0
    assert rows["02", "pellet_heat_mwh"]["simulation"] == 10
    assert rows["annual", "solar_heat_to_network_mwh"]["simulation"] == 0


def test_temperature_landmarks_and_interval_duration(tmp_path):
    run, ref, mp = fixture(tmp_path)
    trace(
        run,
        "ptes.csv",
        ["top_temperature_deg_c", "deficit_temperature_k"],
        [
            [0, 0, 54, float("nan")],
            [100, 100, 70, 1],
            [YEAR_S, YEAR_S - 100, 60, 0],
        ],
    )
    reference = yaml.safe_load(ref.read_text())
    reference["temperatures"] = dict(ptes=dict(top_start_deg_c=54))
    write_yaml(ref, reference)
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "top_start": dict(
                    unit="°C",
                    reference_path="temperatures.ptes.top_start_deg_c",
                    traces=[
                        dict(
                            file="ptes.csv",
                            channel="top_temperature_k",
                            kind="observation",
                            stat="start",
                        )
                    ],
                ),
                "top_peak": dict(
                    unit="°C",
                    traces=[
                        dict(
                            file="ptes.csv",
                            channel="top_temperature_k",
                            kind="observation",
                            stat="max",
                        )
                    ],
                ),
                "deficit_hours": dict(
                    unit="h",
                    traces=[
                        dict(
                            file="ptes.csv",
                            channel="deficit_temperature_k",
                            kind="observation",
                            stat="hours_above",
                            threshold=0,
                        )
                    ],
                ),
            },
        ),
    )
    rows = rows_for(run, ref, mp)
    assert rows["annual", "top_start"]["absolute_deviation"] == 0
    assert rows["annual", "top_peak"]["simulation"] == 70
    assert rows["annual", "deficit_hours"]["simulation"] == pytest.approx(
        100 / 3600
    )
    assert rows["01", "top_start"]["reference"] is None
    assert rows["01", "top_start"]["simulation"] is None


def test_partial_year_keeps_reference_without_false_annual_deviation(tmp_path):
    run, ref, mp = fixture(tmp_path)
    path = run / "calendar_energy_report.json"
    report = json.loads(path.read_text())
    report["annual"]["end_s"] = EDGES[1]
    report["months"] = report["months"][:1]
    path.write_text(json.dumps(report))
    rows = rows_for(run, ref, mp)
    assert rows["annual", "network_demand_mwh"]["reference"] == 1200
    assert rows["annual", "network_demand_mwh"]["absolute_deviation"] is None
    assert rows["01", "network_demand_mwh"]["absolute_deviation"] == 0
    assert rows["02", "network_demand_mwh"]["simulation"] is None


def test_cli_artifacts_provenance_and_independent_reference_rounding(
    tmp_path, capsys
):
    run, ref, mp = fixture(tmp_path)
    reference = yaml.safe_load(ref.read_text())
    reference["annual"]["network_demand_mwh"] = 1201
    write_yaml(ref, reference)
    before = {p.name: p.read_bytes() for p in run.iterdir()}
    assert (
        main(
            [
                "compare-reference",
                str(run),
                "--reference",
                str(ref),
                "--mapping",
                str(mp),
            ]
        )
        == 0
    )
    terminal = capsys.readouterr().out
    assert "Heat demand" in terminal and '"annual"' not in terminal
    out = run / "reference_comparison"
    markdown = (out / "comparison.md").read_text()
    assert "SHA-256" in markdown and "no rescaling" in markdown
    assert "Plotly.newPlot" in (out / "monthly.html").read_text()
    with (out / "comparison.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    demand = next(
        r
        for r in rows
        if r["period"] == "annual" and r["metric"] == "network_demand_mwh"
    )
    assert float(demand["absolute_deviation"]) == -1
    assert all(
        (run / name).read_bytes() == data for name, data in before.items()
    )


def test_display_unit_calendar_json_and_missing_trace(tmp_path):
    run, ref, mp = fixture(tmp_path)
    (run / "manifest.json").write_text(json.dumps(dict(result_version="2.0")))
    report = json.loads((run / "calendar_energy_report.json").read_text())
    write_result_json(run / "calendar_energy_report.json", report)
    mapping = yaml.safe_load(mp.read_text())
    mapping["metrics"]["buffer_losses_mwh"] = dict(
        traces=[dict(file="absent.csv", channel="loss_energy_j")]
    )
    write_yaml(mp, mapping)
    assert (
        rows_for(run, ref, mp)["annual", "buffer_losses_mwh"]["simulation"]
        is None
    )


def test_project_reference_and_mapping_are_loadable(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    ref = (
        ROOT
        / "projects/schloss_tempelhof/reference_data/solites_solar_70.yaml"
    )
    rows, warnings, _, _, mapping = load_comparison(run, ref)
    assert mapping.name == "solites_solar_70_mapping.yaml"
    assert any("year: 5" in w for w in warnings)
    row = next(
        r
        for r in rows
        if r["period"] == "annual"
        and r["metric"] == "solar_heat_to_network_mwh"
    )
    assert row["reference"] == 911 and row["simulation"] is None
    assert next(
        r
        for r in rows
        if r["period"] == "annual"
        and r["metric"] == "specific_gross_collector_yield_kwh_per_m2"
    )["reference"] == pytest.approx(1367 * 1000 / 3020)


def test_invalid_units_cycles_paths_and_trace_grid(tmp_path):
    run, ref, mp = fixture(tmp_path)
    for metrics in (
        {"x": dict(traces=[dict(file="../escape.csv", channel="x_energy_j")])},
        {"x": dict(traces=[dict(file="x.csv", channel="heat_power_w")])},
        {"x": dict(sum={"y": 1}), "y": dict(sum={"x": 1})},
        {"network_demand_mwh": dict(unit="kWh")},
        {"mixed": dict(sum={"solar_demand_coverage_percent": 1})},
    ):
        write_yaml(mp, dict(schema_version=1, metrics=metrics))
        with pytest.raises(ValueError):
            load_comparison(run, ref, mp)
    trace(run, "x.csv", ["x_energy_j"], [[0, 0, 0], [1, 2, 10]])
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "x": dict(traces=[dict(file="x.csv", channel="x_energy_j")])
            },
        ),
    )
    with pytest.raises(ValueError, match="accepted interval"):
        load_comparison(run, ref, mp)


def test_separate_fields_sum_actual_signals(tmp_path):
    run, ref, mp = fixture(tmp_path)
    path = run / "calendar_energy_report.json"
    report = json.loads(path.read_text())
    for period in [report["annual"], *report["months"]]:
        period["existing_mwh"] = period["collector_mwh"] * 0.1
        period["new_mwh"] = period["collector_mwh"] * 0.9
    path.write_text(json.dumps(report))
    mapping = yaml.safe_load(mp.read_text())
    mapping["collector_layout"] = "separate"
    mapping["metrics"].update(
        {
            "collector_existing_mwh": dict(report_key="existing_mwh"),
            "collector_new_mwh": dict(report_key="new_mwh"),
            "collector_field_yield_mwh": dict(
                sum={"collector_existing_mwh": 1, "collector_new_mwh": 1}
            ),
        }
    )
    write_yaml(mp, mapping)
    rows = rows_for(run, ref, mp)
    assert rows["01", "collector_existing_mwh"]["simulation"] == 8
    assert rows["01", "collector_new_mwh"]["simulation"] == 72
    assert rows["annual", "collector_field_yield_mwh"]["simulation"] == 960


def test_calendar_preferred_and_trace_file_streamed_once(
    tmp_path, monkeypatch
):
    from enersyslab import reference_comparison as module

    run, ref, mp = fixture(tmp_path)
    trace(
        run,
        "storage.csv",
        ["loss_energy_j", "stored_energy_j"],
        [
            [0, 0, 0, 3.6e9],
            [YEAR_S, YEAR_S, 7.2e9, 0],
        ],
    )
    mapping = yaml.safe_load(mp.read_text())
    mapping["metrics"].update(
        {
            "ptes_losses_mwh": dict(
                traces=[dict(file="storage.csv", channel="loss_energy_j")]
            ),
            "buffer_inventory_change_mwh": dict(
                traces=[
                    dict(
                        file="storage.csv",
                        channel="stored_energy_j",
                        kind="inventory",
                    )
                ]
            ),
            "network_demand_mwh": dict(
                report_key="demand_mwh",
                traces=[dict(file="unused.csv", channel="demand_energy_j")],
            ),
        }
    )
    write_yaml(mp, mapping)
    calls = []
    reader = module.iter_trace

    def counted(path, **kwargs):
        calls.append(path.name)
        yield from reader(path, **kwargs)

    monkeypatch.setattr(module, "iter_trace", counted)
    rows = rows_for(run, ref, mp)
    assert calls == ["storage.csv"]
    assert rows["annual", "network_demand_mwh"]["simulation"] == 1200
    assert rows["annual", "ptes_losses_mwh"]["simulation"] == 2
    assert rows["annual", "buffer_inventory_change_mwh"]["simulation"] == -1


def test_trace_interval_means_conserve_monthly_energy(tmp_path):
    run, ref, mp = fixture(tmp_path)
    (run / "calendar_energy_report.json").unlink()
    trace(
        run,
        "collector.csv",
        ["heat_power_kw"],
        [
            [0, 0, float("nan")],
            [EDGES[1] + 100, EDGES[1] + 100, 1],
            [YEAR_S, YEAR_S - EDGES[1] - 100, 2],
        ],
    )
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "collector_field_yield_mwh": dict(
                    traces=[
                        dict(
                            file="collector.csv",
                            channel="heat_power_w",
                            kind="interval_mean",
                        )
                    ]
                )
            },
        ),
    )
    rows = rows_for(run, ref, mp)
    assert rows["01", "collector_field_yield_mwh"][
        "simulation"
    ] == pytest.approx(EDGES[1] / 3.6e6)
    total = sum(
        rows[f"{m:02d}", "collector_field_yield_mwh"]["simulation"]
        for m in range(1, 13)
    )
    assert total == pytest.approx(
        rows["annual", "collector_field_yield_mwh"]["simulation"]
    )


def test_stream_reader_is_lazy_and_selects_si_columns(tmp_path):
    path = tmp_path / "trace.csv"
    path.write_text(
        "time_s,dt_s,stored_energy_kwh,unused\n0,0,1,not_numeric\ninvalid\n"
    )
    reader = iter_trace(path, channels={"time_s", "dt_s", "stored_energy_j"})
    assert next(reader) == dict(time_s=0, dt_s=0, stored_energy_j=3.6e6)
    with pytest.raises(ValueError, match="Invalid columns"):
        next(reader)


def test_manifest_calendar_offset_without_report(tmp_path):
    run, ref, mp = fixture(tmp_path)
    (run / "calendar_energy_report.json").unlink()
    (run / "manifest.json").write_text(
        json.dumps(dict(time_reference=dict(source_time_offset_s=EDGES[1])))
    )
    duration = EDGES[2] - EDGES[1]
    trace(
        run,
        "store.csv",
        ["stored_energy_j"],
        [
            [0, 0, 0],
            [duration, duration, 3.6e9],
        ],
    )
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "storage_inventory_change_mwh": dict(
                    traces=[
                        dict(
                            file="store.csv",
                            channel="stored_energy_j",
                            kind="inventory",
                        )
                    ]
                )
            },
        ),
    )
    rows = rows_for(run, ref, mp)
    assert rows["01", "storage_inventory_change_mwh"]["simulation"] is None
    assert rows["02", "storage_inventory_change_mwh"]["simulation"] == 1
    assert (
        rows["02", "storage_inventory_change_mwh"]["absolute_deviation"] == -9
    )
    assert (
        rows["annual", "storage_inventory_change_mwh"]["absolute_deviation"]
        is None
    )


def test_interval_temperature_mean_does_not_interpolate_start_nan(tmp_path):
    run, ref, mp = fixture(tmp_path)
    trace(
        run,
        "network.csv",
        ["supply_temperature_deg_c"],
        [
            [0, 0, float("nan")],
            [100, 100, 50],
            [YEAR_S, YEAR_S - 100, 60],
        ],
    )
    write_yaml(
        mp,
        dict(
            schema_version=1,
            metrics={
                "network_supply": dict(
                    unit="°C",
                    traces=[
                        dict(
                            file="network.csv",
                            channel="supply_temperature_k",
                            kind="observation",
                            stat="interval_time_mean",
                        )
                    ],
                )
            },
        ),
    )
    row = rows_for(run, ref, mp)["annual", "network_supply"]
    assert row["simulation"] == pytest.approx(
        (100 * 50 + (YEAR_S - 100) * 60) / YEAR_S
    )
