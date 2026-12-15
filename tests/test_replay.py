"""Conservative replay bins, portable HTML and explicit missing evidence."""

import base64
import csv
import gzip
import json
import re

import numpy as np
import pytest

from enersyslab.cli import main
from enersyslab.replay import build_replay, export_replay
from enersyslab.results import channel_metadata
from enersyslab.solar import sun_vector


def saved_replay(tmp_path):
    times = [0, 10, 10, 40, 45]
    energy = [0, 100000, 100000, 700000, 750000]
    channels = {
        "stored_energy_j": [1e9 + e for e in energy],
        "solar_energy_j": energy,
        "boiler_energy_j": [0] * 5,
        "delivered_energy_j": [0] * 5,
        "unmet_energy_j": [0] * 5,
        "incident_energy_j_per_m2": [e / 100 for e in energy],
        "layer_0_temperature_k": [300, 301, 302, 303, 304],
        "layer_1_temperature_k": [290, 291, 292, float("nan"), 294],
        "pump_command": [0, 0, 1, 0, 1],
        "heat_power_w": [0, 10, 10, 20, 10],
    }
    with (tmp_path / "tank.csv").open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(["time_s", "dt_s", *channels])
        writer.writerows(
            zip(times, [0, 10, 0, 30, 5], *channels.values(), strict=True)
        )
    specs = {c: channel_metadata(c) for c in channels}
    specs["heat_power_w"].update(kind="interval_mean", timing="interval_end")
    manifest = {
        "result_version": "1.0",
        "plant": {
            "components": {
                name: dict(kind=kind, model="example", parameters={})
                for name, kind in (
                    ("tank", "thermal_storage"),
                    ("field", "solar_thermal"),
                    ("heater", "heat_generator"),
                    ("houses", "thermal_load"),
                )
            },
            "connections": [{"from": "field.outlet", "to": "tank.inlet"}],
        },
        "results": {"tank": {"file": "tank.csv", "channels": specs}},
        "assumptions": ["synthetic fixture </script><script>bad()</script>"],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "energy_balance.json").write_text(
        json.dumps(
            {
                "tank": {
                    c: v[-1]
                    for c, v in channels.items()
                    if c.endswith("_energy_j")
                }
            }
        )
    )
    return tmp_path


def test_conservative_nonuniform_steps_duplicates_and_final_partial_bin(
    tmp_path,
):
    data = build_replay(saved_replay(tmp_path), step_s=12)
    assert data["time_s"] == [0, 10, 12, 24, 36, 40, 45]
    channels = data["traces"]["tank"]["channels"]
    rates = channels["solar_energy_j:mean"]["values"]
    assert np.dot(rates[:-1], np.diff(data["time_s"])) == pytest.approx(750000)
    assert rates[0] == pytest.approx(10000)
    assert channels["solar_energy_j"]["values"][-1] == 750000
    assert channels["pump_command"]["values"] == [0, 1, 1, 1, 1, 0, 1]
    assert channels["layer_1_temperature_k"]["values"][2] is None
    assert data["weather"] is None
    assert data["graph"]["connections"][0]["from"] == "field.outlet"
    assert data["roles"]["storage"] == "tank"
    assert data["inventory_reference_deg_c"] == 0


def test_pellet_cascade_replay_aggregates_useful_heat(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.config import load_configuration
    from enersyslab.simulation import build_simulation
    from tests.test_pellet_cascade import write_case

    runtime = build_simulation(*load_configuration(write_case(tmp_path))).run()
    directory = tmp_path / "saved"
    runtime.export(directory)
    data = build_replay(directory)
    assert data["roles"]["boilers"] == ["boiler", "boiler_2"]
    assert data["roles"]["boiler"] == "boiler_2"
    assert data["roles"]["solar_fields"] == ["collectors"]
    # The representative outlet must follow topology, not manifest order.
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    components = manifest["plant"]["components"]
    manifest["plant"]["components"] = dict(reversed(list(components.items())))
    manifest_path.write_text(json.dumps(manifest))
    assert build_replay(directory)["roles"]["boiler"] == "boiler_2"
    useful = [
        data["traces"][name]["channels"]["useful_energy_j"]["values"][-1]
        for name in ("boiler", "boiler_2")
    ]
    assert all(energy > 0 for energy in useful)
    total = sum(useful)
    channel = data["metrics"]["boiler_energy_j"]
    assert channel["sources"] == ["routing_pellet_energy_j"]
    assert channel["values"][-1] == pytest.approx(total)
    rates = data["metrics"]["boiler_energy_j:mean"]["values"]
    assert np.dot(rates[:-1], np.diff(data["time_s"])) == pytest.approx(total)
    assert "supply_temperature_k" in data["traces"]["consumers"]["channels"]


def test_html_is_self_contained_and_escapes_saved_content(tmp_path):
    directory = saved_replay(tmp_path)
    path = export_replay(directory)
    html = path.read_text()
    assert "<script src=" not in html
    assert "bad()</script>" not in html
    assert html.count("</script>") == 2
    packed = re.search(r'data-encoding="gzip-base64">([^<]+)', html)[1]
    embedded = json.loads(gzip.decompress(base64.b64decode(packed)))
    assert embedded["replay_version"] == "1.0"
    assert "bad()" in embedded["assumptions"][0]
    assert "Third-party licenses" in html
    assert "process.env.NODE_ENV" not in html
    assert main(["replay", str(directory), "--data-only"]) == 0
    assert (
        json.loads((directory / "replay.json").read_text())["replay_version"]
        == "1.0"
    )


def test_invalid_grid_balance_and_unsupported_version(tmp_path):
    directory = saved_replay(tmp_path)
    for step in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            build_replay(directory, step_s=step)
    (directory / "energy_balance.json").write_text(
        '{"tank":{"solar_energy_j":2}}'
    )
    with pytest.raises(ValueError, match="Balance mismatch"):
        build_replay(directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest["result_version"] = "99"
    (directory / "manifest.json").write_text(json.dumps(manifest))
    assert main(["replay", str(directory)]) == 1


def test_shared_solar_geometry_unit_vector_and_night():
    assert sun_vector(0, 49.128, 10.206)[2] < 0
    assert sun_vector(172 * 86400 + 12 * 3600, 49.128, 10.206)[2] > 0.8
    assert sum(
        v * v for v in sun_vector(123456, 49.128, 10.206)
    ) == pytest.approx(1)


def test_interval_command_edges_and_local_observation_gaps(tmp_path):
    directory = saved_replay(tmp_path)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["results"]["tank"]["channels"]["pump_command"].update(
        timing="interval_end"
    )
    manifest_path.write_text(json.dumps(manifest))
    data = build_replay(directory, step_s=5)
    channels = data["traces"]["tank"]["channels"]
    # [0,10) uses the command at the interval endpoint, [10,40) the next.
    assert channels["pump_command"]["values"][:3] == [0, 0, 0]
    assert channels["pump_command"]["values"][8] == 1
    path = directory / "tank.csv"
    rows = list(csv.reader(path.open()))
    index = rows[0].index("heat_power_w")
    rows[3][index] = "nan"  # zero-duration event: no missing time
    rows[4][index] = "nan"  # missing (10,40] observation
    with path.open("w") as stream:
        csv.writer(stream).writerows(rows)
    channels = build_replay(directory, step_s=5)["traces"]["tank"]["channels"]
    assert channels["heat_power_w"]["values"][:2] == [10, 10]
    assert channels["heat_power_w"]["values"][2] is None
    assert channels["heat_power_w"]["values"][-2:] == [10, 10]


@pytest.mark.parametrize("full", [True, False])
def test_ground_export_preserves_full_profiles_and_legacy_gaps(tmp_path, full):
    directory = saved_replay(tmp_path)
    path = directory / "tank.csv"
    with path.open() as stream:
        rows = list(csv.reader(stream))
    new_channels = []
    for i in range(2):
        for j in range(3 if full else 1):
            channel = (
                f"ground_layer_{i}_cell_{j}_temperature_k"
                if full
                else f"ground_near_wall_{i}_temperature_k"
            )
            new_channels.append(channel)
            rows[0].append(channel)
            for k, row in enumerate(rows[1:]):
                row.append(280 + 10 * i + j + k)
    with path.open("w") as stream:
        csv.writer(stream).writerows(rows)
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["plant"]["components"]["tank"]["parameters"] = dict(
        loss_model="transient_ground",
        layers=2,
        height_m=4,
        ground=dict(layers=3, thickness_m=6),
        upper_side_boundary="air",
    )
    manifest["results"]["tank"]["channels"].update(
        {c: channel_metadata(c) for c in new_channels}
    )
    path.write_text(json.dumps(manifest))
    replay = build_replay(directory, step_s=5)
    ground = replay["traces"]["tank"]["ground"]
    assert ground["active_chains"] == [False, True]
    assert ground["distances_m"] == [1, 3, 5]
    assert ground["heights_m"] == [3, 1]
    assert ground["bottom_chain"] == 1
    assert ground["channels"][1][0] == new_channels[3 if full else 1]
    if full:
        assert (
            ground["channels"][1][2] == "ground_layer_1_cell_2_temperature_k"
        )
        assert (
            replay["traces"]["tank"]["channels"][new_channels[-1]]["values"][
                -1
            ]
            == 296
        )
        assert not any("ältere Lauf" in w for w in replay["warnings"])
    else:
        assert ground["channels"][1][1:] == [None, None]
        assert any("ältere Lauf" in w for w in replay["warnings"])


def test_routed_saved_simulation_aggregates_fields_and_preserves_buffer(
    tmp_path,
):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.config import load_configuration
    from enersyslab.simulation import build_simulation
    from tests.test_solar_routing import fixture_scenario

    scenario = fixture_scenario(tmp_path)
    runtime = build_simulation(*load_configuration(scenario)).run()
    directory = tmp_path / "saved"
    runtime.export(directory)
    replay = build_replay(directory)
    assert replay["roles"]["solar_fields"] == [
        "existing_collectors",
        "new_collectors",
    ]
    assert replay["roles"]["buffer"] == "buffer"
    assert replay["buffer"]["volume_m3"] == 15
    assert replay["buffer"]["capacity_j_per_k"] == 15 * 1000 * 4180
    assert len(replay["sun"]["north"]) == len(replay["time_s"])
    metrics = replay["metrics"]
    source = replay["traces"]["ptes"]["channels"]
    for name in (
        "solar_energy_j",
        "boiler_energy_j",
        "delivered_energy_j",
        "ptes_charge_energy_j",
        "ptes_discharge_energy_j",
        "buffer_charge_energy_j",
        "buffer_discharge_energy_j",
    ):
        channel = metrics[name]
        expected = sum(
            np.array(source[c]["values"]) for c in channel["sources"]
        )
        np.testing.assert_allclose(channel["values"], expected)
        power = np.array(metrics[name + ":mean"]["values"][:-1])
        assert np.dot(power, np.diff(replay["time_s"])) == pytest.approx(
            expected[-1] - expected[0]
        )
    summary_path = directory / "routing_summary.json"
    summary = json.loads(summary_path.read_text())
    expected_solar = sum(
        summary[k]
        for k in (
            "existing_direct",
            "new_direct",
            "existing_charge",
            "new_charge",
        )
    )
    assert metrics["solar_energy_j"]["values"][-1] / 3.6e9 == pytest.approx(
        expected_solar
    )
    temperature = replay["traces"]["buffer"]["channels"]["mean_temperature_k"][
        "values"
    ][-1]
    assert temperature == pytest.approx(runtime.storage.buffer_temperature)
    summary["new_charge"] += 1
    summary_path.write_text(json.dumps(summary))
    with pytest.raises(ValueError, match="Routing summary mismatch"):
        build_replay(directory)


def test_coverage_uses_saved_delivery_assignment_and_includes_unmet(tmp_path):
    """Coverage uses assigned delivery and includes unmet demand."""
    from types import SimpleNamespace

    from enersyslab.replay import _routing_metrics

    names = (
        "new_direct",
        "new_charge",
        "pellet",
        "delivered",
        "unmet",
        "ptes_discharge",
        "existing_charge",
        "buffer_discharge",
        "existing_direct",
        "pellet_charge",
        "pellet_direct",
        "solar_network",
        "pellet_network",
        "unknown_network",
    )
    data = {f"routing_{name}_energy_j": np.array([0.0, 0.0]) for name in names}
    data["routing_solar_network_energy_j"] = np.array([100.0, 900.0])
    data["routing_delivered_energy_j"] = np.array([100.0, 900.0])
    data["routing_unmet_energy_j"] = np.array([0.0, 200.0])
    storage = SimpleNamespace(times=np.array([0.0, 10.0]), data=data)
    data["routing_new_direct_energy_j"] = np.array([0.0, 100.0])
    data["routing_ptes_discharge_energy_j"] = np.array([0.0, 300.0])
    metrics = _routing_metrics(
        tmp_path, storage, np.array([0.0, 10.0]), "pellet"
    )
    assert metrics["solar_coverage_fraction"]["values"] == [None, 0.4]
    del data["routing_pellet_charge_energy_j"]
    assert "solar_coverage_fraction" not in _routing_metrics(
        tmp_path, storage, np.array([0.0, 10.0])
    )


def test_replay_preserves_layer_thickness_with_height_sorting(tmp_path):
    """Geometry and temperature channels keep the same top-down permutation."""
    directory = saved_replay(tmp_path)
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["results"]["tank"]["layers"] = {
        "channels": ["layer_1_temperature_k", "layer_0_temperature_k"],
        "heights_m": [1.0, 3.0],
        "thicknesses_m": [1.0, 2.0],
    }
    path.write_text(json.dumps(manifest))
    trace = build_replay(directory, step_s=12)["traces"]["tank"]
    assert trace["layers"] == [
        "layer_0_temperature_k",
        "layer_1_temperature_k",
    ]
    assert trace["layer_thicknesses_m"] == [2.0, 1.0]
