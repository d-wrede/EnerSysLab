"""Square pit geometry, surface conductances and unequal layer inventories."""

from math import sqrt
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from enersyslab.annual_report import calendar_report
from enersyslab.config import StratifiedParameters, Water, read_yaml

PROJECT = Path(__file__).parents[1] / "tests/fixtures/tempelhof_legacy"


def parameters():
    raw = read_yaml(PROJECT / "plant_stratified.yaml")["components"]["ptes"][
        "parameters"
    ]
    raw.pop("volume_m3")
    raw.update(
        geometry="truncated_pyramid",
        top_side_length_m=4.0,
        bottom_side_length_m=2.0,
        height_m=3.0,
        charge_in_height_m=3.0,
        discharge_out_height_m=3.0,
        layers=3,
    )
    return raw


def test_geometry_derivation_validation_and_legacy_default():
    raw = parameters()
    config = StratifiedParameters.model_validate(raw)
    assert config.volume_m3 == 28.0
    assert config.surface_areas_m2 == pytest.approx((16, 12 * sqrt(10), 4))
    assert StratifiedParameters.model_validate(config.model_dump()) == config
    legacy = read_yaml(PROJECT / "plant_stratified.yaml")["components"][
        "ptes"
    ]["parameters"]
    legacy.pop("geometry")
    assert StratifiedParameters.model_validate(legacy).geometry == "cylinder"


@pytest.mark.parametrize(
    "changes",
    [
        {"top_side_length_m": None},
        {"bottom_side_length_m": 5.0},
        {"top_side_length_m": float("inf")},
        {"volume_m3": 27.0},
        {"geometry": "cylinder", "volume_m3": 28.0},
        {"u_lid_w_per_m2_k": 0.15},
        {"loss_model": "surface_ambient"},
    ],
)
def test_invalid_geometry_and_loss_combinations(changes):
    with pytest.raises(ValidationError):
        StratifiedParameters.model_validate(parameters() | changes)


def surface_parameters():
    raw = parameters()
    raw.pop("ua_w_per_k")
    raw.update(
        loss_model="surface_ambient",
        u_lid_w_per_m2_k=0.15,
        u_side_w_per_m2_k=0.10,
        u_floor_w_per_m2_k=0.20,
    )
    return raw


def test_surface_ua_is_derived_and_conflicts_are_rejected():
    raw = surface_parameters()
    config = StratifiedParameters.model_validate(raw)
    assert config.ua_w_per_k == pytest.approx(0.15 * 16 + 1.2 * sqrt(10) + 0.8)
    assert StratifiedParameters.model_validate(config.model_dump()) == config
    with pytest.raises(ValidationError, match="conflicts"):
        StratifiedParameters.model_validate(raw | {"ua_w_per_k": 400.0})


@pytest.mark.parametrize("surface_losses", [False, True])
def test_adapter_uses_frustum_volumes_and_exact_surface_losses(surface_losses):
    tes = pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage

    raw = surface_parameters() if surface_losses else parameters()
    p = StratifiedParameters.model_validate(raw).model_dump()
    water = Water(density_kg_per_m3=1000.0, specific_heat_j_per_kg_k=4180.0)
    profile = np.array([343.15, 333.15, 313.15])
    storage = TwoCircuitStorage(p, water, profile, 283.15, None)
    assert isinstance(
        storage.model.config.geometry, tes.TruncatedPyramidGeometry
    )
    # Exact integrals of (2 + 2*z/3)**2 over [2,3], [1,2], [0,1].
    volumes = np.array([364, 244, 148]) / 27
    np.testing.assert_allclose(storage.node_volumes, volumes)
    storage.update(0)
    mean = float(np.dot(volumes, profile) / 28)
    assert storage.outputs[0] == pytest.approx(mean)
    energy = float(np.dot(volumes, profile - 273.15) * 1000 * 4180)
    assert storage.outputs[6] == pytest.approx(energy)
    model = storage.model
    temperatures = profile - 273.15
    heat = model.config.loss_model.Q_loss_nodes(
        temperatures, model.A_wall, np.array([2.5, 1.5, 0.5])
    )
    if surface_losses:
        sides = 4 * np.array([11 / 3, 3, 7 / 3]) * sqrt(10) / 3
        conductance = 0.1 * sides + np.array([0.15 * 16, 0, 0.2 * 4])
        np.testing.assert_allclose(heat, conductance * (10 - temperatures))
    else:
        np.testing.assert_allclose(
            heat,
            p["ua_w_per_k"]
            / sum(model.A_wall)
            * model.A_wall
            * (10 - temperatures),
        )


def test_calendar_inventory_uses_stored_energy_for_unequal_layers():
    channels = [
        "layer_0_temperature_k",
        "layer_1_temperature_k",
        "stored_energy_j",
        "solar_energy_j",
        "boiler_energy_j",
        "demand_energy_j",
        "delivered_energy_j",
        "unmet_energy_j",
        "loss_energy_j",
    ]
    # Hot upper layer has three times the capacity of the colder lower layer.
    data = np.array(
        [
            [343.15, 343.15],
            [313.15, 312.15],
            [250.0, 249.0],
            [0, 0],
            [0, 0],
            [0, 1],
            [0, 1],
            [0, 0],
            [0, 0],
        ]
    )
    annual = calendar_report([0, 1], channels, data, 4)["annual"]
    assert annual["initial_state"]["stored_energy_relative_0_deg_c_mwh"] == (
        pytest.approx(250 / 3.6e9)
    )
    assert annual["stored_energy_change_mwh"] == pytest.approx(-1 / 3.6e9)
    assert annual["system_residual_mwh"] == pytest.approx(0, abs=1e-20)
