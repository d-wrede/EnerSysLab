"""PathSim adapter for weather-driven, reduced prescribed-flow circuits."""

import csv
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pathsim import Connection, Simulation
from pathsim.blocks import ODE
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.config import Controls, read_yaml
from enersyslab.models import MixedWaterTank
from enersyslab.simulation import AcceptedScope, _flows
from enersyslab.solar import load_solar, sha256
from enersyslab.thermal import circuit_paths, circuit_powers
from enersyslab.weather import WeatherProvider

CHANNELS = [
    "temperature_k",
    "solar_energy_j",
    "boiler_energy_j",
    "demand_energy_j",
    "delivered_energy_j",
    "unmet_energy_j",
    "loss_energy_j",
    "incident_energy_j_per_m2",
]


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

    def run(self):
        self.interval[0] = 0
        self.manifest["solver_statistics"] = self.simulation.run(
            self.scenario.duration_s, reset=True
        )
        return self

    def export(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        times, data = self.scope.read()
        with (directory / f"{self.tank_id}.csv").open(
            "w", newline=""
        ) as stream:
            writer = csv.writer(stream)
            writer.writerow(["time_s", "dt_s", *CHANNELS])
            writer.writerows(
                zip(times, self.scope.step_sizes, *data, strict=True)
            )
        delta = self.tank.capacity_j_per_k * (data[0, -1] - data[0, 0])
        solar, boiler, demand, delivered, unmet, loss, incident = data[1:, -1]
        residual = delta - solar - boiler + delivered + loss
        demand_residual = demand - delivered - unmet
        tolerance = 1e-3 + 1e-8 * max(
            abs(delta), solar, boiler, delivered, abs(loss)
        )
        balance = dict(
            zip(CHANNELS[1:], map(float, data[1:, -1]), strict=True)
        )
        balance.update(
            stored_energy_change_j=float(delta),
            boiler_fuel_energy_j=float(boiler / self.efficiency),
            residual_j=float(residual),
            demand_residual_j=float(demand_residual),
            tolerance_j=float(tolerance),
            within_tolerance=bool(
                max(abs(residual), abs(demand_residual)) <= tolerance
            ),
        )
        balances = {self.tank_id: balance}
        (directory / "energy_balance.json").write_text(
            json.dumps(balances, indent=2) + "\n"
        )
        (directory / "manifest.json").write_text(
            json.dumps(self.manifest, indent=2) + "\n"
        )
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
    component = plant.components[tank_id]
    tank = MixedWaterTank(
        **component.parameters, **plant.media[component.medium].model_dump()
    )
    flows = _flows(plant)
    interval = [0]

    def rhs(state, inputs, time):
        # Only the radiation index changes at accepted PathSim events. Endpoint
        # stages finish with the old interval; the next step sees the new one.
        ambient = (
            weather.hours[-1].temperature_k
            if time >= weather.duration_s
            else weather.at(time).temperature_k
        )
        powers, streams = circuit_powers(
            plant, paths, owners, flows, state[0], ambient, solar[interval[0]]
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
            ]
        )

    def switch(time):
        interval[0] = min(round(time / 3600), len(solar) - 1)

    state = np.zeros(8)
    state[0] = scenario.initial_state[tank_id]["temperature_k"]
    ode = ODE(rhs, state)
    scope = AcceptedScope()
    options = scenario.solver
    simulation = Simulation(
        [ode, scope],
        [Connection(ode[i], scope[i]) for i in range(8)],
        events=[
            Schedule(
                t_start=3600,
                t_period=3600,
                t_end=scenario.duration_s,
                func_act=switch,
            )
        ],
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
    files += scenario._source_files
    files += sorted((root / "src/enersyslab").glob("*.py"))
    for path in (
        Path(scenario.weather.weather_csv).with_name("metadata.json"),
        Path(scenario.weather.solar_csv).with_suffix(".metadata.json"),
    ):
        if path.exists():
            files.append(path)
    manifest = {
        "plant": plant.model_dump(by_alias=True),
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
            "mixed storage",
            "prescribed flow; ideal pipes",
            "instantaneous local control",
            "no boiler transients; no collector thermal capacity",
        ],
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
    )
