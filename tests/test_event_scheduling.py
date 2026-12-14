"""Native schedules preserve physics with bounded event objects."""

import csv
from dataclasses import asdict

import pytest
from pathsim.blocks import ODE
from pathsim.events import Schedule, ScheduleList

from enersyslab.modular_config import ModularConfiguration
from enersyslab.modular_runtime import build_modular
from enersyslab.numerical_comparison import event_inventory, work_counters
from enersyslab.solar import Geometry, prepare_solar
from enersyslab.weather import WeatherHour
from tests.test_modular_performance import configuration


def weather_configuration(tmp_path):
    """Public synthetic year with hourly temperature, solar and demand."""
    weather = tmp_path / "weather.csv"
    hours = [
        WeatherHour(
            i * 3600,
            (i + 1) * 3600,
            i * 3600 + 1800,
            280 + i % 12,
            0,
            100 * (i % 3),
        )
        for i in range(8760)
    ]
    with weather.open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=asdict(hours[0]))
        writer.writeheader()
        writer.writerows(asdict(h) for h in hours)
    solar = tmp_path / "solar.csv"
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
    demand = tmp_path / "demand.csv"
    demand.write_text(
        "interval_start_s,demand_power_w,supply_temperature_k,return_temperature_k\n"
        + "".join(
            f"{i * 3600},{1000 * (i % 3)},333.15,318.15\n" for i in range(8760)
        )
    )
    data = configuration("explicit").model_dump()
    data["scenario"].update(duration_s=86400, max_dt_s=700)
    data["scenario"]["sources"] = dict(
        thermal=dict(
            weather_csv=str(weather),
            solar_csv=str(solar),
            demand_csv=str(demand),
            time_offset_s=3550,
        )
    )
    initial = data["scenario"]["inputs"]["thermal"][0]
    data["scenario"]["inputs"]["thermal"] += [
        dict(initial, time_s=123, charge_enabled=False),
        dict(initial, time_s=3650),  # simultaneous input and weather event
    ]
    return data


def test_year_graph_has_one_weather_event_and_identical_prefix(tmp_path):
    data = weather_configuration(tmp_path)
    reference = None
    for days in (1, 7, 30, 365):
        # Offset must fit within the same year; the daily prefix is unchanged.
        data["scenario"]["duration_s"] = days * 86400 - 3550
        runtime = build_modular(ModularConfiguration.model_validate(data))
        inventory = event_inventory(runtime.simulation)
        assert inventory["registered_objects"] == 1
        assert inventory["explicit_timestamps"] == days * 24
        runtime.config.scenario.duration_s = 4050
        result = runtime.run()
        assert result["passed"]
        measured = (result, work_counters(runtime))
        if reference is None:
            reference = measured
        assert measured == reference
    # The provider rejects missing coverage, without repeating years.
    data["scenario"]["duration_s"] = 2 * 365 * 86400
    with pytest.raises(ValueError, match="coverage"):
        ModularConfiguration.model_validate(data)


@pytest.mark.parametrize("localize", [False, True])
def test_native_list_matches_individual_events_with_rejection_and_reset(
    tmp_path, localize
):
    data = weather_configuration(tmp_path)
    data["scenario"]["duration_s"] = 4050
    results = []
    for individual in (True, False):
        runtime = build_modular(ModularConfiguration.model_validate(data))
        block = runtime.assemblies["thermal"].view.coordinator
        assert isinstance(block.events[0], ScheduleList)
        epochs = list(block.events[0].times_evt)
        assert epochs == [50, 123, 3650]
        if individual:
            block.events = [
                Schedule(t_start=t, t_end=t, t_period=5000) for t in epochs
            ]
        if localize:
            # Disable anticipation only in this test to exercise native event
            # localization/rejection; production retains native estimates.
            for event in block.events:
                event.estimate = lambda t: None
        runtime.simulation.add_block(ODE(lambda x, u, t: -0.01 * x, 1.0))
        first = runtime.run()
        rejected = [a for a in runtime.simulation.attempts if not a[0]]
        assert rejected
        assert all(before == after for _, before, after in rejected)
        assert sorted(t for e in block.events for t in e) == epochs
        assert runtime.run() == first
        rows = first["assemblies"]["thermal"]["intervals"]
        assert set(epochs) <= {r["time_s"] for r in rows}
        # Old demand belongs to the ending interval; new values follow it.
        assert first["assemblies"]["thermal"]["energies_j"][
            "demand"
        ] == pytest.approx(4400000)
        results.append((first, work_counters(runtime)))
    assert results[0] == results[1]


@pytest.mark.parametrize(
    "entry,attribute",
    [
        ("modular_heat_supply/scenario.yaml", "coordinator"),
        ("modular_thermal/switching_c.yaml", "control"),
    ],
)
def test_other_builders_keep_controller_actions_and_irregular_inputs(
    entry, attribute
):
    from pathlib import Path

    from enersyslab.modular_config import load_modular

    config = load_modular(Path(__file__).parents[1] / "examples" / entry)
    if attribute == "control":
        data = config.model_dump()
        # One off-grid change and one change coinciding with a periodic tick.
        data["scenario"]["inputs"][1]["time_s"] = 20.5
        config = type(config).model_validate(data)
    results = []
    for individual in (True, False):
        runtime = build_modular(config.model_copy(deep=True))
        block = getattr(runtime, attribute)
        lists = [e for e in block.events if isinstance(e, ScheduleList)]
        assert len(lists) == 1
        assert len(block.events) <= 2
        event = lists[0]
        if individual:
            block.events.remove(event)
            # Preserve the input action, without the list's completion wrapper.
            action = block.tick if attribute == "control" else None
            block.events += [
                Schedule(
                    t_start=t,
                    t_end=t,
                    t_period=config.scenario.duration_s + 1,
                    func_act=action,
                )
                for t in event.times_evt
            ]
        result = runtime.run()
        assert runtime.run() == result
        results.append(result)
    assert results[0] == results[1]


def test_probe_runner_keeps_future_events_and_caller_configuration(
    monkeypatch,
):
    import enersyslab.numerical_comparison as comparison

    data = configuration("explicit").model_dump()
    initial = data["scenario"]["inputs"]["thermal"][0]
    data["scenario"]["duration_s"] = 31536000
    data["scenario"]["inputs"]["thermal"] += [
        dict(initial, time_s=86400),
        dict(initial, time_s=31535999),
    ]
    config = ModularConfiguration.model_validate(data)
    constructed = []
    original_build = comparison.build_modular

    def observe(config):
        runtime = original_build(config)
        constructed.append(
            (config.scenario.duration_s, event_inventory(runtime.simulation))
        )
        return runtime

    monkeypatch.setattr(comparison, "build_modular", observe)
    run = comparison.run_comparison(
        config,
        {},
        warmup=False,
        probe_duration_s=150,
    )["runs"]["reference"]
    assert run["passed"]
    assert constructed == [
        (31536000, {"registered_objects": 1, "explicit_timestamps": 2})
    ]
    assert (
        config.scenario.duration_s == run["constructed_horizon_s"] == 31536000
    )
    assert run["executed_duration_s"] == 150
