"""D2 conservation, admissibility, search and native lifecycle regressions."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from enersyslab.dynamic_solar import DynamicCollector, DynamicPipe
from enersyslab.experiments.solar_comparison import (
    build_comparison,
    summarize,
    synthetic_provider,
)
from enersyslab.experiments.solar_reference import load_reference
from enersyslab.pipes import ThermalPipe
from enersyslab.solar_control import (
    SampledSolarConfig,
    SampledSolarController,
    SampledSolarState,
    SolarObservation,
)
from enersyslab.solar_operating_point import NativeCollector, SolarCircuit
from enersyslab.solar_search import native_piped_operating_point

YAML = Path(__file__).parents[1] / "examples/dynamic_solar/reference.yaml"


def test_configuration_validation():
    r = load_reference(YAML)
    with pytest.raises(ValidationError):
        type(r).model_validate({**r.model_dump(), "extra": True})
    with pytest.raises(ValueError):
        replace(r.controls, minimum_flow_kg_per_s=0)
    with pytest.raises(ValueError):
        DynamicPipe(0, 1)
    with pytest.raises(ValueError):
        DynamicCollector(100, 1.1, 3, 0.01, 100)


@pytest.mark.parametrize(
    "strategy", ["feedforward", "pi", "feedforward_pi", "differential"]
)
def test_controller_purity_bounds_hysteresis_and_antiwindup(strategy):
    controller = SampledSolarController(SampledSolarConfig(strategy=strategy))
    state = SampledSolarState()
    observation = SolarObservation(800, 1e9, 313, 390, 343)
    candidate = controller.decide(observation, state, 75)
    assert state == SampledSolarState()
    assert candidate == controller.decide(observation, state, 75)
    for _ in range(500):
        candidate = controller.decide(observation, candidate, 75)
        assert 0.01 <= candidate.mass_flow_kg_per_s <= 2
        assert abs(candidate.integral_kg_per_s) < 3
    assert (
        controller.decide(
            replace(observation, irradiance_w_per_m2=120), state, 75
        ).mode
        == "OFF"
    )
    assert (
        controller.decide(
            replace(observation, irradiance_w_per_m2=120), candidate, 75
        ).mode
        != "OFF"
    )
    assert (
        controller.decide(
            replace(observation, irradiance_w_per_m2=0), candidate, 75
        )
        == SampledSolarState()
    )
    assert (
        controller.decide(
            replace(observation, permitted=False), candidate, 75
        ).mode
        == "WARMUP"
    )


@pytest.mark.parametrize("flow", [0, 0.01, 2])
def test_dynamic_pipe_conservation_and_standstill(flow):
    pipe = DynamicPipe(0.1, 20, 3)
    temperatures = np.array([330.0, 320.0, 310.0])
    derivative, loss = pipe.derivative(temperatures, 340, 293, flow, 4180)
    assert sum(derivative) * pipe.capacity_per_cell(4180) == pytest.approx(
        flow * 4180 * (340 - temperatures[-1]) - loss, abs=1e-8
    )
    if flow == 0:
        assert all(derivative < 0)


@pytest.mark.parametrize("mass", [0, 0.01, 2])
@pytest.mark.parametrize("mode", ["OFF", "WARMUP", "DELIVERY"])
@pytest.mark.parametrize("supply", [330, 350])
def test_dynamic_bypass_and_delivery_energy(mass, mode, supply):
    _, model = load_reference(YAML).models()
    i = synthetic_provider(8000)
    temperatures = np.linspace(313, supply, len(model.capacities))
    for allowed in (False, True):
        derivative, powers = model.evaluate(
            temperatures,
            i,
            SampledSolarState(mode, 0, mass),
            permitted=allowed,
        )
        absorbed, loss, pipe, delivered, bypass, extracted = powers
        assert model.capacities @ derivative == pytest.approx(
            absorbed - loss - pipe - delivered, abs=1e-7
        )
        if (
            supply < i.required_temperature_k
            or not allowed
            or mode != ("DELIVERY")
        ):
            assert delivered == 0
        assert bypass == (pipe if mass > 0 and not delivered else 0)


@pytest.mark.parametrize("variant", list("ABCD"))
def test_native_energy_replay_rejection_and_events(variant):
    r = load_reference(YAML)
    run = build_comparison(
        variant,
        *r.models(),
        synthetic_provider,
        period_s=75,
        max_dt_s=150,
        receiver_capacity_j_per_k=2 * 1000 * 4180,
    )
    run.simulation.run(7500, reset=True)
    result = summarize(run)
    assert abs(result["balance_residual_j"]) < result["balance_tolerance_j"]
    assert result["incident_j"] == pytest.approx(
        100 * (3600 * 300 + 300 * 800), abs=1e-5
    )
    if variant in "CD":
        assert run.control.calls == 101
        assert len(run.control.transitions) == 101
        assert [round(t) for t, _ in run.control.transitions] == list(
            range(0, 7501, 75)
        )
        for accepted, before, after in run.simulation.attempts:
            if not accepted:
                assert before == after
        if variant == "D":
            assert result["rejected_steps"] > 0
    before = run.control.committed_state
    for _ in range(5):
        run.simulation._update(run.simulation.time)
    assert before == run.control.committed_state
    times, data = run.scope.read()
    run.simulation.run(7500, reset=True)
    np.testing.assert_array_equal(run.scope.read()[0], times)
    np.testing.assert_array_equal(run.scope.read()[1], data)
    assert run.control.pending is None


@pytest.mark.parametrize("length,loss", [(0, 0), (20, 0.3), (200, 2)])
@pytest.mark.parametrize("irradiance", [0, 200, 800])
@pytest.mark.parametrize(
    "returned,required", [(313, 333), (313, 343), (293, 320)]
)
def test_certified_quadratic_matches_general_search(
    length, loss, irradiance, returned, required
):
    r = load_reference(YAML)
    circuit, _ = r.models()
    pipe = ThermalPipe(length, loss, 293.15)
    circuit = replace(circuit, supply_pipe=pipe, return_pipe=pipe)
    i = replace(
        synthetic_provider(8000),
        irradiance_w_per_m2=irradiance,
        return_temperature_k=returned + 0.15,
        required_temperature_k=required + 0.15,
    )
    fast, general = native_piped_operating_point(circuit, i), circuit.solve(i)
    assert fast.feasible == general.feasible
    if fast.feasible:
        assert fast.mass_flow_kg_per_s == pytest.approx(
            general.mass_flow_kg_per_s, abs=2e-8
        )
        assert fast.delivered_temperature_k >= i.required_temperature_k
        assert fast.delivered_power_w == pytest.approx(
            fast.collector_power_w
            - fast.supply_pipe_loss_w
            - fast.return_pipe_loss_w,
            abs=1e-7,
        )


def test_certified_linear_and_quadratic_recover_interior_region():
    r = load_reference(YAML)
    quadratic, _ = r.models()
    linear = SolarCircuit(
        NativeCollector(
            dict(
                aperture_area_m2=100,
                optical_efficiency=0.8,
                loss_w_per_m2_k=3,
            )
        ),
        ThermalPipe(200, 2, 293.15),
        None,
    )
    quadratic = replace(
        quadratic,
        supply_pipe=ThermalPipe(200, 2, 293.15),
        return_pipe=ThermalPipe(200, 2, 293.15),
    )
    i = replace(
        synthetic_provider(8000),
        required_temperature_k=333.15,
        maximum_temperature_k=373.15,
    )
    for circuit in (linear, quadratic):
        fast = native_piped_operating_point(circuit, i)
        general = circuit.solve(i)
        assert fast.feasible
        assert fast.mass_flow_kg_per_s == pytest.approx(
            general.mass_flow_kg_per_s, abs=2e-8
        )
        assert fast.diagnostics.search_scope.startswith("proved_")


def test_uncertified_native_ambient_retains_general_fallback():
    c, _ = load_reference(YAML).models()
    i = replace(synthetic_provider(8000), ambient_temperature_k=300)
    assert native_piped_operating_point(c, i) == c.solve(i)
