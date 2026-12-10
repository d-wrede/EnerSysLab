"""PathSim adapter for weather-driven, reduced prescribed-flow circuits."""

import csv
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pathsim import Connection, Simulation
from pathsim.blocks import ODE, Function
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.annual_report import calendar_report
from enersyslab.config import Controls, Plant, read_yaml
from enersyslab.controllers import (
    solar_pump_command,
    solar_temperature_command,
)
from enersyslab.demand import load_demand
from enersyslab.models import MixedWaterTank
from enersyslab.results import (
    ground_energy_balance,
    result_metadata,
    write_manifest,
    write_restart_state,
    write_result_json,
    write_trace,
)
from enersyslab.simulation import AcceptedScope, _flows
from enersyslab.solar import load_solar, sha256
from enersyslab.thermal import circuit_paths, circuit_powers
from enersyslab.units import convert_values, quantity
from enersyslab.validation import physical_checks
from enersyslab.weather import WeatherProvider

CHANNELS = [
    "mean_temperature_k",
    "solar_energy_j",
    "boiler_energy_j",
    "demand_energy_j",
    "delivered_energy_j",
    "unmet_energy_j",
    "loss_energy_j",
    "incident_energy_j_per_m2",
    "solar_pump_running_time_s",
]
PUMP_CHANNELS = ["solar_pump_command", "solar_mass_flow_kg_per_s"]


class ComponentScope(AcceptedScope):
    """Record component observations only at accepted sample points."""

    def __init__(self, observe):
        super().__init__()
        self.observe = observe
        self.observations = []

    def reset(self):
        super().reset()
        self.observations = []

    def sample(self, t, dt):
        super().sample(t, dt)
        self.observations.append(self.observe(t, self.inputs[0]))


@dataclass
class PumpState:
    controlled: bool
    nominal_flow: float
    on: bool = False
    switches: list = field(default_factory=list)

    def reset(self):
        self.on = not self.controlled
        self.switches.clear()

    @property
    def flow(self):
        return self.nominal_flow if self.on else 0.0


@dataclass
class TryRuntime:
    simulation: Simulation
    scope: AcceptedScope
    tank: MixedWaterTank
    scenario: object
    tank_id: str
    efficiency: float
    interval: list
    manifest: dict
    pump: PumpState
    storage: object | None = None

    @property
    def channels(self):
        physical = CHANNELS if self.storage is None else self.storage.channels
        return physical + PUMP_CHANNELS

    def run(self):
        self.interval[0] = 0
        self.pump.reset()
        self.manifest["solver_statistics"] = self.simulation.run(
            self.scenario.duration_s, reset=True
        )
        return self

    def export(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        times, data = self.scope.read()
        for name in self.scope.observations[0]:
            channels = list(self.scope.observations[0][name])
            values = [
                [row[name][c] for row in self.scope.observations]
                for c in channels
            ]
            write_trace(
                directory / f"{name}.csv",
                times,
                self.scope.step_sizes,
                channels,
                values,
            )
        write_trace(
            directory / f"{self.tank_id}.csv",
            times,
            self.scope.step_sizes,
            self.channels,
            data,
        )
        final = dict(zip(self.channels, map(float, data[:, -1]), strict=True))
        with (directory / "solar_pump_switches.csv").open(
            "w", newline=""
        ) as stream:
            writer = csv.writer(stream)
            fields = [
                quantity(c)
                for c in [
                    "time_s",
                    *PUMP_CHANNELS,
                    "potential_useful_power_w",
                    "potential_outlet_temperature_k",
                    "receiving_temperature_k",
                ]
            ]
            writer.writerow([name for name, _ in fields])
            writer.writerows(
                [
                    convert_values(v, u)
                    for v, (_, u) in zip(row, fields, strict=True)
                ]
                for row in self.pump.switches
            )
        solar, boiler, demand, delivered, unmet, loss, incident = (
            final[c] for c in CHANNELS[1:8]
        )
        if self.storage is None:
            delta = self.tank.capacity_j_per_k * (data[0, -1] - data[0, 0])
            residual = delta - solar - boiler + delivered + loss
        else:
            delta = data[6, -1] - data[6, 0]
            residual = (
                delta
                - final["charge_flow_energy_j"]
                - final["discharge_flow_energy_j"]
                + loss
            )
        demand_residual = demand - delivered - unmet
        tolerance = 1e-3 + 1e-8 * max(
            abs(delta), solar, boiler, delivered, abs(loss)
        )
        balance = {c: final[c] for c in self.channels if "energy_j" in c}
        balance.update(
            solar_pump_running_time_s=final["solar_pump_running_time_s"],
            stored_energy_change_j=float(delta),
            boiler_fuel_energy_j=float(boiler / self.efficiency),
            residual_j=float(residual),
            demand_residual_j=float(demand_residual),
            tolerance_j=float(tolerance),
            within_tolerance=bool(
                max(abs(residual), abs(demand_residual)) <= tolerance
            ),
        )
        if self.storage is not None:
            # Coupling must conserve energy to numerical precision as well.
            interface_tolerance = tolerance
            absolute_error = sum(
                final[f"{name}_interface_absolute_energy_j"]
                for name in ("charge", "discharge")
            )
            system_residual = delta - solar - boiler + delivered + loss
            interface_ok = bool(absolute_error <= interface_tolerance)
            system_ok = bool(abs(system_residual) <= tolerance)
            balance.update(
                system_residual_j=float(system_residual),
                system_within_tolerance=system_ok,
                interface_tolerance_j=float(interface_tolerance),
                interface_within_tolerance=interface_ok,
                within_tolerance=bool(
                    balance["within_tolerance"] and interface_ok and system_ok
                ),
            )
        if self.storage is not None:
            ground = ground_energy_balance(final)
            if ground is not None:
                balance.update(
                    ground_residual_j=ground["residual_j"],
                    ground_tolerance_j=ground["tolerance_j"],
                    ground_within_tolerance=ground["within_tolerance"],
                )
                balance["within_tolerance"] &= ground["within_tolerance"]
            write_restart_state(
                directory, {self.tank_id: self.storage.restart_state()}
            )
        plant = Plant.model_validate(self.manifest["plant"])
        temperature_channels = [
            i
            for i, channel in enumerate(self.channels)
            if channel == "mean_temperature_k" or channel.startswith("layer_")
        ]
        physical = physical_checks(
            plant,
            times,
            self.scope.step_sizes,
            self.scope.observations,
            data[temperature_channels],
            self.scenario.duration_s,
        )
        physical["conservation_passed"] = balance["within_tolerance"]
        physical["passed"] &= balance["within_tolerance"]
        balance["physical_checks_passed"] = physical["passed"]
        balance["within_tolerance"] &= physical["passed"]
        self.manifest["physical_checks_passed"] = physical["passed"]
        self.manifest["annual_assessment"] = (
            "requires integrated validation suite"
        )
        write_result_json(directory / "physical_validation.json", physical)
        component = plant.components[self.tank_id]
        water = plant.media[component.medium]
        capacity = (
            component.parameters["volume_m3"]
            * water.density_kg_per_m3
            * water.specific_heat_j_per_kg_k
        )
        report = calendar_report(
            times,
            self.channels,
            data,
            capacity,
            house=any(
                c["model"] == "house_supply"
                for c in self.manifest["controls"]["controllers"].values()
            ),
        )
        write_result_json(directory / "calendar_energy_report.json", report)
        balances = {self.tank_id: balance}
        write_result_json(directory / "energy_balance.json", balances)
        write_manifest(directory, self.manifest)
        return balances


def build_try_simulation(plant, scenario):
    tank_id, paths, roles = circuit_paths(plant)
    controls = Controls.model_validate(read_yaml(Path(scenario.controls)))
    controls.validate_for(plant)
    owners = {c.actuator: c for c in controls.controllers.values()}
    weather = WeatherProvider.from_csv(scenario.weather.weather_csv)
    solar = load_solar(
        Path(scenario.weather.solar_csv),
        weather,
        Path(scenario.weather.weather_csv),
    )
    if scenario.duration_s > weather.duration_s:
        raise ValueError("Scenario exceeds weather coverage")
    demand = (
        load_demand(scenario.demand_csv, len(weather.hours))
        if scenario.demand_csv is not None
        else None
    )

    def demand_at(index):
        return demand[index] if demand is not None else None

    component = plant.components[tank_id]
    stratified = component.model == "stratified_water_1d"
    tank = (
        None
        if stratified
        else MixedWaterTank(
            **component.parameters,
            **plant.media[component.medium].model_dump(),
        )
    )
    flows = _flows(plant)
    interval = [0]
    pump_control = next(
        (c for c in owners.values() if c.model == "solar_pump_hysteresis"),
        None,
    )
    pump = PumpState(pump_control is not None, flows[f"{tank_id}.charge_out"])
    pump.reset()

    def rhs(state, inputs, time):
        # Only the radiation index changes at accepted PathSim events. Endpoint
        # stages finish with the old interval; the next step sees the new one.
        ambient = (
            weather.hours[-1].temperature_k
            if time >= weather.duration_s
            else weather.at(time).temperature_k
        )
        powers, streams = circuit_powers(
            plant,
            paths,
            owners,
            flows,
            state[0],
            ambient,
            solar[interval[0]],
            demand_boundary=demand_at(interval[0]),
            solar_pump_on=pump.on,
            charge_in_temperature_k=state[0] if pump.controlled else None,
        )
        s, b, demand, delivered, unmet = powers
        flow, loss = tank.powers(
            state[0],
            streams,
            scenario.inputs[tank_id]["ambient_temperature_k"],
        )
        return np.array(
            [
                (flow - loss) / tank.capacity_j_per_k,
                s,
                b,
                demand,
                delivered,
                unmet,
                loss,
                solar[interval[0]],
                float(streams[0][0] > 0),
            ]
        )

    def switch(time):
        interval[0] = min(round(time / 3600), len(solar) - 1)

    def sample_pump(time):
        # Explicit right-hand weather lookup makes simultaneous hourly/sample
        # events independent of event-list ordering. The completed RK/TES
        # interval has already used the old held inputs.
        radiation = solar[min(int(time // 3600), len(solar) - 1)]
        ambient = (
            weather.hours[-1].temperature_k
            if time >= weather.duration_s
            else weather.at(time).temperature_k
        )
        top = float(ode.outputs[1 if stratified else 0])
        outlets = (
            (float(ode.outputs[2]), float(ode.outputs[3]))
            if stratified
            else (top, top)
        )
        receiving = top
        if stratified:
            receiving = sum(
                w
                * float(
                    ode.outputs[ode.channels.index(f"layer_{k}_temperature_k")]
                )
                for k, w in ode.charge_in_weights
            )
        observations = {}
        potential = circuit_powers(
            plant,
            paths,
            owners,
            flows,
            top,
            ambient,
            radiation,
            demand_boundary=demand_at(min(int(time // 3600), len(solar) - 1)),
            outlet_temperatures=outlets,
            observations=observations,
        )[0][0]
        collector_id = roles["simple_collector"][0]
        outlet = observations[collector_id]["outlet_temperature_k"]
        on = solar_pump_command(
            potential,
            pump.on,
            pump_control.on_power_kw * 1000,
            pump_control.off_power_kw * 1000,
        )
        on = on and solar_temperature_command(
            outlet,
            receiving,
            pump.on,
            pump_control.on_temperature_difference_k,
            pump_control.off_temperature_difference_k,
        )
        if on != pump.on:
            pump.on = on
            pump.switches.append(
                (time, int(on), pump.flow, potential, outlet, receiving)
            )

    storage = None
    held_observations = {}
    if stratified:
        try:
            from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage
        except ModuleNotFoundError as exc:
            if exc.name != "thermal_energy_storage_model":
                raise
            raise ValueError(
                "stratified_water_1d requires uv run --extra tes-1d"
            ) from exc

        def boundary(time, top, outlets):
            held_observations.clear()
            ambient = (
                weather.hours[-1].temperature_k
                if time >= weather.duration_s
                else weather.at(time).temperature_k
            )
            powers, streams = circuit_powers(
                plant,
                paths,
                owners,
                flows,
                top,
                ambient,
                solar[interval[0]],
                demand_boundary=demand_at(interval[0]),
                outlet_temperatures=outlets,
                solar_pump_on=pump.on and not storage.charge_blocked,
                enforce_charge_temperature=False,
                charge_in_temperature_k=(
                    storage.charge_in_temperature(storage.committed)
                    if pump.controlled
                    else None
                ),
                observations=held_observations,
            )
            return powers, streams, solar[interval[0]]

        storage = TwoCircuitStorage(
            component.parameters,
            plant.media[component.medium],
            scenario.initial_state[tank_id]["temperatures_k"],
            scenario.inputs[tank_id].get("ambient_temperature_k")
            or weather.hours[0].temperature_k,
            boundary,
            coupling_temperature_tolerance_k=(
                scenario.solver.coupling_temperature_tolerance_k
            ),
            coupling_enthalpy_tolerance_w=(
                scenario.solver.coupling_enthalpy_tolerance_w
            ),
            enforce_charge_temperature=pump.controlled,
            ambient_temperature=(
                lambda time: (
                    weather.at(
                        min(time, weather.duration_s - 1e-6)
                    ).temperature_k
                )
            )
            if scenario.inputs[tank_id].get("ambient_temperature_source")
            == "weather"
            else None,
            ground_initial_temperature_k=scenario.initial_state[tank_id].get(
                "ground_temperature_k"
            ),
            ground_initial_temperatures_k=scenario.initial_state[tank_id].get(
                "ground_temperatures_k"
            ),
            far_ground_temperature_k=scenario.inputs[tank_id].get(
                "far_ground_temperature_k"
            ),
        )
        ode = storage
        count = len(storage.channels)
    else:
        state = np.zeros(len(CHANNELS))
        state[0] = scenario.initial_state[tank_id]["temperature_k"]
        ode = ODE(rhs, state)
        count = len(CHANNELS)

    ode.diagnostic_identity = (tank_id, component.model)

    def observe(time, temperature):
        if stratified and time > 0:
            # These are the actual circuit inputs held for the accepted
            # interval, including sampled pump commands, never a replay.
            return {k: dict(v) for k, v in held_observations.items()}
        observations = {}
        ambient = (
            weather.hours[-1].temperature_k
            if time >= weather.duration_s
            else weather.at(time).temperature_k
        )
        outlets = (
            storage.port_temperatures(storage.committed)
            if stratified
            else None
        )
        top = storage.committed.T_top + 273.15 if stratified else temperature
        circuit_powers(
            plant,
            paths,
            owners,
            flows,
            top,
            ambient,
            solar[min(int(time // 3600), len(solar) - 1)],
            demand_boundary=demand_at(min(int(time // 3600), len(solar) - 1)),
            outlet_temperatures=outlets,
            solar_pump_on=pump.on,
            charge_in_temperature_k=(
                storage.charge_in_temperature(storage.committed)
                if stratified
                else temperature
            )
            if pump.controlled
            else None,
            observations=observations,
        )
        return observations

    scope = ComponentScope(observe)
    telemetry = Function(lambda temperature: (int(pump.on), pump.flow))
    events = [
        Schedule(
            t_start=3600,
            t_period=3600,
            t_end=scenario.duration_s,
            func_act=switch,
        )
    ]
    if pump_control is not None:
        events.append(
            Schedule(
                t_start=0,
                t_period=pump_control.sample_period_s,
                t_end=scenario.duration_s,
                func_act=sample_pump,
            )
        )
    options = scenario.solver
    simulation = Simulation(
        [ode, telemetry, scope],
        [
            Connection(ode[list(range(count))], scope[list(range(count))]),
            Connection(ode[0], telemetry[0]),
            Connection(telemetry[0], scope[count]),
            Connection(telemetry[1], scope[count + 1]),
        ],
        events=events,
        Solver=RKBS32,
        log=False,
        dt=min(options.initial_dt_s, options.max_dt_s, scenario.duration_s),
        dt_max=min(options.max_dt_s, scenario.duration_s),
        tolerance_lte_abs=options.absolute_tolerance,
        tolerance_lte_rel=options.relative_tolerance,
    )
    boiler = plant.components[roles["biomass_boiler_simple"][0]]
    root = Path(__file__).resolve().parents[2]
    files = [
        Path(scenario.controls),
        Path(scenario.weather.weather_csv),
        Path(scenario.weather.solar_csv),
        root / "uv.lock",
    ]
    if scenario.demand_csv is not None:
        files.append(Path(scenario.demand_csv))
    files += scenario._source_files
    files += sorted((root / "src/enersyslab").glob("*.py"))
    if stratified:
        files += sorted((root / "src/enersyslab/adapters").glob("*.py"))
    for path in (
        Path(scenario.weather.weather_csv).with_name("metadata.json"),
        Path(scenario.weather.solar_csv).with_suffix(".metadata.json"),
    ):
        if path.exists():
            files.append(path)
    manifest = {
        "plant": plant.model_dump(by_alias=True),
        "controls": controls.model_dump(),
        "scenario": scenario.model_dump(),
        "sha256": {str(p): sha256(p) for p in files},
        "git_revision": subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            text=True,
            capture_output=True,
            check=True,
        ).stdout.strip(),
        "assumptions": [
            "uncalibrated example parameters",
            "stratified storage; held interval inputs"
            if stratified
            else "mixed storage",
            "prescribed flow; ideal pipes",
            "sampled solar pump hysteresis; initially off"
            if pump_control
            else "fixed solar pump",
            "instantaneous collector taper and boiler control",
            "no boiler transients; no collector thermal capacity",
        ],
    }
    component_channels = {
        name: list(values)
        for name, values in observe(
            0, scenario.initial_state[tank_id].get("temperature_k", 0)
        ).items()
    }
    component_channels[tank_id] = (
        storage.channels if stratified else CHANNELS
    ) + PUMP_CHANNELS
    manifest.update(
        result_metadata(plant.components, component_channels, weather=True)
    )
    manifest["results"][tank_id]["channels"]["solar_mass_flow_kg_per_s"][
        "kind"
    ] = "discrete"
    if stratified:
        for channel in (
            "charge_outlet_mean_temperature_k",
            "discharge_outlet_mean_temperature_k",
        ):
            manifest["results"][tank_id]["channels"][channel].update(
                kind="interval_mean", timing="interval_end"
            )
        for name in component_channels.keys() - {tank_id}:
            for spec in manifest["results"][name]["channels"].values():
                spec["timing"] = "interval_end"
                if spec["kind"] != "discrete":
                    spec["kind"] = "interval_mean"
        p = component.parameters
        n = p["layers"]
        manifest["results"][tank_id]["layers"] = {
            "channels": [f"layer_{i}_temperature_k" for i in range(n)],
            "heights_m": [(n - i - 0.5) * p["height_m"] / n for i in range(n)],
            "order": "top to bottom",
            "reference": "cell centres above storage bottom",
        }
    return TryRuntime(
        simulation,
        scope,
        tank,
        scenario,
        tank_id,
        boiler.parameters["efficiency"],
        interval,
        manifest,
        pump,
        storage,
    )
