"""Capped storage admission, physical limits and accepted solar diagnostics."""

from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

from enersyslab.config import Controls, SolarRoutingControl
from enersyslab.models import collector_outlet
from enersyslab.modular_results import solar_operating_summary
from enersyslab.solar_routing import route_piped_field


def fixture(*, limit=359.15, loss=0.3):
    control = SolarRoutingControl(
        charge_difference_k=2,
        startup_difference_k=1,
        charge_target_limit_temperature_k=limit,
        maximum_charge_temperature_k=363.15,
        maximum_storage_temperature_k=363.15,
        field_flows={
            "new": {
                "minimum_mass_flow_kg_per_s": 1,
                "maximum_mass_flow_kg_per_s": 30,
            }
        },
    )
    components = {
        "collectors": SimpleNamespace(
            parameters={
                "reference_area_m2": 3020,
                "reference_area_basis": "gross",
                "eta_0": 0.745,
                "a1_w_per_m2_k": 2.067,
                "a2_w_per_m2_k2": 0.009,
            }
        ),
        "solar_pump": SimpleNamespace(parameters={"mass_flow_kg_per_s": 30}),
    }
    for name in ("solar_supply_pipe", "solar_return_pipe"):
        components[name] = SimpleNamespace(
            parameters={
                "length_m": 400,
                "linear_loss_w_per_m_k": loss,
                "ambient_temperature_k": 283.15,
            }
        )
    plant = SimpleNamespace(
        components=components, prefer_direct_solar=True, numerical_work={}
    )
    return plant, control


def route(
    plant,
    control,
    *,
    top=361.15,
    bottom=313.15,
    poa=800,
    demand=0,
    running=None,
    enabled=True,
):
    return route_piped_field(
        plant,
        control,
        poa,
        293.15,
        318.15,
        bottom,
        top,
        333.15,
        demand,
        4180,
        running or {},
        charge_enabled=enabled,
    )


@pytest.mark.parametrize(
    "limit,top,expected",
    [
        (90, 40, 42),
        (90, 60, 62),
        (90, 75, 77),
        (90, 85, 87),
        (90, 88, 90),
        (90, 89, 90),
        (90, 90, 90),
        (86, 80, 82),
        (86, 85, 86),
        (86, 88, 86),
        (86, 90, 86),
    ],
)
def test_charge_target_equations(limit, top, expected):
    _, c = fixture(limit=limit + 273.15)
    assert c.charge_target(top + 273.15, True) == pytest.approx(
        expected + 273.15
    )
    assert c.charge_target(top + 273.15, False) == pytest.approx(
        min(top + 3, limit) + 273.15
    )


def test_display_units_and_invalid_limits():
    c = Controls.model_validate(
        {
            "schema_version": "0.2",
            "routing": {"charge_target_limit_temperature_deg_c": 86},
            "controllers": {
                "solar": {
                    "model": "solar_proportional",
                    "actuator": "collectors",
                    "maximum_temperature_deg_c": 90,
                    "proportional_band_k": 2,
                }
            },
        }
    )
    assert c.routing.charge_target_limit_temperature_k == 359.15
    for value in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            SolarRoutingControl(charge_target_limit_temperature_k=value)


@pytest.mark.parametrize("top", [361.15, 363.15])
def test_positive_charge_below_hot_top_and_conservation(top):
    p, c = fixture()
    r = route(p, c, top=top)
    assert r["new_charge"] > 0
    assert (
        r["new_charge_target_temperature_k"]
        <= r["new_charge_actual_temperature_k"]
        < top
    )
    assert r["new_charge_top_difference_k"] < 0
    assert r["new_charge"] == pytest.approx(
        r["new_charge_mass_flow_kg_per_s"]
        * 4180
        * (r["new_outlet_temperature_k"] - 313.15)
    )
    assert r["new_collector"] == pytest.approx(
        r["new_charge"]
        + r["solar_supply_pipe_loss"]
        + r["solar_return_pipe_loss"]
    )
    assert 1 <= r["new_mass_flow_kg_per_s"] <= 30


def test_negative_charge_and_unreachable_pipe_target_are_rejected():
    p, c = fixture()
    r = route(p, c, bottom=363.15, top=363.15, poa=2000)
    assert r["new_charge"] == r["new_mass_flow_kg_per_s"] == 0
    p, c = fixture(limit=363.15)
    r = route(p, c, top=361.15, poa=2000)
    assert (
        r["new_charge"] == 0
    )  # 90 C collector cannot deliver 90 C after pipe losses.
    assert r["new_temperature_unreachable"] == 1
    assert r["new_thermal_curtailment_power_w"] == 0
    p, c = fixture(limit=363.15, loss=0)
    assert route(p, c, top=361.15, poa=2000)["new_charge"] > 0


def test_weak_sun_minimum_flow_and_startup_hysteresis():
    p, c = fixture(limit=None, loss=0)
    # Set irradiance analytically to hit an operating point at minimum flow.
    inlet, required, ambient = 313.15, 325.15, 293.15
    mean_lift = (inlet + required) / 2 - ambient
    poa = (
        4180 * (required - inlet) / 3020
        + 2.067 * mean_lift
        + 0.009 * mean_lift**2
    ) / 0.745
    stopped = route(p, c, top=323.15, poa=poa + 1e-8)
    active = route(
        p, c, top=323.15, poa=poa + 1e-8, running={"new_charge": True}
    )
    assert stopped["new_mass_flow_kg_per_s"] == 0
    assert active["new_mass_flow_kg_per_s"] == pytest.approx(1, abs=1e-7)
    assert (
        route(p, c, top=323.15, poa=poa - 1, running={"new_charge": True})[
            "new_charge"
        ]
        == 0
    )


def test_maximum_flow_precedes_thermal_curtailment_and_closes_energy():
    p, c = fixture()
    r = route(p, c, top=323.15, poa=4000)
    assert r["new_mass_flow_kg_per_s"] == 30
    assert (
        r["new_mass_flow_limited"] == r["new_thermal_curtailment_active"] == 1
    )
    assert r["solar_supply_pipe_inlet_temperature_k"] == 363.15
    assert r["new_collector_outlet_temperature_k"] == 363.15
    assert r["new_unbounded_outlet_temperature_k"] > 363.15
    assert r["new_charge_actual_temperature_k"] <= 363.15
    _, potential = collector_outlet(
        p.components["collectors"].parameters,
        4000,
        r["solar_return_pipe_outlet_temperature_k"],
        293.15,
        30,
        4180,
    )
    assert potential == pytest.approx(
        r["new_collector"] + r["new_thermal_curtailment_power_w"]
    )


def test_separate_storage_inlet_limit_and_network_priority():
    p, c = fixture()
    c.maximum_charge_temperature_k = 350.15
    assert route(p, c, top=323.15, poa=4000)[
        "new_charge_actual_temperature_k"
    ] == pytest.approx(350.15)
    # A capped 50 C storage request preserves the network requirement.
    c.charge_target_limit_temperature_k = 323.15
    r = route(p, c, top=333.15, poa=800, demand=100000)
    assert r["new_direct"] == pytest.approx(100000)
    assert r["new_charge"] > 0
    assert r["new_outlet_temperature_k"] >= 336.15
    assert r["new_direct"] + r["new_charge"] == pytest.approx(
        r["new_collector"]
        - r["solar_supply_pipe_loss"]
        - r["solar_return_pipe_loss"]
    )


def test_no_sink_is_distinct_from_temperature_failure_and_thermal_loss():
    p, c = fixture()
    r = route(p, c, poa=2000, enabled=False)
    assert r["new_no_heat_sink"] == 1
    assert r["new_temperature_unreachable"] == r["new_curtailed"] == 0
    r = route(p, c, poa=10)
    assert r["new_temperature_unreachable"] == 1
    assert r["new_thermal_curtailment_power_w"] == 0


def test_duration_weighted_metrics_and_pump_starts():
    rows = [
        dict(
            dt_s=dt,
            routing=dict(
                new_mass_flow_kg_per_s=flow,
                new_mass_flow_limited=float(flow == 30),
                new_thermal_curtailment_active=float(flow == 30),
                new_thermal_curtailment_power_w=1e6 if flow == 30 else 0,
            ),
        )
        for dt, flow in [(1, 0), (98, 1), (1, 30), (1, 0), (1, 1)]
    ]
    s = solar_operating_summary(rows)
    assert s["pump_starts"] == 2
    assert s["operating_p95_mass_flow_kg_per_s"] == 1
    assert s["operating_p99_mass_flow_kg_per_s"] == 1
    assert s["maximum_mass_flow_kg_per_s"] == 30
    assert s["thermal_curtailed_energy_mwh"] == pytest.approx(1 / 3600)


def test_uncapped_legacy_target_and_flow_are_reproduced():
    p, c = fixture(limit=None)
    assert c.charge_target(361.15, False) == 364.15
    assert route(p, c)["new_charge"] == 0
    c.charge_target_limit_temperature_k = 1000
    a = route(p, c, top=323.15)
    c.charge_target_limit_temperature_k = None
    b = route(p, c, top=323.15)
    assert a == b


def test_storage_model_below_top_charge_rollback_and_restart(tmp_path):
    from enersyslab.modular_config import ModularConfiguration
    from enersyslab.modular_runtime import build_modular
    from tests.test_modular_performance import configuration

    data = configuration("explicit").model_dump()
    data["controls"]["assemblies"]["thermal"]["routing"].update(
        charge_difference_k=2,
        startup_difference_k=1,
        charge_target_limit_temperature_k=359.15,
        maximum_storage_temperature_k=363.15,
        maximum_charge_temperature_k=363.15,
    )
    layers = data["plant"]["components"]["ptes"]["parameters"]["layers"]
    data["scenario"]["initial_state"]["ptes"]["temperatures_k"] = np.linspace(
        361.15, 313.15, layers
    ).tolist()
    data["scenario"]["inputs"]["thermal"][0].update(
        irradiance_w_per_m2=800, heat_demand_w=0
    )
    config = ModularConfiguration.model_validate(data)
    runtime = build_modular(config)
    block = runtime.assemblies["thermal"].view.coordinator
    block.buffer(75)
    before = block.external.fingerprint()
    block.step(75, 75)
    assert block.external.fingerprint() == before
    assert block.rows == []
    block.discard_pending()
    assert block.external.fingerprint() == before
    first = runtime.run()
    rows = block.rows.copy()
    assert any(r["routing"]["new_charge"] > 0 for r in rows)
    assert all(
        r["routing"]["new_charge_outlet_temperature_k"] < 361.15 for r in rows
    )
    assert first["passed"]
    profiles = [r["storages"]["ptes"]["temperatures_k"] for r in rows]
    assert profiles[-1][0] < 361.15  # Existing TES physics cools the top.
    runtime.run()
    for a, b in zip(rows, block.rows, strict=True):
        np.testing.assert_array_equal(
            a["storages"]["ptes"]["temperatures_k"],
            b["storages"]["ptes"]["temperatures_k"],
        )
    runtime.export(tmp_path / "run")
    import json

    import yaml
    from pathsim.blocks import ODE

    from enersyslab.modular_config import load_modular

    summary = json.loads((tmp_path / "run/routing_summary.json").read_text())
    assert summary["solar_operation"]["pump_starts"] == 1
    from enersyslab.results import channel_metadata
    from enersyslab.units import quantity

    assert channel_metadata("charge_top_difference_k")["unit"] == "K"
    assert quantity("charge_top_difference_k")[1] is None
    assert channel_metadata("thermal_curtailment_active")["kind"] == "discrete"
    entry = dict(
        modular_version="plant-1",
        plant="plant.yaml",
        controls="controls.yaml",
        scenario=data["scenario"],
    )
    for name in ("plant", "controls"):
        (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(data[name]))
    (tmp_path / "scenario.yaml").write_text(yaml.safe_dump(entry))
    restarted = load_modular(
        tmp_path / "scenario.yaml", initial_state_from=tmp_path / "run"
    )
    assert (
        restarted.controls.assemblies[
            "thermal"
        ].routing.charge_target_limit_temperature_k
        == 359.15
    )
    assert build_modular(restarted).run()["passed"]
    runtime.simulation.add_block(ODE(lambda x, u, t: -x / 100, 1))
    assert runtime.run()["passed"]
    rejected = [a for a in runtime.simulation.attempts if not a[0]]
    assert rejected
    assert all(before == after for _, before, after in rejected)


def test_capped_lossy_branch_finds_largest_interior_operating_point():
    from scipy.optimize import brentq

    from enersyslab.solar_routing import piped_operating_point

    p, c = fixture(loss=1)
    from tests.test_solar_operating_point import QUADRATIC

    p.components["collectors"].parameters = dict(QUADRATIC)
    for name in ("solar_supply_pipe", "solar_return_pipe"):
        p.components[name].parameters["ambient_temperature_k"] = 293
    c.maximum_temperature_k = 373
    limits = c.field_flows["new"]
    limits.minimum_mass_flow_kg_per_s = 0.01
    limits.maximum_mass_flow_kg_per_s = 2
    point = piped_operating_point(p, c, 800, 293, 313, 333, 4180, 2, limits)
    assert 0.01 < point[0] < 2
    # An independent residual on the unbounded branch identifies the larger
    # root; the capped, low-flow endpoint itself cannot reach admission.
    pipe = p.components["solar_supply_pipe"].parameters
    from enersyslab.pipes import thermal_pipe

    supply = thermal_pipe(**pipe)
    back = thermal_pipe(**p.components["solar_return_pipe"].parameters)

    def delivered(mass):
        inlet = back.evaluate(313, mass, 4180)[0]
        outlet = collector_outlet(
            p.components["collectors"].parameters, 800, inlet, 293, mass, 4180
        )[0]
        return supply.evaluate(min(373, outlet), mass, 4180)[0]

    assert delivered(0.01) < 333
    assert delivered(2) < 333
    expected = brentq(lambda mass: delivered(mass) - 333, 0.15, 2)
    assert point[0] == pytest.approx(expected, abs=1e-8)
    assert point[1] >= 333


def test_c5c_configuration_preserves_c4_and_checks_pump_capacity():
    from pathlib import Path

    from enersyslab.modular_config import ModularConfiguration, load_modular

    PROJECT = Path(__file__).parents[1] / "projects/schloss_tempelhof"

    c4 = load_modular(PROJECT / "scenarios/solar_70_reference.yaml")
    c5 = load_modular(PROJECT / "scenarios/solar_70_c5c.yaml")
    assert c4.scenario == c5.scenario
    assert c5.scenario.max_dt_s == 300
    a, b = c4.plant.model_dump(), c5.plant.model_dump()
    b["components"]["solar_pump"]["parameters"]["mass_flow_kg_per_s"] = 15
    assert (
        b["components"]["buffer_charge_pump"]["parameters"][
            "mass_flow_kg_per_s"
        ]
        == 4.0
    )
    b["components"]["buffer_charge_pump"] = a["components"][
        "buffer_charge_pump"
    ]
    assert a == b
    bad = c5.model_dump()
    bad["plant"]["components"]["solar_pump"]["parameters"][
        "mass_flow_kg_per_s"
    ] = 15
    with pytest.raises(ValueError, match="exceeds design flow"):
        ModularConfiguration.model_validate(bad)
    bad = c5.model_dump()
    bad["scenario"]["initial_state"]["ptes"]["temperatures_k"][0] = 364
    with pytest.raises(ValueError, match="exceeds maximum temperature"):
        ModularConfiguration.model_validate(bad)


def test_capped_startup_plateau_has_smaller_effective_hysteresis():
    p, c = fixture(loss=0)

    def irradiation_for(outlet):
        mean_lift = (313.15 + outlet) / 2 - 293.15
        return (
            4180 * (outlet - 313.15) / 3020
            + 2.067 * mean_lift
            + 0.009 * mean_lift**2
        ) / 0.745

    def modes(top):
        running = False
        result = []
        for outlet in (359.25, 359.05, 359.25, 359.05):
            r = route(
                p,
                c,
                top=top,
                poa=irradiation_for(outlet),
                running={"new_charge": running},
            )
            running = r["new_charge"] > 0
            result.append(running)
        return result

    # At top=85 C both requests are capped to 86 C: perturbations cause
    # two starts in four samples. Below the cap the 1 K reserve retains flow.
    assert modes(358.15) == [True, False, True, False]
    assert modes(355.15) == [True, True, True, True]


def test_request_equal_to_inlet_limit_uses_largest_plateau_flow():
    p, c = fixture(loss=0)
    c.maximum_charge_temperature_k = c.charge_target_limit_temperature_k
    r = route(p, c, top=358.15)
    assert r["new_mass_flow_kg_per_s"] > 1
    assert r["new_charge_actual_temperature_k"] == pytest.approx(359.15)
    mass = r["new_mass_flow_kg_per_s"]
    outlet = collector_outlet(
        p.components["collectors"].parameters,
        800,
        313.15,
        293.15,
        mass * 1.001,
        4180,
    )[0]
    assert outlet < 359.15


def test_consolidated_c5_combines_perez_and_capped_strategy():
    from pathlib import Path

    from enersyslab.modular_config import load_modular

    project = Path(__file__).parents[1] / "projects/schloss_tempelhof"
    c4 = load_modular(project / "scenarios/solar_70_reference.yaml")
    c5c = load_modular(project / "scenarios/solar_70_c5c.yaml")
    c5 = load_modular(project / "scenarios/solar_70_c5.yaml")
    assert c5.plant == c5c.plant
    assert c5.controls == c5c.controls
    candidate, baseline = c5.scenario.model_dump(), c4.scenario.model_dump()
    solar = candidate["sources"]["thermal"]["solar_csv"]
    assert solar.endswith("/c5b/perez.csv")
    candidate["sources"]["thermal"]["solar_csv"] = baseline["sources"][
        "thermal"
    ]["solar_csv"]
    # Diagnostic references and presentation selection do not alter physics.
    diagnostics = candidate.pop("thermal_diagnostics")
    assert diagnostics["buffer"]["network_component"] == "consumers"
    assert candidate.pop("thermal_metric_display")["ptes"]
    assert candidate == baseline
