"""Analytical diagnostic checks independent of physical integration."""

import numpy as np
import pytest

from enersyslab.thermal_metrics import (
    solar_metrics,
    storage_metrics,
    weighted_efficiency,
)


def test_unequal_volumes_and_direct_heat():
    result = storage_metrics([[353.15, 313.15]], [1, 3])
    assert result["diagnostic_mean_temperature_k"][0] == pytest.approx(323.15)
    assert result["direct_energy_j"][0] == pytest.approx(1000 * 4180 * 35)
    assert result["temperature_standard_deviation_k"][0] == pytest.approx(
        np.sqrt(300)
    )
    assert result["temperature_inversions"][0] == 0
    assert result["stratification_exergy_energy_j"][0] > 0


@pytest.mark.parametrize("temperature", [283.15, 323.15, 363.15])
def test_mixed_and_soc(temperature):
    result = storage_metrics([[temperature, temperature]], [1, 2])
    assert result["stratification_exergy_energy_j"][0] == pytest.approx(
        0, abs=1e-6
    )
    assert result["thermal_soc_fraction"][0] == pytest.approx(
        (temperature - 283.15) / 80
    )
    assert result["temperature_standard_deviation_k"][0] == pytest.approx(0)


def test_inversion_and_energy_invariance():
    a = storage_metrics([[353.15, 313.15]], [1, 1])
    b = storage_metrics([[313.15, 353.15]], [1, 1])
    assert b["temperature_inversions"][0] == 1
    assert a["diagnostic_stored_energy_j"] == b["diagnostic_stored_energy_j"]
    assert a["exergy_energy_j"] == b["exergy_energy_j"]
    mixed = storage_metrics([[333.15, 333.15]], [1, 1])
    assert (
        mixed["diagnostic_stored_energy_j"] == a["diagnostic_stored_energy_j"]
    )
    assert mixed["exergy_energy_j"][0] < a["exergy_energy_j"][0]
    assert a["stratification_exergy_energy_j"][0] == pytest.approx(
        a["exergy_energy_j"][0] - mixed["exergy_energy_j"][0]
    )


def test_native_solar_weighting():
    data = dict(
        irradiance_w_per_m2=np.array([0.0, 100.0, 500.0]),
        heat_power_w=np.array([0.0, 50.0, 100.0]),
        mass_flow_kg_per_s=np.ones(3),
    )
    result = solar_metrics(data, [0, 10, 30], 1)
    assert np.isnan(result["collector_efficiency_fraction"][0])
    assert weighted_efficiency(
        result["collector_energy_j"][-1], result["irradiation_energy_j"][-1]
    ) == pytest.approx(3500 / 16000)
    assert weighted_efficiency([10, 20], [100, 100]) == 0.15
    assert weighted_efficiency(0, 0) is None
    assert weighted_efficiency(np.nan, 100) is None
    assert weighted_efficiency(10, np.nan) is None


def test_variable_supply_and_thresholds():
    result = storage_metrics(
        [[343.15, 323.15], [343.15, 323.15]],
        [1, 3],
        supply_temperature_k=[333.15, 353.15],
        return_temperature_k=[313.15, 313.15],
        thresholds_k=[333.15],
    )
    assert result["direct_energy_j"][1] == 0
    assert result["direct_energy_j"][0] == pytest.approx(1000 * 4180 * 30)
    assert result["threshold_0_volume_fraction"][0] == 0.25
    assert result["threshold_0_energy_j"][0] == pytest.approx(1000 * 4180 * 10)


def test_configured_references_and_invalid_ranges():
    from enersyslab.modular_config import ThermalDiagnostics

    with pytest.raises(ValueError):
        ThermalDiagnostics(maximum_temperature_k=280)
    with pytest.raises(ValueError):
        ThermalDiagnostics(unknown=3)
    cold = storage_metrics([[303.15]], [1], ambient_temperature_k=303.15)
    assert cold["exergy_energy_j"][0] == 0


def test_endpoint_energy_metadata_and_portable_roundtrip(tmp_path):
    import json

    from enersyslab.results import channel_metadata, write_result_json
    from enersyslab.units import convert_document

    for name in (
        "direct_energy_j",
        "exergy_energy_j",
        "threshold_0_energy_j",
        "remaining_capacity_energy_j",
        "diagnostic_stored_energy_j",
    ):
        assert channel_metadata(name)["kind"] == "continuous"
    assert channel_metadata("collector_energy_j")["kind"] == "cumulative"
    document = {
        "direct_energy_j": 3.6e6,
        "diagnostic_mean_temperature_k": 333.15,
    }
    target = tmp_path / "metrics.json"
    write_result_json(target, document)
    restored = convert_document(json.loads(target.read_text()), to_si=True)
    assert restored == document


def test_enrichment_uses_configured_geometry_and_references():
    from types import SimpleNamespace

    from enersyslab.thermal_metrics import enrich_traces

    component = SimpleNamespace(
        kind="thermal_storage",
        medium="water",
        parameters={
            "geometry": "truncated_pyramid",
            "height_m": 3,
            "top_side_length_m": 3,
            "bottom_side_length_m": 1,
        },
    )
    medium = SimpleNamespace(
        density_kg_per_m3=1000, specific_heat_j_per_kg_k=4180
    )
    data = {
        "layer_0_temperature_k": np.array([353.15]),
        "layer_1_temperature_k": np.array([313.15]),
    }
    summary = enrich_traces(
        {"store": (np.array([0]), np.array([0]), data, set())},
        {"store": component},
        {"water": medium},
        {"store": {"reference_temperature_k": 313.15}},
    )
    volumes = summary["store"]["layer_volumes_m3"]
    assert sum(volumes) == pytest.approx(13)
    assert volumes[0] > volumes[1]
    assert data["diagnostic_stored_energy_j"][0] == pytest.approx(
        volumes[0] * 1000 * 4180 * 40
    )
    assert summary["store"]["references"]["reference_temperature_k"] == 313.15
