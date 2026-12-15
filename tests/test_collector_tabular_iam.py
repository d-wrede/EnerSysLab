"""Independent checks of tabulated optics and mean-fluid engineering curves."""

from pathlib import Path

import pytest
import yaml

from enersyslab.config import QuadraticSolarParameters
from enersyslab.models import (
    _effective_irradiance,
    collector_effective_irradiance,
    collector_outlet,
)
from enersyslab.solar import PlaneIrradiance
from enersyslab.solar_operating_point import NativeCollector
from tests.test_quadratic_collector import PARAMETERS

REFERENCE = Path(__file__).parents[1] / (
    "projects/schloss_tempelhof/parameters/htheatstore_3020m2.yaml"
)


@pytest.fixture
def parameters():
    return QuadraticSolarParameters.model_validate(
        yaml.safe_load(REFERENCE.read_text())
    ).model_dump()


@pytest.mark.parametrize(
    "angle,factor",
    [
        (0, 1),
        (30, 0.97),
        (60, 0.82),
        (80, 0.32),
        (90, 0),
        (120, 0),
        (35, 0.955),
        (85, 0.16),
    ],
)
def test_tabular_beam_and_diffuse_applied_once(parameters, angle, factor):
    radiation = PlaneIrradiance(600, 200, angle)
    expected = 600 * factor + 200 * 0.930
    assert collector_effective_irradiance(
        parameters, radiation
    ) == pytest.approx(expected)
    # Prescribe both temperatures and derive flow from the independent curve.
    inlet, outlet, ambient = 313.15, 343.15, 293.15
    delta = (inlet + outlet) / 2 - ambient
    power = 3020 * (0.745 * expected - 2.067 * delta - 0.009 * delta**2)
    flow = power / (4180 * (outlet - inlet))
    assert flow > 0
    assert collector_outlet(
        parameters, radiation, inlet, ambient, flow, 4180
    ) == pytest.approx((outlet, power))
    assert NativeCollector(parameters).target_flow(
        radiation, inlet, ambient, outlet, 4180
    ) == pytest.approx(flow)


def test_diffuse_dark_hot_and_component_requirement(parameters):
    assert (
        collector_effective_irradiance(parameters, PlaneIrradiance(0, 400, 90))
        == 372
    )
    assert collector_outlet(
        parameters, PlaneIrradiance(0, 0, 90), 280, 293, 1, 4180
    ) == (280, 0)
    assert collector_outlet(
        parameters, PlaneIrradiance(20, 10, 60), 380, 293, 1, 4180
    ) == (380, 0)
    with pytest.raises(ValueError, match="prepared solar"):
        collector_outlet(parameters, 800, 313, 293, 1, 4180)


def test_area_conversion_requires_all_coefficients(parameters):
    # Synthetic area ratio; the manufacturer aperture is not assumed.
    aperture = dict(
        parameters,
        reference_area_basis="aperture",
        reference_area_m2=3020 * 0.9,
    )
    for key in ("eta_0", "a1_w_per_m2_k", "a2_w_per_m2_k2"):
        aperture[key] /= 0.9
    QuadraticSolarParameters.model_validate(aperture)
    radiation = PlaneIrradiance(600, 200, 60)
    assert collector_outlet(
        aperture, radiation, 313, 293, 20, 4180
    ) == pytest.approx(
        collector_outlet(parameters, radiation, 313, 293, 20, 4180)
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"iam_table": []},
        {"iam_table": [(0, 1), (0, 0.9), (90, 0)]},
        {"iam_table": [(0, 0.9), (90, 0)]},
        {"iam_table": [(0, 1), (90, 0.1)]},
        {"iam_table": [(0, 1), (90, float("nan"))]},
        {"iam_table": [(0, 1), (90, 0)], "iam_b0": 0.1},
        {"iam_diffuse": 1.1},
        {"iam_diffuse": -1},
    ],
)
def test_invalid_optics(extra):
    with pytest.raises(ValueError):
        QuadraticSolarParameters.model_validate(dict(PARAMETERS, **extra))


def test_diffuse_modifier_does_not_modify_unconfigured_beam():
    p = dict(PARAMETERS, iam_diffuse=0.93)
    assert (
        collector_effective_irradiance(p, PlaneIrradiance(600, 200, 90)) == 786
    )


def test_optics_cache_is_independent_of_fluid_trials(parameters):
    _effective_irradiance.cache_clear()
    radiation = PlaneIrradiance(600, 200, 35)
    for inlet in range(300, 330):
        collector_outlet(parameters, radiation, inlet, 293, 20, 4180)
    info = _effective_irradiance.cache_info()
    assert info.misses == 1
    assert info.hits == 29


def test_tabular_yaml_runtime_conserves_energy(tmp_path, parameters):
    from enersyslab.config import load_configuration
    from enersyslab.simulation import build_simulation
    from tests.test_thermal_system import synthetic_case

    path = synthetic_case(tmp_path)
    plant_path = tmp_path / "plant.yaml"
    plant = yaml.safe_load(plant_path.read_text())
    plant["components"]["collectors"]["model"] = "quadratic_collector"
    plant["components"]["collectors"]["parameters"] = dict(
        parameters, reference_area_m2=100
    )
    plant_path.write_text(yaml.safe_dump(plant))
    runtime = build_simulation(*load_configuration(path))
    balances = runtime.run().export(tmp_path / "run")
    assert all(balance["within_tolerance"] for balance in balances.values())


def test_tabular_piped_operating_point_matches_general_search(parameters):
    from dataclasses import replace

    from enersyslab.experiments.solar_reference import load_reference
    from enersyslab.solar_search import native_piped_operating_point
    from tests.test_dynamic_solar_control import YAML, synthetic_provider

    reference = load_reference(YAML)
    circuit, _ = reference.models()
    circuit = replace(
        circuit,
        collector=NativeCollector(dict(parameters, reference_area_m2=100)),
    )
    inputs = replace(
        synthetic_provider(8000),
        irradiance_w_per_m2=PlaneIrradiance(600, 200, 60),
    )
    fast = native_piped_operating_point(circuit, inputs)
    general = circuit.solve(inputs)
    assert fast.feasible == general.feasible
    assert fast.feasible
    assert fast.mass_flow_kg_per_s == pytest.approx(
        general.mass_flow_kg_per_s, abs=2e-8
    )
    assert fast.delivered_power_w == pytest.approx(general.delivered_power_w)


def test_zero_optical_input_cannot_harvest_ambient_heat(parameters):
    assert collector_outlet(
        parameters, PlaneIrradiance(600, 0, 90), 280, 293, 1, 4180
    ) == (280, 0)


def test_native_collector_snapshots_nested_table(parameters):
    collector = NativeCollector(parameters)
    radiation = PlaneIrradiance(600, 200, 60)
    before = collector.evaluate(radiation, 313, 293, 20, 4180)
    parameters["iam_table"][6] = (60, 0.1)
    assert collector.evaluate(radiation, 313, 293, 20, 4180) == before


def test_pure_diffuse_lossless_output_uses_beam_efficiency_once(parameters):
    p = dict(parameters, a1_w_per_m2_k=0, a2_w_per_m2_k2=0)
    outlet, power = collector_outlet(
        p, PlaneIrradiance(0, 400, 90), 313, 293, 20, 4180
    )
    expected = 3020 * 0.745 * 0.930 * 400
    assert power == pytest.approx(expected)
    assert outlet == pytest.approx(313 + expected / (20 * 4180))


def test_legacy_normalized_configuration_remains_identical():
    assert QuadraticSolarParameters.model_validate(
        PARAMETERS
    ).model_dump() == {**PARAMETERS, "iam_b0": None}
