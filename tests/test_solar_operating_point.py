"""Physical, numerical and transactional checks of the isolated prototype."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from enersyslab import solar_operating_point as solar
from enersyslab.pipes import ThermalPipe
from enersyslab.solar_routing import PIPE_NAMES, piped_operating_point

LINEAR = {
    "aperture_area_m2": 100,
    "optical_efficiency": 0.8,
    "loss_w_per_m2_k": 3,
}
QUADRATIC = {
    "reference_area_m2": 100,
    "reference_area_basis": "aperture",
    "eta_0": 0.8,
    "a1_w_per_m2_k": 3,
    "a2_w_per_m2_k2": 0.01,
}


def inputs(**kwargs):
    return replace(
        solar.OperatingInputs(800, 293, 313, 343, 0.01, 2, 373), **kwargs
    )


def reference(circuit, i):
    """Existing production path, using synthetic component boundaries only."""
    plant = SimpleNamespace(
        components={
            "collectors": SimpleNamespace(
                parameters=circuit.collector.parameters
            ),
            **{
                name: SimpleNamespace(
                    parameters=vars(pipe or ThermalPipe(0, 0, 293))
                )
                for name, pipe in zip(
                    PIPE_NAMES,
                    (circuit.supply_pipe, circuit.return_pipe),
                    strict=True,
                )
            },
        }
    )
    return piped_operating_point(
        plant,
        SimpleNamespace(maximum_temperature_k=i.maximum_temperature_k),
        i.irradiance_w_per_m2,
        i.ambient_temperature_k,
        i.return_temperature_k,
        i.required_temperature_k,
        i.specific_heat_j_per_kg_k,
        i.maximum_mass_flow_kg_per_s,
        i,
    )


def assert_physics(p, i):
    if not p.feasible:
        assert p.mass_flow_kg_per_s == p.delivered_power_w == 0
        assert p.delivered_temperature_k is None
        return
    mass_cp = p.mass_flow_kg_per_s * i.specific_heat_j_per_kg_k
    assert i.minimum_mass_flow_kg_per_s <= p.mass_flow_kg_per_s
    assert p.mass_flow_kg_per_s <= i.maximum_mass_flow_kg_per_s
    assert p.delivered_temperature_k >= i.required_temperature_k
    assert p.collector_outlet_temperature_k <= i.maximum_temperature_k
    assert p.collector_power_w == pytest.approx(
        mass_cp
        * (p.collector_outlet_temperature_k - p.collector_inlet_temperature_k),
        rel=1e-12,
        abs=1e-8,
    )
    assert p.delivered_power_w == pytest.approx(
        mass_cp * (p.delivered_temperature_k - i.return_temperature_k),
        rel=1e-12,
        abs=1e-8,
    )
    assert p.delivered_power_w == pytest.approx(
        p.collector_power_w - p.return_pipe_loss_w - p.supply_pipe_loss_w,
        rel=1e-12,
        abs=1e-8,
    )


@pytest.mark.parametrize("parameters", [LINEAR, QUADRATIC])
@pytest.mark.parametrize("irradiance", [0, 200, 800])
@pytest.mark.parametrize(
    "ambient,returned", [(273, 303), (303, 333), (313, 293)]
)
@pytest.mark.parametrize("length,loss", [(0, 0), (20, 0.3), (200, 2)])
def test_production_comparison(
    parameters, irradiance, ambient, returned, length, loss
):
    circuit = solar.SolarCircuit(
        solar.NativeCollector(parameters),
        ThermalPipe(length, loss, 293),
        ThermalPipe(length, loss, 293),
    )
    i = inputs(
        irradiance_w_per_m2=irradiance,
        ambient_temperature_k=ambient,
        return_temperature_k=returned,
    )
    p = circuit.solve(i)
    old = reference(circuit, i)
    assert_physics(p, i)
    if old[0]:
        assert p.feasible
        assert p.mass_flow_kg_per_s == pytest.approx(old[0], rel=0, abs=2e-8)
        assert p.delivered_power_w == pytest.approx(old[2], rel=0, abs=0.005)
    # Interior recovery is intentional; the explicit case is tested below.
    elif p.feasible:
        assert p.diagnostics.search_scope == "sampled_regions"
    assert p == circuit.solve(i)


@pytest.mark.parametrize("parameters", [LINEAR, QUADRATIC])
@pytest.mark.parametrize("area_scale", [0.1, 1, 10])
def test_unpiped_analytical_solution(parameters, area_scale):
    parameters = dict(parameters)
    area = (
        "aperture_area_m2"
        if "eta_0" not in parameters
        else "reference_area_m2"
    )
    parameters[area] *= area_scale
    circuit = solar.SolarCircuit(solar.NativeCollector(parameters))
    i = inputs(maximum_mass_flow_kg_per_s=20)
    p = circuit.solve(i)
    assert p.feasible
    assert p.diagnostics.method == "analytical"
    assert_physics(p, i)
    _, power = circuit.collector.evaluate(
        i.irradiance_w_per_m2,
        i.return_temperature_k,
        i.ambient_temperature_k,
        p.mass_flow_kg_per_s,
        i.specific_heat_j_per_kg_k,
    )
    assert p.collector_power_w == pytest.approx(power, rel=1e-12, abs=1e-8)


def test_both_endpoints_fail_but_interior_is_feasible():
    circuit = solar.SolarCircuit(
        solar.NativeCollector(QUADRATIC),
        ThermalPipe(200, 2, 293),
        ThermalPipe(200, 2, 293),
    )
    i = inputs(required_temperature_k=333)
    assert reference(circuit, i)[0] == 0
    assert (
        reference(circuit, replace(i, maximum_mass_flow_kg_per_s=0.01))[0] == 0
    )
    p = circuit.solve(i)
    assert p.feasible
    assert p.diagnostics.feasible_regions == 1
    assert_physics(p, i)
    above = circuit.solve(
        replace(i, minimum_mass_flow_kg_per_s=(p.mass_flow_kg_per_s * 1.00001))
    )
    assert not above.feasible


def test_maximum_clipping_is_accounted_as_curtailment():
    circuit = solar.SolarCircuit(solar.NativeCollector(LINEAR))
    i = inputs(maximum_mass_flow_kg_per_s=0.1, maximum_temperature_k=353)
    p = circuit.solve(i)
    assert p.curtailed_power_w > 0
    assert p.collector_outlet_temperature_k == 353
    assert_physics(p, i)
    assert not circuit.solve(replace(i, required_temperature_k=354)).feasible


def test_no_active_cooling_when_inlet_exceeds_limit():
    p = solar.SolarCircuit(solar.NativeCollector(LINEAR)).solve(
        inputs(return_temperature_k=380, maximum_temperature_k=373)
    )
    assert not p.feasible


def test_minimum_and_fixed_flow_constraints():
    circuit = solar.SolarCircuit(solar.NativeCollector(LINEAR))
    assert not circuit.solve(inputs(minimum_mass_flow_kg_per_s=2)).feasible
    p = circuit.solve(
        inputs(required_temperature_k=314, minimum_mass_flow_kg_per_s=2)
    )
    assert p.feasible and p.mass_flow_kg_per_s == 2


class Islands:
    """Manufactured collector contract; not claimed as native physics."""

    def evaluate(self, irradiance, inlet_k, ambient_k, mass_flow, cp):
        # Two separated smooth heating lobes; no global monotonicity.
        lift = max(
            0,
            40 - 1000 * (mass_flow - 0.4) ** 2,
            40 - 1000 * (mass_flow - 1.5) ** 2,
        )
        return inlet_k + lift, mass_flow * cp * lift


def test_multiple_resolved_regions_choose_highest():
    p = solar.SolarCircuit(Islands()).solve(inputs())
    assert p.feasible and p.mass_flow_kg_per_s == pytest.approx(1.6)
    assert p.diagnostics.feasible_regions == 2


class Discontinuous:
    def evaluate(self, irradiance, inlet_k, ambient_k, mass_flow, cp):
        lift = 40 if mass_flow < 1 else 10
        return inlet_k + lift, mass_flow * cp * lift


def test_discontinuous_root_convergence_is_not_temperature_equality():
    p = solar.SolarCircuit(Discontinuous()).solve(inputs())
    assert p.feasible and p.mass_flow_kg_per_s < 1
    assert p.diagnostics.temperature_residual_k > 9


def test_brent_failure_uses_library_bisection(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("forced solver failure")

    monkeypatch.setattr(solar, "brentq", fail)
    p = solar.SolarCircuit(Islands()).solve(inputs())
    assert p.feasible and p.diagnostics.fallbacks == 1
    assert p.diagnostics.method == "scan+bisect"


def test_exhausted_solver_returns_checked_sample():
    p = solar.SolarCircuit(Islands()).solve(
        inputs(), solar.SolverOptions(maximum_iterations=1)
    )
    assert p.feasible
    assert p.limiting_constraint == "sampled_feasible_fallback"
    assert p.diagnostics.root_converged is False


def test_transactional_hysteresis_receiver_change_and_reset():
    circuit = solar.SolarCircuit(solar.NativeCollector(LINEAR))
    controller = solar.LocalSolarController()
    initial = solar.ControllerState()
    i = inputs(minimum_mass_flow_kg_per_s=0.1)
    start = controller.decide(circuit, i, initial)
    assert start.next_state.running
    assert controller.decide(circuit, i, initial) == start
    assert not initial.running  # Discard does nothing.
    committed = start.next_state  # Explicit caller-owned acceptance.
    # At minimum flow, adjust sun to attain only 31 K lift, below startup.
    weak = replace(i, irradiance_w_per_m2=(0.1 * 4180 * 31 / 100 + 60) / 0.8)
    assert not controller.decide(circuit, weak, initial).next_state.running
    assert controller.decide(circuit, weak, committed).next_state.running
    changed = replace(i, required_temperature_k=400)
    assert not controller.decide(
        circuit, changed, committed
    ).next_state.running
    blocked = controller.decide(circuit, i, committed, permitted=False)
    assert blocked.operating_point is None and not blocked.next_state.running
    reset = solar.ControllerState()
    assert controller.decide(circuit, i, reset) == start


@pytest.mark.parametrize(
    "field,value",
    [
        ("minimum_mass_flow_kg_per_s", 0),
        ("irradiance_w_per_m2", -1),
        ("ambient_temperature_k", float("nan")),
        ("maximum_mass_flow_kg_per_s", 0.001),
    ],
)
def test_invalid_inputs(field, value):
    with pytest.raises(ValueError):
        inputs(**{field: value})


def test_immutable_configuration_snapshot():
    params = dict(LINEAR)
    collector = solar.NativeCollector(params)
    params["aperture_area_m2"] = 1
    assert collector.parameters["aperture_area_m2"] == 100
    with pytest.raises(TypeError):
        collector.parameters["aperture_area_m2"] = 1


@pytest.mark.parametrize(
    "options",
    [
        {"scan_points": 2},
        {"scan_points": 3.5},
        {"maximum_iterations": 0},
        {"flow_relative_tolerance": 1e-20},
        {"temperature_reserve_k": float("inf")},
        {"flow_absolute_tolerance_kg_per_s": -1},
    ],
)
def test_invalid_solver_options(options):
    with pytest.raises(ValueError):
        solar.SolverOptions(**options)


@pytest.mark.parametrize(
    "startup,shutdown", [(1, 2), (-1, 0), (float("nan"), 0)]
)
def test_invalid_controller_configuration(startup, shutdown):
    with pytest.raises(ValueError):
        solar.LocalControllerConfig(startup, shutdown)


def test_signed_pipe_gains_and_single_pipe():
    i = inputs(return_temperature_k=293, ambient_temperature_k=303)
    for supply, back in [
        (None, ThermalPipe(20, 1, 303)),
        (ThermalPipe(20, 1, 303), None),
    ]:
        p = solar.SolarCircuit(
            solar.NativeCollector(QUADRATIC), supply, back
        ).solve(i)
        assert p.feasible
        assert_physics(p, i)
        if back:
            assert p.return_pipe_loss_w < 0


def test_incidence_modifier_uses_native_physics():
    from enersyslab.solar import PlaneIrradiance

    p = {**QUADRATIC, "iam_b0": 0.1}
    circuit = solar.SolarCircuit(solar.NativeCollector(p))
    i = inputs(irradiance_w_per_m2=PlaneIrradiance(700, 100, 60))
    result = circuit.solve(i)
    assert result.feasible
    assert_physics(result, i)
    old = reference(circuit, i)
    assert result.mass_flow_kg_per_s == pytest.approx(old[0], rel=0, abs=1e-9)


@pytest.mark.parametrize(
    "lift,running,expected",
    [
        (32, False, True),
        (31.999, False, False),
        (30, True, True),
        (29.999, True, False),
    ],
)
def test_exact_startup_shutdown_thresholds(lift, running, expected):
    class PrescribedLift:
        def evaluate(self, irradiance, inlet_k, ambient_k, mass_flow, cp):
            return inlet_k + lift, mass_flow * cp * lift

    circuit = solar.SolarCircuit(PrescribedLift())
    decision = solar.LocalSolarController().decide(
        circuit,
        inputs(minimum_mass_flow_kg_per_s=2),
        solar.ControllerState(running),
    )
    assert decision.next_state.running == expected


@pytest.mark.parametrize(
    "raw,power",
    [(float("nan"), 100), (330, -10), (330, float("inf")), (330, 1)],
)
def test_invalid_collector_contract_fails_explicitly(raw, power):
    class Invalid:
        def evaluate(self, *args):
            return raw, power

    with pytest.raises(ValueError, match="collector response"):
        solar.SolarCircuit(Invalid()).solve(inputs())


def test_executable_examples_and_coupled_interval():
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for name in ("reference", "coupled_interval"):
        path = root / "examples" / "solar_controller" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        # Dataclasses resolve annotations through the module registry.
        import sys

        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
            module.main()
            if name == "coupled_interval":
                circuit = solar.SolarCircuit(
                    solar.NativeCollector(QUADRATIC),
                    ThermalPipe(20, 0.3, 293.15),
                    ThermalPipe(20, 0.3, 293.15),
                )

                def solve(i, circuit=circuit):
                    p = circuit.solve(i)
                    return (
                        p.mass_flow_kg_per_s,
                        p.delivered_temperature_k,
                        p.delivered_power_w,
                    )

                new = module.close_interval(solve)
                old = module.close_interval(
                    lambda i, circuit=circuit: reference(circuit, i)[:3]
                )
                assert new["final_temperature_k"] == pytest.approx(
                    old["final_temperature_k"], rel=0, abs=1e-10
                )
                assert abs(new["inventory_residual_j"]) < 1e-3
                assert abs(new["interface_residual_j"]) < 1e-3
                assert abs(new["closure_residual_k"]) < 1e-10
        finally:
            del sys.modules[name]


@pytest.mark.parametrize("parameters", [LINEAR, QUADRATIC])
@pytest.mark.parametrize("required,irradiance", [(343, 800), (300, 100)])
def test_diagnostic_collector_counts_match_actual_calls(
    monkeypatch,
    parameters,
    required,
    irradiance,
):
    calls = 0
    original = solar.collector_outlet

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(solar, "collector_outlet", counted)
    p = solar.SolarCircuit(solar.NativeCollector(parameters)).solve(
        inputs(
            required_temperature_k=required,
            irradiance_w_per_m2=irradiance,
        )
    )
    assert p.diagnostics.collector_evaluations == calls
