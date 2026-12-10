"""Synthetic TES-1D coupling laboratory; never imported by the runtime.

All temperatures crossing this harness are K, all energies J. TES-1D's
Celsius API is confined to the existing adapter. Use --help for reproduction.
"""

import argparse
import copy
import hashlib
import json
import pickle
import platform
import time
import warnings
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path

import numpy as np
from scipy.optimize import root
from thermal_energy_storage_model import (
    ConstantAmbientLoss,
    CylinderGeometry,
    PointDiffusor,
)
from thermal_energy_storage_model.fluids import ConstantFluidProperties

from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage
from enersyslab.adapters.tes_ground import PitGroundLoss
from enersyslab.config import Water

CP = 4180.0
TES_VERSION = version("thermal-energy-storage-1d")
METHODS = (
    "newton",
    "committed",
    "header",
    "energy-output",
    "pc2",
    "pc3",
    "anderson",
    "hybr",
)


@dataclass(frozen=True)
class Case:
    """Immutable synthetic design/scenario, separate from runtime state."""

    name: str
    charge: float = 8.0
    discharge: float = 5.0
    volume: float = 15.0
    warm: bool = True
    solver: str = "explicit"
    auto_substep: bool = True
    ground: bool = False
    reservoir: bool = False
    switching: bool = False
    admission: bool = False


def cases():
    return [
        Case("charge", discharge=0),
        Case("discharge", charge=0),
        Case("idle", charge=0, discharge=0),
        Case("simultaneous"),
        Case("near-equal", discharge=7.999),
        Case("equal", discharge=8),
        Case("cold", warm=False),
        Case("seasonal", volume=5000),
        Case("ground", ground=True),
        Case("substeps", charge=40, discharge=5),
        Case("raw-explicit", charge=40, auto_substep=False),
        Case("implicit", solver="implicit"),
        Case("reservoir", reservoir=True, charge=40),
        Case("switching", switching=True),
        Case("admission", admission=True),
    ]


def instantaneous_headers(layers, streams):
    """Analytical reference ONLY for two coincident top/bottom point pairs.

    Direct inlet bypass precedes withdrawal from the storage cell, exactly
    as in pinned TES-1D. No evolution, generic junction or physical model.
    """
    (charge, hot), (discharge, cold) = streams
    bottom, top = layers
    charge_out = bottom
    discharge_out = top
    if charge:
        bypass = min(charge, discharge)
        charge_out = (bypass * cold + (charge - bypass) * bottom) / charge
    if discharge:
        bypass = min(charge, discharge)
        discharge_out = (bypass * hot + (discharge - bypass) * top) / discharge
    return np.array([charge_out, discharge_out])


def audited_clone(model):
    """Restricted experiment: share only data audited as read-only in step.

    Configuration, loss model, dictionaries, fluid caches and warning flags
    remain private. Shared arrays are mutable Python objects: callers MUST
    keep design frozen. This is deliberately not a public clone contract.
    """
    if TES_VERSION != "2.1.0":
        raise ValueError("Unaudited TES-1D version")
    if (
        type(model._geom) is not CylinderGeometry
        or type(model._fluid) is not ConstantFluidProperties
        or type(model._diffusor) is not PointDiffusor
        or type(model._loss_model) not in (ConstantAmbientLoss, PitGroundLoss)
    ):
        raise ValueError("Unaudited external model collaborators")
    names = (
        "_A_cross_nodes",
        "_V_nodes",
        "_m_nodes",
        "_C_nodes",
        "A_wall",
        "_A_iface",
        "_K_cond_iface",
        "_z_nodes",
    )
    shared = [getattr(model, name) for name in names]
    shared += [model._geom, model._fluid, model._diffusor]
    return copy.deepcopy(model, {id(value): value for value in shared})


class JointExperiment(TwoCircuitStorage):
    """Reuse the unchanged production Newton algorithm on a local 4-port loop.

    The second store is 5000 m³; the first is the selected small/large store.
    The cross-store inlet dependence makes this an actual joint residual.
    PathSim integration and production Tempelhof routing are not involved.
    """

    def __init__(self, case, clone="deep"):
        self.case = case
        self.clone_kind = clone
        self.guess = np.zeros(4)
        self.header_evaluations = 0
        self.copy_seconds = self.advance_seconds = 0.0
        self.substeps = []
        self.warning_messages = set()
        self.last_pair = None
        self.other = self.make_storage(5000, self.other_boundary)
        first = self.make_storage(case.volume, self.first_boundary)
        # Preserve adapter configuration rather than inheriting a new solver.
        self.__dict__.update(first.__dict__)

    def make_storage(self, volume, boundary):
        height = 3.0 if volume < 100 else 10.0
        p = dict(
            volume_m3=volume,
            height_m=height,
            layers=5,
            charge_in_height_m=height,
            charge_out_height_m=0.0,
            discharge_in_height_m=0.0,
            discharge_out_height_m=height,
            ua_w_per_k=15.0 if volume < 100 else 250.0,
            effective_conductivity_w_per_m_k=0.6,
            advection_scheme="upwind",
            loss_model="constant_ambient",
        )
        options = {}
        if self.case.ground:
            p.update(
                loss_model="transient_ground",
                u_lid_w_per_m2_k=0.3,
                ground=dict(
                    conductivity_w_per_m_k=1.5,
                    density_kg_per_m3=1800,
                    specific_heat_j_per_kg_k=1000,
                    thickness_m=2.0,
                    layers=4,
                ),
            )
            options = dict(
                ground_initial_temperature_k=285.15,
                far_ground_temperature_k=283.15,
            )
        initial = (
            np.linspace(80, 35, 5)
            if self.case.warm
            else np.linspace(40, 15, 5)
        )
        storage = TwoCircuitStorage(
            p,
            Water(density_kg_per_m3=1000, specific_heat_j_per_kg_k=CP),
            initial + 273.15,
            293.15,
            boundary,
            **options,
        )
        storage.model.config.solver = self.case.solver
        storage.model.config.auto_substep = self.case.auto_substep
        return storage

    def boundary_at(self, index, outlets):
        case = self.case
        own = outlets[2 * index : 2 * index + 2]
        other = outlets[2 * (1 - index) : 2 * (1 - index) + 2]
        store = self if index == 0 else self.other
        charge, discharge = case.charge, case.discharge
        t = store.committed.time
        # All exogenous switches align with every measured interval grid.
        if case.switching:
            charge *= 600 <= t < 1800
            discharge *= store.committed.T_top + 273.15 > 342.0
        if case.reservoir:
            hot, cold = 363.15, 303.15
        else:
            hot = own[0] + 12.0 + 0.1 * (other[0] - own[0])
            cold = 303.15 + 0.7 * (own[1] - 303.15)
        # Intentionally discontinuous flowing-branch admission counterexample.
        if case.admission and own[0] > 315.0:
            charge = 0.0
        solar = charge * CP * (hot - own[0])
        delivered = discharge * CP * (own[1] - cold)
        return (
            (solar, 0.0, delivered, delivered, 0.0),
            ((charge, hot), (discharge, cold)),
            0.0,
        )

    def first_boundary(self, time_s, top, outlets):
        del time_s, top, outlets
        return self.boundary_at(0, self.guess)

    def other_boundary(self, time_s, top, outlets):
        del time_s, top, outlets
        return self.boundary_at(1, self.guess)

    def interval_outlets(self):
        return (
            *self.port_temperatures(self.committed),
            *self.other.port_temperatures(self.other.committed),
        )

    def copy_trial_model(self):
        self.coupling_statistics["storage_copies"] += 1
        start = time.perf_counter()
        model = (
            copy.deepcopy(self.model)
            if self.clone_kind == "deep"
            else audited_clone(self.model)
        )
        self.copy_seconds += time.perf_counter() - start
        return model

    def advance_trial_model(self, model, dt, inputs):
        self.coupling_statistics["storage_advances"] += 1
        # Count internal numerical work separately from external step calls.
        n = (
            model._required_substeps(self.committed, dt, inputs.ports, [])
            if model.config.solver == "explicit" and model.config.auto_substep
            else 1
        )
        self.substeps.append(n)
        start = time.perf_counter()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", RuntimeWarning)
            result = model.step(self.committed.copy(), dt, inputs)
        self.warning_messages.update(str(w.message) for w in caught)
        self.advance_seconds += time.perf_counter() - start
        return result

    def evaluate_interval(self, outlets, dt):
        self.guess = np.array(outlets)
        # Give the ordinary second adapter the same audited trial policy.
        self.other.copy_trial_model = lambda: self.clone_other()
        self.other.advance_trial_model = self.advance_other
        residual, first = TwoCircuitStorage.evaluate_interval(
            self, outlets[:2], dt
        )
        second_residual, second = self.other.evaluate_interval(outlets[2:], dt)
        self.last_pair = (first, second)
        return np.concatenate((residual, second_residual)), first

    def clone_other(self):
        self.coupling_statistics["storage_copies"] += 1
        start = time.perf_counter()
        model = (
            copy.deepcopy(self.other.model)
            if self.clone_kind == "deep"
            else audited_clone(self.other.model)
        )
        self.copy_seconds += time.perf_counter() - start
        return model

    def advance_other(self, model, dt, inputs):
        # Bind the ordinary adapter's committed state without mutating either.
        saved = self.committed
        try:
            self.committed = self.other.committed
            return self.advance_trial_model(model, dt, inputs)
        finally:
            self.committed = saved

    def coupling_capacity_rates(self, trial):
        return np.array(
            [stream[0] * CP for item in self.last_pair for stream in item[4]]
        )

    def header_guess(self):
        initial = np.array(self.interval_outlets())

        def residual(outlets):
            self.header_evaluations += 1
            means = [
                instantaneous_headers(
                    initial[2 * i : 2 * i + 2],
                    self.boundary_at(i, outlets)[1],
                )
                for i in range(2)
            ]
            return np.concatenate(means) - outlets

        solution = root(residual, initial, method="hybr", tol=1e-10)
        error = np.max(np.abs(residual(solution.x)))
        if not np.isfinite(error) or error > 1e-9:
            raise ValueError(f"Instantaneous header has no root: {error:g}")
        return solution.x

    def attempt(self, dt, method):
        """Return a private candidate; calling again discards the old trial."""
        self.buffer(dt)
        self.other.buffer(dt)
        self.last_pair = None
        if method == "energy-output" and not self.case.reservoir:
            raise ValueError(
                "Energy-output requires prescribed inlet reservoirs"
            )
        if method == "newton":
            # This is the production method, inherited without modifications.
            self.step(self.committed.time, dt)
        else:
            outlets = np.array(self.interval_outlets())
            if method == "header":
                outlets = self.header_guess()
            if method in ("anderson", "hybr"):
                options = (
                    {"fatol": 1e-10, "maxiter": 80}
                    if method == "anderson"
                    else {"xtol": 1e-10}
                )
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    solution = root(
                        lambda x: self.evaluate_interval(x, dt)[0],
                        outlets,
                        method=method,
                        options=options,
                    )
                self.warning_messages.update(str(w.message) for w in caught)
                outlets = solution.x
            advances = {"pc2": 2, "pc3": 3}.get(method, 1)
            for i in range(advances):
                residual, _ = self.evaluate_interval(outlets, dt)
                if i + 1 < advances:
                    outlets = outlets + residual
            if method in ("anderson", "hybr") and (
                not np.all(np.isfinite(residual))
                or np.max(np.abs(residual)) > 1e-10
            ):
                raise ValueError(f"{method} failed: {np.max(abs(residual)):g}")
        return self.last_pair

    def commit_pair(self):
        for storage, trial in zip(
            (self, self.other), self.last_pair, strict=True
        ):
            storage.model, out = trial[:2]
            storage.committed = out.state
            storage.candidate = storage.trial_model = None
            storage.interval_data = storage.interval_inputs = None
        self.last_pair = None

    def revert(self):
        super().revert()
        self.other.revert()
        self.last_pair = None

    def reset(self):
        """Restore both models, states and diagnostics from the scenario."""
        self.__init__(self.case, self.clone_kind)

    def fingerprint(self):
        return hashlib.sha256(
            pickle.dumps(
                (
                    self.model,
                    self.committed,
                    self.other.model,
                    self.other.committed,
                )
            )
        ).hexdigest()


def run(case, method, dt, duration=2400.0, clone="deep"):
    """Fixed communication-grid experiment, no second production scheduler."""
    experiment = JointExperiment(case, clone)
    stores = (experiment, experiment.other)
    initial = np.array(
        [s.model.get_stored_energy(s.committed) for s in stores]
    )
    port_energy = np.zeros((2, 2))
    circuit_energy = np.zeros((2, 2))
    signed = np.zeros((2, 2))
    absolute = np.zeros((2, 2))
    loss = np.zeros(2)
    ground_max_residual = 0.0
    trace = [np.concatenate([s.committed.temperatures for s in stores])]
    times = [0.0]
    switches = np.zeros((2, 2), dtype=int)
    previous_active = None
    switch_events = []
    failed = None
    max_layer_step = 0.0
    max_internal_residual = 0.0
    start = time.perf_counter()
    while times[-1] < duration:
        step = min(dt, duration - times[-1])
        try:
            pair = experiment.attempt(step, method)
        except (ValueError, FloatingPointError, OverflowError) as error:
            failed = str(error)
            break
        active = np.array([[s[0] > 0 for s in trial[4]] for trial in pair])
        if previous_active is not None:
            switches += active != previous_active
            if np.any(active != previous_active):
                switch_events.append(
                    dict(time_s=times[-1], active=active.tolist())
                )
        previous_active = active
        for i, trial in enumerate(pair):
            model, output, inputs, powers, streams, _ = trial
            by_label = {
                p.label: t + 273.15
                for p, t in zip(
                    inputs.ports, output.port_temperatures, strict=True
                )
            }
            flows = np.array(
                [
                    mass * CP * (inlet - by_label.get(label, inlet))
                    for (mass, inlet), label in zip(
                        streams,
                        ("charge_out", "discharge_out"),
                        strict=True,
                    )
                ]
            )
            circuits = np.array([powers[0], powers[1] - powers[3]])
            if method == "energy-output":
                # A reservoir accepts the ACTUAL returned enthalpy as its
                # constitutive law. No prescribed duty is relabelled here.
                circuits = np.array(
                    [
                        sum(
                            p.m_dot * CP * (p.T_in if p.m_dot > 0 else t)
                            for p, t in zip(
                                inputs.ports,
                                output.port_temperatures,
                                strict=True,
                            )
                            if p.label.startswith(prefix)
                        )
                        for prefix in ("charge", "discharge")
                    ]
                )
            delta = step * (flows - circuits)
            port_energy[i] += step * flows
            circuit_energy[i] += step * circuits
            signed[i] += delta
            absolute[i] += np.abs(delta)
            loss[i] += step * output.Q_loss
            energy = model.get_stored_energy(output.state)
            internal = energy - initial[i] - sum(port_energy[i]) + loss[i]
            max_internal_residual = max(max_internal_residual, abs(internal))
            if case.ground:
                obs = model._loss_model.observations(
                    output.state.loss_state, loss[i]
                )
                ground_max_residual = max(
                    ground_max_residual, abs(obs[2] - obs[1] + obs[3])
                )
        experiment.commit_pair()
        temperatures = np.concatenate(
            [s.committed.temperatures for s in stores]
        )
        max_layer_step = max(
            max_layer_step, float(max(abs(temperatures - trace[-1])))
        )
        trace.append(temperatures)
        times.append(stores[0].committed.time)
        if (
            not np.all(np.isfinite(temperatures))
            or max(abs(temperatures)) > 1000
        ):
            failed = "Unstable or outside synthetic temperature domain"
            break
    elapsed = time.perf_counter() - start
    final = np.array([s.model.get_stored_energy(s.committed) for s in stores])
    internal = final - initial - port_energy.sum(axis=1) + loss
    system = final - initial - circuit_energy.sum(axis=1) + loss
    scale = np.maximum.reduce(
        [
            abs(final - initial),
            np.max(abs(circuit_energy), axis=1),
            abs(loss),
        ]
    )
    tolerance = 1e-3 + 1e-8 * scale
    return dict(
        case=case.name,
        method=method,
        dt_s=dt,
        clone=clone,
        completed=failed is None,
        failure=failed,
        wall_s=elapsed,
        accepted_intervals=len(times) - 1,
        storage_advances=experiment.coupling_statistics["storage_advances"],
        storage_copies=experiment.coupling_statistics["storage_copies"],
        copy_s=experiment.copy_seconds,
        advance_s=experiment.advance_seconds,
        header_evaluations=experiment.header_evaluations,
        max_internal_substeps=max(experiment.substeps, default=0),
        total_internal_substeps=sum(experiment.substeps),
        warnings=sorted(experiment.warning_messages),
        interface_signed_j=signed.tolist(),
        interface_absolute_j=absolute.tolist(),
        internal_residual_j=internal.tolist(),
        system_residual_j=system.tolist(),
        max_internal_residual_j=max_internal_residual,
        ground_max_residual_j=ground_max_residual,
        conservation_tolerance_j=tolerance.tolist(),
        conservation_pass=bool(
            failed is None
            and np.all(abs(internal) <= tolerance)
            and np.all(abs(system) <= tolerance)
            and np.all(absolute.sum(axis=1) <= tolerance)
        ),
        port_energy_j=port_energy.tolist(),
        circuit_energy_j=circuit_energy.tolist(),
        loss_energy_j=loss.tolist(),
        switches=switches.tolist(),
        switch_events=switch_events,
        max_layer_step_k=max_layer_step,
        times_s=times,
        layers_deg_c=np.asarray(trace).tolist(),
    )


def difference(coarse, fine):
    """Compare only native coincident endpoints; never interpolate dynamics."""
    if not coarse["completed"] or not fine["completed"]:
        return None
    indices = np.searchsorted(fine["times_s"], coarse["times_s"])
    if not np.array_equal(
        np.array(fine["times_s"])[indices], coarse["times_s"]
    ):
        raise ValueError("Reference grid does not contain coarse endpoints")
    delta = abs(
        np.array(coarse["layers_deg_c"])
        - np.array(fine["layers_deg_c"])[indices]
    )
    return [float(delta[:, :5].max()), float(delta[:, 5:].max())]


def energy_difference(coarse, fine):
    """Signed differences of independently integrated physical exchanges."""
    if not coarse["completed"] or not fine["completed"]:
        return None
    return {
        key: (np.array(coarse[key]) - np.array(fine[key])).tolist()
        for key in ("port_energy_j", "circuit_energy_j", "loss_energy_j")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--cases",
        nargs="+",
        choices=[c.name for c in cases()],
        default=[c.name for c in cases()],
    )
    parser.add_argument(
        "--methods", nargs="+", choices=METHODS, default=METHODS
    )
    parser.add_argument(
        "--steps", nargs="+", type=float, default=[37.5, 75, 150, 300]
    )
    parser.add_argument("--duration", type=float, default=2400)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--reference-step", type=float, default=2.34375)
    args = parser.parse_args()
    positive = [args.duration, args.reference_step, *args.steps]
    if args.repeats < 1 or any(
        not np.isfinite(value) or value <= 0 for value in positive
    ):
        parser.error("Require finite positive duration, steps and repeats")
    if any(not (dt / args.reference_step).is_integer() for dt in args.steps):
        parser.error("Steps must be integer multiples of the reference step")
    args.output.mkdir(parents=True, exist_ok=False)
    rows = []
    references = []
    for case in cases():
        if case.name not in args.cases:
            continue
        fine = run(case, "newton", args.reference_step, args.duration)
        finer = run(case, "newton", args.reference_step / 2, args.duration)
        references.append(
            dict(
                case=case.name,
                dt_s=args.reference_step,
                refinement_max_layer_k=difference(fine, finer),
                refinement_energy_difference_j=energy_difference(fine, finer),
                fine_conservation_pass=fine["conservation_pass"],
                finer_conservation_pass=finer["conservation_pass"],
                switch_events=fine["switch_events"],
                finer_switch_events=finer["switch_events"],
                completed=fine["completed"] and finer["completed"],
                failure=fine["failure"] or finer["failure"],
            )
        )
        for dt in args.steps:
            reference = run(case, "newton", dt, args.duration)
            for method in args.methods:
                if method == "energy-output" and not case.reservoir:
                    continue
                for clone in ("deep", "audited"):
                    repeats = [
                        run(case, method, dt, args.duration, clone)
                        for _ in range(args.repeats)
                    ]
                    row = repeats[0]
                    row["wall_repeats_s"] = [r["wall_s"] for r in repeats]
                    row["wall_median_s"] = float(
                        np.median(row["wall_repeats_s"])
                    )
                    row["deterministic"] = all(
                        r["layers_deg_c"] == row["layers_deg_c"]
                        and r["interface_absolute_j"]
                        == row["interface_absolute_j"]
                        and r["failure"] == row["failure"]
                        for r in repeats
                    )
                    row["coupling_max_layer_k"] = difference(row, reference)
                    row["temporal_max_layer_k"] = difference(row, fine)
                    row["coupling_energy_difference_j"] = energy_difference(
                        row, reference
                    )
                    row["temporal_energy_difference_j"] = energy_difference(
                        row, fine
                    )
                    # Native traces remain in a separate reproducible artifact.
                    trace_name = f"{case.name}-{method}-{dt:g}-{clone}.json"
                    trace = {
                        key: row.pop(key)
                        for key in ("times_s", "layers_deg_c")
                    }
                    (args.output / trace_name).write_text(json.dumps(trace))
                    row["trace"] = trace_name
                    rows.append(row)
        print(case.name, flush=True)
    external = Path(__import__("thermal_energy_storage_model").__file__).parent
    source_paths = [
        Path(__file__),
        Path("uv.lock"),
        Path("src/enersyslab/adapters/tes_1d_coupled.py"),
        Path("src/enersyslab/adapters/tes_ground.py"),
    ]
    hashes = {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in source_paths
    }
    metadata = dict(
        python=platform.python_version(),
        platform=platform.platform(),
        versions={
            name: version(name)
            for name in (
                "thermal-energy-storage-1d",
                "pathsim",
                "numpy",
                "scipy",
            )
        },
        source_sha256=hashes,
        external_sha256={
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in external.glob("*.py")
        },
        cases=[asdict(c) for c in cases() if c.name in args.cases],
        duration_s=args.duration,
        repeats=args.repeats,
        reference_step_s=args.reference_step,
        references=references,
        results=rows,
    )
    (args.output / "measurements.json").write_text(
        json.dumps(metadata, indent=2)
    )


if __name__ == "__main__":
    main()
