"""PathSim scheduling and auditable export for the two-field assembly."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pathsim import Connection, Simulation
from pathsim.events import Schedule
from pathsim.solvers import RKBS32

from enersyslab.component_roles import role_component
from enersyslab.config import Controls, read_yaml
from enersyslab.demand import load_demand
from enersyslab.models import heating_demand
from enersyslab.results import (
    channel_metadata,
    ground_energy_balance,
    result_metadata,
    write_manifest,
    write_restart_state,
    write_result_json,
    write_trace,
)
from enersyslab.simulation import AcceptedScope
from enersyslab.solar import load_solar, sha256
from enersyslab.weather import WeatherProvider


@dataclass
class RoutingRuntime:
    simulation: Simulation
    scope: AcceptedScope
    storage: object
    scenario: object
    manifest: dict
    interval: list

    def run(self):
        self.interval[0] = 0
        self.simulation.run(self.scenario.duration_s, reset=True)
        return self

    def export(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        times, data = self.scope.read()
        channels = self.storage.channels
        write_trace(
            directory / "ptes.csv",
            times,
            self.scope.step_sizes,
            channels,
            data,
        )

        def value(name, index=-1):
            return float(data[channels.index(name), index])

        def energy(name):
            return value(f"routing_{name}_energy_j")

        ptes_delta = value("stored_energy_j") - value("stored_energy_j", 0)
        buffer_delta = self.storage.buffer_model.capacity_j_per_k * (
            value("buffer_temperature_k") - value("buffer_temperature_k", 0)
        )
        if self.storage.stratified_buffer:
            buffer_delta = value("buffer_stored_energy_j") - value(
                "buffer_stored_energy_j", 0
            )
        checks = {
            "ptes": ptes_delta
            - energy("new_charge")
            + energy("ptes_discharge")
            + energy("ptes_loss"),
            "buffer": buffer_delta
            - energy("existing_charge")
            + energy("buffer_discharge")
            + energy("buffer_loss"),
            "network": energy("demand")
            - energy("existing_direct")
            - energy("new_direct")
            - energy("buffer_discharge")
            - energy("ptes_discharge")
            - energy("pellet")
            - energy("unmet"),
            "system": ptes_delta
            + buffer_delta
            - energy("existing_charge")
            - energy("new_charge")
            - energy("existing_direct")
            - energy("new_direct")
            - energy("pellet")
            + energy("delivered")
            + energy("buffer_loss")
            + energy("ptes_loss"),
        }
        if self.storage.stratified_buffer:
            checks["buffer_charge_interface"] = value(
                "buffer_charge_flow_energy_j"
            ) - energy("existing_charge")
            checks["buffer_discharge_interface"] = value(
                "buffer_discharge_flow_energy_j"
            ) + energy("buffer_discharge")
        if self.storage.pipe_names:
            losses = sum(energy(f"{n}_loss") for n in self.storage.pipe_names)
            checks["solar_pipes"] = (
                energy("new_collector")
                - losses
                - energy("new_direct")
                - energy("new_charge")
            )
            if "collectors" in self.storage.plant.components:
                checks["solar_pipes"] -= energy("existing_charge")
            checks["system"] += checks["solar_pipes"] * -1
        tolerance = 1e-3 + 1e-8 * max(
            energy("demand"), energy("new_charge"), energy("existing_charge")
        )
        balances = {
            k: dict(
                residual_j=v,
                tolerance_j=tolerance,
                within_tolerance=abs(v) <= tolerance,
            )
            for k, v in checks.items()
        }
        ground = ground_energy_balance({c: value(c) for c in channels})
        if ground is not None:
            balances["ground"] = ground
        write_restart_state(
            directory,
            {
                "ptes": self.storage.restart_state(),
                "buffer": (
                    self.storage.buffer_storage.restart_state()
                    if self.storage.stratified_buffer
                    else {
                        "temperature_deg_c": float(
                            self.storage.buffer_temperature - 273.15
                        )
                    }
                ),
            },
        )
        # Per-interval invariant gates expose cancellation in annual totals.
        rates = {
            name: np.diff(data[channels.index(f"routing_{name}_energy_j")])
            / np.diff(times)
            for name in (
                "existing_direct",
                "new_direct",
                "demand",
                "existing_charge",
                "new_charge",
                "buffer_discharge",
                "ptes_discharge",
                "pellet",
                "unmet",
            )
        }
        excess = float(
            np.max(
                rates["existing_direct"]
                + rates["new_direct"]
                - rates["demand"]
            )
        )
        discrepancy = value("charge_interface_absolute_energy_j") + value(
            "discharge_interface_absolute_energy_j"
        )
        balances["ptes_interface"] = dict(
            residual_j=discrepancy,
            tolerance_j=tolerance,
            within_tolerance=discrepancy <= tolerance,
        )
        if self.storage.stratified_buffer:
            discrepancy = value(
                "buffer_charge_interface_absolute_energy_j"
            ) + value("buffer_discharge_interface_absolute_energy_j")
            balances["buffer_interface"] = dict(
                residual_j=discrepancy,
                tolerance_j=tolerance,
                within_tolerance=discrepancy <= tolerance,
            )
        balances["direct_limit"] = dict(
            residual_w=max(0.0, excess), within_tolerance=excess <= 1e-5
        )
        balances["nonnegative"] = dict(
            within_tolerance=bool(
                all(np.min(v) >= -1e-5 for v in rates.values())
            )
        )
        summary = {
            k: energy(k) / 3.6e9
            for k in (
                "existing_direct",
                "new_direct",
                "existing_charge",
                "new_charge",
                "buffer_discharge",
                "ptes_discharge",
                "pellet",
                "demand",
                "delivered",
                "unmet",
                "buffer_loss",
                "ptes_loss",
            )
        }
        summary.update(
            non_boiler_network=(energy("delivered") - energy("pellet"))
            / 3.6e9,
            ptes_inventory_change=ptes_delta / 3.6e9,
            buffer_inventory_change=buffer_delta / 3.6e9,
            initial_layers_deg_c=[
                value(f"layer_{i}_temperature_k", 0) - 273.15
                for i in range(self.storage.parameters["layers"])
            ],
            final_layers_deg_c=[
                value(f"layer_{i}_temperature_k") - 273.15
                for i in range(self.storage.parameters["layers"])
            ],
            ptes_mean_min_deg_c=float(np.min(data[0]) - 273.15),
            ptes_mean_max_deg_c=float(np.max(data[0]) - 273.15),
            buffer_initial_deg_c=value("buffer_temperature_k", 0) - 273.15,
            buffer_final_deg_c=value("buffer_temperature_k") - 273.15,
            solar_share_percent=100
            * (energy("delivered") - energy("pellet"))
            / energy("demand")
            if energy("demand")
            else 0,
            energy_unit="MWh",
            accepted_intervals=len(times) - 1,
            final_time_s=float(times[-1]),
        )
        from enersyslab.heat_origin import ATTRIBUTION

        summary["origin_accounting"] = ATTRIBUTION
        # Explicit receiver/function names alongside legacy result keys.
        summary.update(
            solar_network=summary["non_boiler_network"],
            solar_buffer_charge=summary["existing_charge"],
            solar_ptes_charge=summary["new_charge"],
            solar_direct=summary["existing_direct"] + summary["new_direct"],
        )
        if energy("demand") > 0:
            summary["solar_thermal_demand_coverage_percent"] = (
                100 * summary["solar_network"] / summary["demand"]
            )
        summary["pipes"] = {}
        cp = self.storage.buffer_model.specific_heat_j_per_kg_k
        for name in self.storage.pipe_names:
            names = [
                "inlet_temperature_k",
                "outlet_temperature_k",
                "mass_flow_kg_per_s",
                "loss_power_w",
            ]
            pipe_data = [data[channels.index(f"{name}_{q}")] for q in names]
            loss_energy = data[channels.index(f"routing_{name}_loss_energy_j")]
            write_trace(
                directory / f"{name}.csv",
                times,
                self.scope.step_sizes,
                names + ["loss_energy_j"],
                [*pipe_data, loss_energy],
            )
            summary["pipes"][name] = dict(
                maximum_mass_flow_kg_per_s=float(np.max(pipe_data[2])),
                cumulative_loss_j=energy(f"{name}_loss"),
                cumulative_loss_mwh=energy(f"{name}_loss") / 3.6e9,
            )
            residual = (
                pipe_data[2] * cp * (pipe_data[0] - pipe_data[1])
                - pipe_data[3]
            )
            balances[name] = dict(
                maximum_enthalpy_residual_w=float(np.max(np.abs(residual))),
                within_tolerance=bool(
                    np.all(np.isfinite(residual))
                    and np.all(np.abs(residual) < 1e-5)
                ),
            )
        summary["boilers"] = {}
        for name in self.storage.boiler_names:
            quantities = [
                *self.storage.boiler_states[0].__dataclass_fields__,
                "heat_power_w",
            ]
            values = [data[channels.index(f"{name}_{q}")] for q in quantities]
            write_trace(
                directory / f"{name}.csv",
                times,
                self.scope.step_sizes,
                quantities,
                values,
            )
            result = {q: value(f"{name}_{q}") for q in quantities}
            result["starts"] = int(result["starts"])
            result["mode"] = int(result["mode"])
            result.update(energy_unit="J", time_unit="s")
            residual = (
                result["fuel_energy_j"]
                - result["useful_energy_j"]
                - result["start_loss_energy_j"]
                - result["combustion_loss_energy_j"]
            )
            fuel_tolerance = 1e-3 + 1e-8 * result["fuel_energy_j"]
            balances[name] = dict(
                residual_j=residual,
                tolerance_j=fuel_tolerance,
                within_tolerance=abs(residual) <= fuel_tolerance,
            )
            summary["boilers"][name] = result
        if self.storage.boiler_names:
            residual = sum(
                v["useful_energy_j"] for v in summary["boilers"].values()
            ) - energy("pellet")
            balances["pellet_water"] = dict(
                residual_j=residual,
                tolerance_j=tolerance,
                within_tolerance=abs(residual) <= tolerance,
            )
            fuel = sum(v["fuel_energy_j"] for v in summary["boilers"].values())
            boiler_losses = sum(
                v["start_loss_energy_j"] + v["combustion_loss_energy_j"]
                for v in summary["boilers"].values()
            )
            residual = (
                checks["system"] + energy("pellet") - fuel + boiler_losses
            )
            fuel_tolerance = 1e-3 + 1e-8 * max(fuel, energy("demand"))
            balances["fuel_system"] = dict(
                residual_j=residual,
                tolerance_j=fuel_tolerance,
                within_tolerance=abs(residual) <= fuel_tolerance,
            )
        if self.storage.has_substation:
            from enersyslab.adapters.solar_routing import NETWORK_OBSERVATIONS
            from enersyslab.substation import substation

            station = substation(self.storage.plant.components["consumers"])
            names = [n.removeprefix("network_") for n in NETWORK_OBSERVATIONS]
            values = [data[channels.index(n)] for n in NETWORK_OBSERVATIONS]
            write_trace(
                directory / "consumers.csv",
                times,
                self.scope.step_sizes,
                names,
                values,
            )
            supply, returned, flow, delivered, demand, unmet, capacity = (
                values[:7]
            )
            deficit = data[
                channels.index("network_supply_deficit_temperature_k")
            ]
            summary["unmet_heat_kwh"] = energy("unmet") / 3.6e6
            summary["supply_below_setpoint_time_s"] = float(
                np.sum(
                    np.diff(times) * ((flow[1:] > 0) & (deficit[1:] > 1e-6))
                )
            )
            expected = np.array(
                [
                    station.evaluate(t, m, cp, d)[1:]
                    for t, m, d in zip(supply, flow, demand, strict=True)
                ]
            )
            residuals = np.array(
                [
                    flow * cp * (supply - returned) - delivered,
                    delivered - expected[:, 0],
                    unmet - expected[:, 1],
                    capacity - expected[:, 2],
                    demand - delivered - unmet,
                ]
            )
            maximum = float(np.max(np.abs(residuals[:, 1:])))
            balances["substation"] = dict(
                maximum_residual_w=maximum,
                tolerance_w=1e-5,
                within_tolerance=bool(
                    np.all(np.isfinite(residuals)) and maximum <= 1e-5
                ),
            )
            pump = role_component(self.storage.plant, "load_pump").parameters
            minimum = pump.get("minimum_mass_flow_kg_per_s")
            maximum = pump.get("maximum_mass_flow_kg_per_s")
            if minimum is None:
                minimum = maximum = pump["mass_flow_kg_per_s"]
            active = demand[1:] > 0
            balances["network_pump"] = dict(
                minimum_mass_flow_kg_per_s=minimum,
                maximum_mass_flow_kg_per_s=maximum,
                within_tolerance=bool(
                    np.all(flow[1:][~active] == 0)
                    and np.all(flow[1:][active] >= minimum - 1e-10)
                    and np.all(flow[1:][active] <= maximum + 1e-10)
                ),
            )
        RATES = self.storage.rate_names
        from enersyslab.adapters.solar_routing import OBSERVATIONS

        dispatch = np.zeros((len(RATES), len(times)))
        for i, name in enumerate(RATES):
            dispatch[i, 1:] = np.diff(
                data[channels.index(f"routing_{name}_energy_j")]
            ) / np.diff(times)
        write_trace(
            directory / "thermal_dispatch.csv",
            times,
            self.scope.step_sizes,
            [f"{n}_power_w" for n in RATES],
            dispatch,
        )
        write_trace(
            directory / "solar_control.csv",
            times,
            self.scope.step_sizes,
            list(OBSERVATIONS),
            [data[channels.index(n)] for n in OBSERVATIONS],
        )
        buffer_extra = [
            c
            for c in self.storage.buffer_channels
            if c not in ("buffer_mean_temperature_k", "buffer_loss_energy_j")
        ]
        write_trace(
            directory / "buffer.csv",
            times,
            self.scope.step_sizes,
            [
                "mean_temperature_k",
                "charge_energy_j",
                "discharge_energy_j",
                "loss_energy_j",
                *[c.removeprefix("buffer_") for c in buffer_extra],
            ],
            [
                data[channels.index(n)]
                for n in (
                    "buffer_temperature_k",
                    "routing_existing_charge_energy_j",
                    "routing_buffer_discharge_energy_j",
                    "routing_buffer_loss_energy_j",
                    *buffer_extra,
                )
            ],
        )
        for name, content in [
            ("energy_balance", balances),
            ("routing_summary", summary),
        ]:
            write_result_json(directory / f"{name}.json", content)
        write_manifest(directory, self.manifest)
        return balances


def build_routing_simulation(plant, scenario):
    try:
        from enersyslab.adapters.solar_routing import RoutedStorage
    except ModuleNotFoundError as exc:
        if exc.name != "thermal_energy_storage_model":
            raise
        raise ValueError(
            "Two-field PTES requires uv run --extra tes-1d"
        ) from exc
    controls = Controls.model_validate(read_yaml(Path(scenario.controls)))
    controls.validate_for(plant)
    weather = WeatherProvider.from_csv(scenario.weather.weather_csv)
    solar = load_solar(
        Path(scenario.weather.solar_csv),
        weather,
        Path(scenario.weather.weather_csv),
    )
    demand = (
        load_demand(scenario.demand_csv, len(weather.hours))
        if (scenario.demand_csv)
        else None
    )
    interval = [0]

    def forcing(time):
        ambient = weather.at(
            min(time, weather.duration_s - 1e-6)
        ).temperature_k
        if demand:
            row = demand[interval[0]]
            heat, supply, returned = (
                row.demand_power_w,
                row.supply_temperature_k,
                row.return_temperature_k,
            )
        else:
            parameters = plant.components["consumers"].parameters
            heat, supply = heating_demand(parameters, ambient)
            returned = parameters["return_temperature_k"]
        return ambient, solar[interval[0]], heat, supply, returned

    def switch(time):
        interval[0] = min(round(time / 3600), len(solar) - 1)

    storage = RoutedStorage(plant, scenario, controls, forcing)
    scope = AcceptedScope()
    options = scenario.solver
    simulation = Simulation(
        [storage, scope],
        [
            Connection(
                storage[list(range(len(storage.channels)))],
                scope[list(range(len(storage.channels)))],
            )
        ],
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
    root = Path(__file__).resolve().parents[2]
    files = [
        *scenario._source_files,
        Path(scenario.controls),
        Path(scenario.weather.weather_csv),
        Path(scenario.weather.solar_csv),
        root / "uv.lock",
    ]
    if scenario.demand_csv:
        files.append(Path(scenario.demand_csv))
    files += sorted((root / "src/enersyslab").glob("*.py"))
    files += sorted((root / "src/enersyslab/adapters").glob("*.py"))
    manifest = dict(
        plant=plant.model_dump(by_alias=True),
        scenario=scenario.model_dump(),
        controls=controls.model_dump(),
        hashes={str(p.resolve()): sha256(p) for p in files},
        channels={c: channel_metadata(c) for c in storage.channels},
        timing="Native accepted endpoints; cumulative energies in kWh; "
        "buffer control and weather held at interval start",
    )
    manifest.update(
        result_metadata(
            plant.components,
            {
                "ptes": storage.channels,
                "buffer": [
                    "mean_temperature_k",
                    "charge_energy_j",
                    "discharge_energy_j",
                    "loss_energy_j",
                    *[
                        c.removeprefix("buffer_")
                        for c in storage.buffer_channels
                        if c
                        not in (
                            "buffer_mean_temperature_k",
                            "buffer_loss_energy_j",
                        )
                    ],
                ],
            },
            weather=True,
        )
    )
    for name in storage.pipe_names:
        names = [
            "inlet_temperature_k",
            "outlet_temperature_k",
            "mass_flow_kg_per_s",
            "loss_power_w",
            "loss_energy_j",
        ]
        manifest["results"][name] = dict(
            file=f"{name}.csv",
            model=plant.components[name].model,
            channels={
                q: dict(channel_metadata(q), timing="interval_end")
                for q in names
            },
        )
    if storage.has_substation:
        from enersyslab.adapters.solar_routing import NETWORK_OBSERVATIONS

        manifest["results"]["consumers"] = dict(
            file="consumers.csv",
            model=plant.components["consumers"].model,
            channels={
                n.removeprefix("network_"): dict(
                    channel_metadata(n), timing="interval_end"
                )
                for n in NETWORK_OBSERVATIONS
            },
        )
    for name in storage.boiler_names:
        names = [
            *storage.boiler_states[0].__dataclass_fields__,
            "heat_power_w",
        ]
        manifest["results"][name] = dict(
            file=f"{name}.csv",
            model=plant.components[name].model,
            channels={
                q: dict(
                    channel_metadata(q),
                    timing=(
                        "interval_mean"
                        if q == "heat_power_w"
                        else "interval_end"
                    ),
                )
                for q in names
            },
            modes={"0": "off", "1": "starting", "2": "running"},
        )
    return RoutingRuntime(
        simulation, scope, storage, scenario, manifest, interval
    )
