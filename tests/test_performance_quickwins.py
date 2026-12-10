"""Numerical optimization contracts and transactional candidate reuse."""

import copy
import hashlib
import json
import runpy
from pathlib import Path
from types import MethodType

import numpy as np
import pytest
import yaml

from enersyslab.config import SolverOptions, load_configuration, read_yaml
from enersyslab.pipes import thermal_pipe
from enersyslab.simulation import build_simulation
from enersyslab.substation import AggregateSubstation
from tests.test_demand_profile import write_demand
from tests.test_pellet_cascade import write_case


@pytest.mark.parametrize(
    "name",
    ["coupling_temperature_tolerance_k", "coupling_enthalpy_tolerance_w"],
)
@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_invalid_coupling_tolerances(name, value):
    with pytest.raises(ValueError):
        SolverOptions.model_validate({name: value})


def test_tolerance_defaults_and_serialization():
    options = SolverOptions()
    assert options.coupling_temperature_tolerance_k == 1e-10
    assert options.coupling_enthalpy_tolerance_w is None
    assert SolverOptions.model_validate(options.model_dump()) == options


def test_flow_cache_keys_bounds_and_equivalence():
    cached = AggregateSubstation.operating_flow
    cached.cache_clear()
    station = AggregateSubstation(10000, 303.15, 20000)
    args = (343.15, 4180, 100000, 0.5, 8.0)
    expected = cached.__wrapped__(station, *args)
    assert station.operating_flow(*args) == expected
    assert station.operating_flow(*args) == expected
    assert cached.cache_info().hits == 1
    # Every physical station parameter and operating argument is in the key.
    for i, value in enumerate(args):
        changed = list(args)
        changed[i] = value * 1.01
        assert station.operating_flow(*changed) == cached.__wrapped__(
            station, *changed
        )
    for changes in (
        {"ua_w_per_k": 9000},
        {"secondary_return_temperature_k": 310},
        {"secondary_capacity_rate_w_per_k": 18000},
    ):
        other = AggregateSubstation(**dict(vars(station), **changes))
        assert other.operating_flow(*args) == cached.__wrapped__(other, *args)
    assert cached.cache_info().misses == 9
    for demand in range(300):
        station.operating_flow(343.15, 4180, demand, 0.5, 8)
    assert cached.cache_info().currsize == 256
    cached.cache_clear()


def test_pipe_cache_is_immutable_and_keys_every_parameter():
    from dataclasses import FrozenInstanceError

    thermal_pipe.cache_clear()
    pipe = thermal_pipe(400, 0.3, 283.15)
    assert thermal_pipe(400, 0.3, 283.15) is pipe
    for args in ((401, 0.3, 283.15), (400, 0.4, 283.15), (400, 0.3, 284)):
        assert thermal_pipe(*args) is not pipe
    with pytest.raises(FrozenInstanceError):
        pipe.length_m = 1
    for length in range(150):
        thermal_pipe(length, 0.3, 283.15)
    assert thermal_pipe.cache_info().currsize == 128


def solar_case(tmp_path, *, mixed=False, warm=False):
    """Small public fixture with concurrent solar, discharge and switching."""
    path = write_case(tmp_path, max_dt=75)
    raw = read_yaml(path)
    raw["duration_s"] = 7200
    raw["initial_state"]["ptes"]["temperatures_deg_c"] = [
        75 if warm else 40
    ] * 10
    raw["initial_state"]["buffer"]["temperatures_deg_c"] = [60, 55, 50, 45, 40]
    if mixed:
        installation = read_yaml(Path(raw["plant"]))
        installation["components"]["buffer"].update(
            model="mixed_water_tank",
            parameters={"volume_m3": 15, "ua_w_per_k": 15},
        )
        local = tmp_path / "plant.yaml"
        local.write_text(yaml.safe_dump(installation))
        raw["plant"] = str(local)
        raw["initial_state"]["buffer"] = {"temperature_deg_c": 50}
    path.write_text(yaml.safe_dump(raw))
    write_demand(
        tmp_path / "demand.csv",
        [[i * 3600, 150000, 333.15, 318.15] for i in range(6)],
    )
    solar = tmp_path / "solar.csv"
    solar.write_text(
        "interval_start_s,poa_w_per_m2\n"
        + "".join(f"{i * 3600},{800 if i == 0 else 0}\n" for i in range(6))
    )
    metadata_path = tmp_path / "solar.metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["solar_sha256"] = hashlib.sha256(solar.read_bytes()).hexdigest()
    metadata_path.write_text(json.dumps(metadata))
    return path


@pytest.mark.parametrize(
    "mixed,warm", [(False, False), (False, True), (True, False)]
)
def test_reused_candidate_retains_all_pending_state(tmp_path, mixed, warm):
    pytest.importorskip("thermal_energy_storage_model")
    path = solar_case(tmp_path, mixed=mixed, warm=warm)
    runtime = build_simulation(*load_configuration(path))
    storage = runtime.storage
    initial = storage.snapshot()
    evaluated = []
    original = storage.evaluate_interval

    def evaluate(outlets, dt):
        evaluated.append(outlets.copy())
        return original(outlets, dt)

    storage.evaluate_interval = evaluate
    storage.buffer(75)
    storage.step(0, 75)
    outlets = storage.interval_data[-1]
    np.testing.assert_array_equal(evaluated[-1], outlets)
    # The converged candidate must not have been redundantly evaluated.
    if len(evaluated) > 1:
        assert not np.array_equal(evaluated[-2], evaluated[-1])
    else:
        assert storage.coupling_statistics["jacobian_evaluations"] == 0
    expected_values = storage.trial_values()
    expected_routing = copy.deepcopy(storage.pending_routing)
    expected_boilers = copy.deepcopy(storage.pending_boilers)
    _, fresh = original(np.array(outlets), 75)
    np.testing.assert_array_equal(
        fresh[1].state.temperatures, storage.candidate.state.temperatures
    )
    for a, b in zip(storage.trial_values(), expected_values, strict=True):
        np.testing.assert_array_equal(a, b)
    assert storage.pending_routing == expected_routing
    assert storage.pending_boilers == expected_boilers
    storage.revert()
    assert storage.snapshot() == initial
    assert storage.coupling_statistics["residual_evaluations"] > 0
    storage.reset()
    assert storage.coupling_statistics["residual_evaluations"] == 0


@pytest.mark.parametrize("uncached", [False, True])
def test_bulk_and_cached_flow_exact_csv_rejection_reset_restart(
    tmp_path, monkeypatch, uncached
):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.solar_routing import RoutedStorage
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage
    from tests.test_recording_transfers import run_observed

    path = solar_case(tmp_path)
    # Force hourly event localization to reject actual PathSim attempts.
    raw = read_yaml(path)
    raw["solver"] = {"initial_dt_s": 5000, "max_dt_s": 5000}
    path.write_text(yaml.safe_dump(raw))
    cached = AggregateSubstation.operating_flow
    reference = build_simulation(*load_configuration(path))
    expected = run_observed(reference)
    reference.export(tmp_path / "reference")
    scalar_update = runpy.run_path(
        Path(__file__).parents[1] / "scripts/benchmark_transfers.py"
    )["scalar_update"]
    update = scalar_update(
        RoutedStorage,
        [
            ("super().update(t)", "_base(self, t)"),
            (
                "        self.outputs[start : start + "
                "len(self.buffer_channels)] = (\n"
                "            self.buffer_storage.outputs.to_array()\n"
                "        )",
                "        for i in range(len(self.buffer_channels)):\n"
                "            self.outputs[start + i] = "
                "self.buffer_storage.outputs[i]",
            ),
        ],
        _base=TwoCircuitStorage.update,
    )
    if uncached:
        monkeypatch.setattr(
            AggregateSubstation, "operating_flow", cached.__wrapped__
        )
    runtime = build_simulation(*load_configuration(path))
    runtime.storage.update = MethodType(update, runtime.storage)
    for repeat in range(2):
        actual = run_observed(runtime)
        for name in ("times", "data", "dt"):
            np.testing.assert_array_equal(actual[name], expected[name])
        directory = tmp_path / f"actual-{repeat}"
        balances = runtime.export(directory)
        assert all(v["within_tolerance"] for v in balances.values())
        for csv in (tmp_path / "reference").glob("*.csv"):
            assert (directory / csv.name).read_bytes() == csv.read_bytes()
    plant, scenario = load_configuration(path, initial_state_from=directory)
    restarted = build_simulation(plant, scenario)
    np.testing.assert_allclose(
        restarted.storage.committed.temperatures,
        runtime.storage.committed.temperatures,
        rtol=0,
        atol=1e-12,  # K/degC boundary round trip, not a solver error
    )
    np.testing.assert_allclose(
        restarted.storage.buffer_storage.committed.temperatures,
        runtime.storage.buffer_storage.committed.temperatures,
        rtol=0,
        atol=1e-12,
    )


def test_enthalpy_gate_controls_flow_weighted_error(tmp_path):
    pytest.importorskip("thermal_energy_storage_model")
    from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage

    plant, _ = load_configuration(write_case(tmp_path))
    buffer = plant.components["buffer"]
    water = plant.media[buffer.medium]
    cp = water.specific_heat_j_per_kg_k

    def boundary(time, top, outlets):
        solar = 0.5 * cp * (353.15 - outlets[0])
        delivered = 0.5 * cp * (outlets[1] - 303.15)
        return (
            (solar, 0, delivered, delivered, 0),
            ((0.5, 353.15), (0.5, 303.15)),
            800,
        )

    work = []
    for enthalpy_limit in (None, 1e-5):
        storage = TwoCircuitStorage(
            buffer.parameters,
            water,
            [333.15] * 5,
            293.15,
            boundary,
            coupling_temperature_tolerance_k=0.1,
            coupling_enthalpy_tolerance_w=enthalpy_limit,
        )
        before = storage.snapshot()
        storage.buffer(75)
        storage.step(0, 75)
        work.append(storage.coupling_statistics.copy())
        assert work[-1]["maximum_converged_temperature_residual_k"] <= 0.1
        storage.revert()
        assert storage.snapshot() == before
    assert work[0]["maximum_converged_enthalpy_residual_w"] > 1e-5
    assert work[1]["maximum_converged_enthalpy_residual_w"] <= 1e-5
    assert work[1]["residual_evaluations"] > work[0]["residual_evaluations"]


@pytest.mark.parametrize("quadratic", [False, True])
def test_piped_flow_root_matches_analytical_enthalpy(tmp_path, quadratic):
    from types import SimpleNamespace

    from enersyslab.models import collector_outlet
    from enersyslab.solar_routing import piped_operating_point
    from tests.test_pipes import configuration

    plant, controls = configuration()
    for name in ("solar_supply_pipe", "solar_return_pipe"):
        plant.components[name].parameters["linear_loss_w_per_m_k"] = 0
    parameters = (
        {
            "reference_area_m2": 100,
            "eta_0": 0.8,
            "a1_w_per_m2_k": 3,
            "a2_w_per_m2_k2": 0.01,
        }
        if quadratic
        else {
            "aperture_area_m2": 100,
            "optical_efficiency": 0.8,
            "loss_w_per_m2_k": 3,
        }
    )
    plant.components["collectors"].parameters = parameters
    inlet, required, ambient, poa, cp = 313.15, 343.15, 293.15, 800, 4180
    limits = SimpleNamespace(
        minimum_mass_flow_kg_per_s=0.1, maximum_mass_flow_kg_per_s=5
    )
    mass, outlet, power, _ = piped_operating_point(
        plant, controls.routing, poa, ambient, inlet, required, cp, 5, limits
    )
    delta = (inlet + required) / 2 - ambient
    available = (
        100 * (0.8 * poa - 3 * delta - 0.01 * delta**2)
        if quadratic
        else 100 * (0.8 * poa - 3 * (inlet - ambient))
    )
    assert outlet >= required
    assert mass == pytest.approx(
        available / (cp * (required - inlet)), rel=1e-10
    )
    assert power == pytest.approx(mass * cp * (outlet - inlet), abs=1e-8)
    assert (
        collector_outlet(parameters, poa, inlet, ambient, mass * 1.00001, cp)[
            0
        ]
        < required
    )


def test_subambient_quadratic_branch_retains_feasibility_search(monkeypatch):
    from types import SimpleNamespace

    from enersyslab import solar_routing as routing
    from tests.test_pipes import configuration

    plant, controls = configuration()
    limits = SimpleNamespace(
        minimum_mass_flow_kg_per_s=0.1, maximum_mass_flow_kg_per_s=15
    )

    def no_continuity_assumption(*args, **kwargs):
        pytest.fail("Subambient quadratic branch must use feasibility search")

    monkeypatch.setattr(routing, "brentq", no_continuity_assumption)
    point = routing.piped_operating_point(
        plant, controls.routing, 400, 330, 283.15, 343.15, 4180, 15, limits
    )
    assert point[0] > 0
    assert point[1] >= 343.15
    assert point[2] == pytest.approx(point[0] * 4180 * (point[1] - 283.15))
