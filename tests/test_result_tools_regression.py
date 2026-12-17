"""Exercise saved-run tools through the public YAML/CLI contracts."""

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest
import yaml

pytest.importorskip("thermal_energy_storage_model")

from enersyslab.cli import main
from enersyslab.modular_config import load_modular
from enersyslab.plotting import load_run, prepare_curves
from enersyslab.replay import build_replay
from enersyslab.results import read_result_json

ROOT = Path(__file__).parents[1]
ENTRY = ROOT / "examples/modular_routing/scenario.yaml"
CASES = [
    ("A", False, 75),
    ("B", True, 75),
    ("C", True, 300),
    ("D", True, 900),
    ("irregular", False, 75),
]


def hashes(directory):
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in directory.iterdir()
        if p.suffix in (".csv", ".yaml")
        or p.name
        in ("manifest.json", "modular_result.json", "energy_balance.json")
    }


@pytest.mark.parametrize("case,mixed,maximum", CASES)
def test_cli_result_tools_matrix(tmp_path, case, mixed, maximum):
    destination = os.environ.get("RESULT_TOOLS_OUTPUT")
    directory = (Path(destination) if destination else tmp_path) / case
    directory.mkdir(parents=True, exist_ok=True)
    config = load_modular(ENTRY).model_dump()
    config["scenario"]["duration_s"] = 3675
    config["scenario"]["max_dt_s"] = maximum
    config["scenario"]["initial_state"]["ptes"]["temperatures_k"] = [
        328.15 - 0.3 * i for i in range(10)
    ]
    config["scenario"]["inputs"]["thermal"] = [
        dict(time_s=0, heat_demand_w=400000),
        dict(
            time_s=755 if case == "irregular" else 750,
            irradiance_w_per_m2=800,
            ambient_temperature_k=293.15,
            heat_demand_w=30000,
        ),
        dict(time_s=1501 if case == "irregular" else 1500, heat_demand_w=0),
        dict(
            time_s=2257 if case == "irregular" else 2250,
            irradiance_w_per_m2=0,
            heat_demand_w=400000,
        ),
    ]
    if mixed:
        plant = yaml.safe_load(
            (
                ROOT / "projects/schloss_tempelhof/benchmarks/"
                "solar70_variant_e.yaml"
            ).read_text()
        )
        config["plant"] = plant
        config["scenario"]["initial_state"]["buffer"] = dict(
            temperature_k=323.15
        )
    entry = directory / "scenario.yaml"
    for section in ("plant", "controls"):
        (directory / f"{section}.yaml").write_text(
            yaml.safe_dump(config[section])
        )
    entry.write_text(
        yaml.safe_dump(
            dict(
                modular_version="plant-1",
                plant="plant.yaml",
                controls="controls.yaml",
                scenario=config["scenario"],
            )
        )
    )
    assert main(["validate", str(entry)]) == 0
    assert main(["simulate", str(entry), "--output", str(directory)]) == 0
    manifest, balances, traces = load_run(directory)
    native = {t.name: t for t in traces}
    result = read_result_json(directory / "modular_result.json")
    rows = result["assemblies"]["thermal"]["intervals"]
    times = np.array([0, *[r["time_s"] for r in rows]])
    steps = np.r_[0, np.diff(times)]
    assert all(b["within_tolerance"] for b in balances.values())
    assert max(steps) <= maximum
    if case == "irregular":
        assert len(set(steps[1:])) > 1
    assert manifest["numerical_settings"]
    portable = json.loads((directory / "manifest.json").read_text())
    assert portable["result_version"] == "2.0"
    assert (
        "layer_0_temperature_deg_c"
        in (directory / "ptes.csv").read_text().splitlines()[0]
    )
    assert (
        "routing_delivered_energy_kwh"
        in portable["results"]["ptes"]["channels"]
    )
    for trace in traces:
        np.testing.assert_array_equal(trace.times, times)
        np.testing.assert_array_equal(trace.data["dt_s"], steps)
        log = []
        prepare_curves(trace, max_points=5, reduction_log=log)
        assert all(
            r["displayed_points"] <= 5 or r["budget_exceeded"] for r in log
        )
    # Compare exported state directly with the native accepted archive, not
    # merely with another reader of the same CSV files.
    for name in ("ptes", "buffer"):
        observations = [r["storages"][name]["observations"] for r in rows]
        for channel in observations[0]:
            np.testing.assert_allclose(
                native[name].data[channel][1:],
                [o[channel] for o in observations],
                rtol=1e-12,
                atol=1e-6,
            )
    for name in ("boiler", "boiler_2"):
        np.testing.assert_array_equal(
            native[name].data["mode"][1:],
            [r["boilers"][name]["mode"] for r in rows],
        )
    ptes = native["ptes"]
    for key in (
        "new_charge",
        "ptes_discharge",
        "existing_charge",
        "buffer_discharge",
        "delivered",
        "pellet",
    ):
        assert ptes.data[f"routing_{key}_energy_j"][-1] > 0
    assert (
        bool(native["buffer"].metadata.get("model") == "mixed_water_tank")
        == mixed
    )
    if mixed:
        assert "layer_1_temperature_k" not in native["buffer"].data
        np.testing.assert_allclose(
            native["buffer"].data["layer_0_temperature_k"],
            native["buffer"].data["mean_temperature_k"],
            rtol=0,
            atol=1e-12,
        )
    snapshot = hashes(directory)
    assert main(["replay", str(directory), "--step-s", "130"]) == 0
    assert (
        main(["replay", str(directory), "--step-s", "130", "--data-only"]) == 0
    )
    replay = build_replay(directory, step_s=130)
    grid = np.asarray(replay["time_s"])
    evidence = []
    # Independent native states and cumulative-energy differences, not renderer
    # output, supply browser assertions at start, inside the run, and its end.
    for i in (0, len(grid) // 2, len(grid) - 1):
        values = {
            c: float(np.interp(grid[i], ptes.times, ptes.data[c]))
            for c in ["stored_energy_j", *replay["traces"]["ptes"]["layers"]]
        }
        values["buffer_temperature_k"] = float(
            np.interp(
                grid[i], times, native["buffer"].data["mean_temperature_k"]
            )
        )
        for target in ("solar", "delivered", "boiler"):
            source = ptes.data[f"{target}_energy_j"]
            values[f"{target}_energy_j"] = float(
                np.interp(grid[i], times, source)
            )
            left = min(i, len(grid) - 2)
            values[f"{target}_power_w"] = float(
                np.diff(np.interp(grid[left : left + 2], times, source))[0]
                / (grid[left + 1] - grid[left])
            )
        for channel in replay["traces"]["buffer"]["layers"]:
            values[f"buffer.{channel}"] = float(
                np.interp(grid[i], times, native["buffer"].data[channel])
            )
        values["ground_temperature_k"] = float(
            np.interp(
                grid[i],
                times,
                ptes.data["ground_layer_1_cell_2_temperature_k"],
            )
        )
        left = min(i, len(grid) - 2)
        for target in ("new_charge", "ptes_discharge", "existing_charge"):
            source = ptes.data[f"routing_{target}_energy_j"]
            values[f"{target}_power_w"] = float(
                np.diff(np.interp(grid[left : left + 2], times, source))[0]
                / (grid[left + 1] - grid[left])
            )
        evidence.append(dict(time_s=float(grid[i]), values=values))
    (directory / "browser_reference.json").write_text(json.dumps(evidence))
    for target in ("solar", "delivered", "boiler"):
        channel = replay["metrics"][f"{target}_energy_j:mean"]
        assert np.dot(channel["values"][:-1], np.diff(grid)) == pytest.approx(
            ptes.data[f"{target}_energy_j"][-1]
        )
    if case in ("A", "B"):
        for fmt in ("html", "png"):
            assert (
                main(
                    [
                        "plot",
                        str(directory),
                        "--format",
                        fmt,
                        "--max-points",
                        "5",
                        "--start-s",
                        "600",
                        "--end-s",
                        "2500",
                        "--output",
                        str(directory / f"plots-{fmt}"),
                    ]
                )
                == 0
            )
        assert (
            main(
                [
                    "plot",
                    str(directory),
                    "--full-resolution",
                    "--output",
                    str(directory / "plots-full"),
                ]
            )
            == 0
        )
    assert hashes(directory) == snapshot
    restart = load_modular(entry, initial_state_from=directory, duration_s=75)
    for name in ("ptes", "buffer"):
        state = restart.scenario.initial_state[name]
        if mixed and name == "buffer":
            assert state.temperature_k == pytest.approx(
                native[name].data["mean_temperature_k"][-1]
            )
        else:
            np.testing.assert_allclose(
                state.temperatures_k,
                [
                    native[name].data[f"layer_{i}_temperature_k"][-1]
                    for i in range(len(state.temperatures_k))
                ],
            )
    ground = restart.scenario.initial_state["ptes"].ground_temperatures_k
    np.testing.assert_allclose(
        ground,
        [
            [
                ptes.data[f"ground_layer_{i}_cell_{j}_temperature_k"][-1]
                for j in range(10)
            ]
            for i in range(10)
        ],
    )
    assert (
        main(
            [
                "simulate",
                str(entry),
                "--duration-s",
                "75",
                "--initial-state-from",
                str(directory),
                "--output",
                str(directory / "restarted"),
            ]
        )
        == 0
    )
    bad = yaml.safe_load((directory / "restart_state.yaml").read_text())
    bad["initial_state"]["buffer"] = (
        dict(temperatures_deg_c=[50] * 5)
        if mixed
        else dict(temperature_deg_c=50)
    )
    invalid = directory / "incompatible.yaml"
    invalid.write_text(yaml.safe_dump(bad))
    with pytest.raises(ValueError):
        load_modular(entry, initial_state_from=invalid)
    bad["initial_state"]["buffer"] = yaml.safe_load(
        (directory / "restart_state.yaml").read_text()
    )["initial_state"]["buffer"]
    bad["initial_state"]["ptes"]["ground_temperatures_deg_c"][0].pop()
    invalid.write_text(yaml.safe_dump(bad))
    with pytest.raises(ValueError):
        load_modular(entry, initial_state_from=invalid)
