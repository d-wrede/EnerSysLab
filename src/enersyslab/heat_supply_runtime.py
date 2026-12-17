"""PathSim lifecycle adapter for the bounded modular heat-supply assembly."""

import json
from bisect import bisect_right
from dataclasses import asdict, dataclass
from math import isfinite
from pathlib import Path

from pathsim.blocks import Block

from enersyslab.heat_supply import supply_interval
from enersyslab.heat_supply_config import SupplyConfiguration
from enersyslab.input_events import input_events
from enersyslab.pellet import BoilerState
from enersyslab.substation import substation
from enersyslab.units import convert_document


def _gate(residual, scale, name, *, numerical_budget_j=0.0):
    tolerance = 1e-3 + 1e-8 * abs(scale) + numerical_budget_j
    if not abs(residual) <= tolerance:
        raise ValueError(f"Heat supply {name} balance failed")
    return {"residual_j": residual, "tolerance_j": tolerance}


class SupplyCoordinator(Block):
    """One analytic execution group, distinct from physical/controller APIs.

    All RK stages reuse one private interval candidate. Event rejection and
    LTE rejection discard it. Only native accepted sampling commits counters,
    boiler states, water/fuel ledgers and interval observations together.
    """

    requires_candidate = True

    def __init__(self, config):
        super().__init__()
        self.initial_value = 0.0
        self.config = config
        p, a = config.plant, config.plant.layout
        self.parameters = tuple(p.components[n].parameters for n in a.boilers)
        self.pump = p.components[a.pump].parameters
        self.station = substation(p.components[a.load])
        self.cp = p.media[p.components[a.load].medium].specific_heat_j_per_kg_k
        epochs = [f.time_s for f in config.scenario.inputs[1:]]
        self.events = input_events(epochs)
        self.reset()

    def __len__(self):
        return 0

    def reset(self):
        super().reset()
        a, s = self.config.plant.layout, self.config.scenario
        self.states = tuple(
            BoilerState(**s.initial_state[n].model_dump()) for n in a.boilers
        )
        self.time_s = 0.0
        self.pending = None
        from enersyslab.result_processing import AcceptedJournal

        previous = getattr(self, "rows", None)
        if isinstance(previous, AcceptedJournal):
            previous.close()
        self.rows = (
            [] if s.result_export.profile == "full" else AcceptedJournal()
        )
        self.delivered_energy_j = 0.0
        self.unmet_energy_j = 0.0
        self.demand_energy_j = 0.0
        self.water_absolute_residual_j = 0.0

    def buffer(self, dt):
        super().buffer(dt)
        self.pending = None

    def revert(self):
        super().revert()
        self.discard_pending()

    def discard_pending(self):
        self.pending = None

    def step(self, t, dt):
        if self.pending is not None:
            return True, 0.0, None
        inputs = self.config.scenario.inputs
        forcing = inputs[
            bisect_right([f.time_s for f in inputs], self.time_s + 1e-9) - 1
        ]
        candidate, observation = supply_interval(
            self.station,
            self.pump,
            self.parameters,
            self.states,
            self.config.controls.cascade,
            forcing,
            self.cp,
            dt,
        )
        water = dt * (
            observation.boiler_heat_power_w - observation.delivered_power_w
        )
        self.pending = (self.time_s + dt, dt, candidate, observation, water)
        return True, 0.0, None

    def prepare_sample(self, t, dt):
        if self.pending is None:
            return
        end, interval, candidate, observation, water = self.pending
        if (
            not all(isfinite(v) for v in (end, interval, t, dt))
            or dt <= 0
            or abs(end - self.time_s - dt) > 1e-8
            or abs(end - t) > 1e-8
            or abs(interval - dt) > 1e-8
        ):
            raise ValueError("Heat supply and PathSim endpoint times differ")
        values = [
            *asdict(observation).values(),
            *candidate.commands_w,
            *candidate.powers_w,
            *(v for state in candidate.states for v in asdict(state).values()),
        ]
        if not all(isfinite(v) for v in values):
            raise ValueError("Nonfinite heat supply candidate")
        o = observation
        water = dt * (o.boiler_heat_power_w - o.delivered_power_w)
        _gate(water, dt * o.boiler_heat_power_w, "water")
        _gate(
            dt
            * (
                o.mass_flow_kg_per_s
                * self.cp
                * (o.supply_temperature_k - o.return_temperature_k)
                - o.delivered_power_w
            ),
            dt * o.delivered_power_w,
            "station enthalpy",
        )
        _gate(
            dt * (o.demand_power_w - o.delivered_power_w - o.unmet_power_w),
            dt * o.demand_power_w,
            "demand",
        )
        for previous, state, power in zip(
            self.states, candidate.states, candidate.powers_w, strict=True
        ):
            _gate(
                state.useful_energy_j - previous.useful_energy_j - dt * power,
                dt * power,
                "boiler water",
            )
            _gate(
                state.fuel_energy_j
                - state.useful_energy_j
                - state.start_loss_energy_j
                - state.combustion_loss_energy_j,
                state.fuel_energy_j,
                "fuel",
            )
        inlet = observation.return_temperature_k
        boilers = {}
        for name, state, command, power in zip(
            self.config.plant.layout.boilers,
            candidate.states,
            candidate.commands_w,
            candidate.powers_w,
            strict=True,
        ):
            outlet = (
                inlet + power / (observation.mass_flow_kg_per_s * self.cp)
                if observation.mass_flow_kg_per_s
                else inlet
            )
            boilers[name] = dict(
                **asdict(state),
                command_power_w=command,
                heat_power_w=power,
                inlet_temperature_k=inlet,
                outlet_temperature_k=outlet,
            )
            inlet = outlet
        row = dict(time_s=t, dt_s=dt, **asdict(observation), boilers=boilers)
        from enersyslab.result_processing import AcceptedJournal

        if isinstance(self.rows, AcceptedJournal):
            row = self.rows.stage(row)
        return (
            candidate.states,
            t,
            self.delivered_energy_j + dt * observation.delivered_power_w,
            self.unmet_energy_j + dt * observation.unmet_power_w,
            self.demand_energy_j + dt * observation.demand_power_w,
            self.water_absolute_residual_j + abs(water),
            row,
        )

    def install_sample(self, ready):
        if ready is None:
            return
        (
            self.states,
            self.time_s,
            self.delivered_energy_j,
            self.unmet_energy_j,
            self.demand_energy_j,
            self.water_absolute_residual_j,
            row,
        ) = ready
        from enersyslab.result_processing import AcceptedJournal

        if isinstance(self.rows, AcceptedJournal):
            self.rows.commit(row)
        else:
            self.rows.append(row)
        self.pending = None

    def sample(self, t, dt):
        self.install_sample(self.prepare_sample(t, dt))

    def fingerprint(self):
        return (
            self.states,
            self.time_s,
            self.delivered_energy_j,
            self.unmet_energy_j,
            self.demand_energy_j,
            self.water_absolute_residual_j,
            len(self.rows),
            repr(self.rows[-1]) if self.rows else None,
        )


@dataclass
class SupplyRuntime:
    config: SupplyConfiguration
    simulation: object
    coordinator: SupplyCoordinator

    def run(self):
        self.simulation.run(self.config.scenario.duration_s, reset=True)
        return self.result()

    def result(self):
        b = self.coordinator
        useful = sum(s.useful_energy_j for s in b.states)
        fuel = sum(s.fuel_energy_j for s in b.states)
        loss = sum(
            s.start_loss_energy_j + s.combustion_loss_energy_j
            for s in b.states
        )
        balances = {
            "water": _gate(
                useful - b.delivered_energy_j, useful, "water total"
            ),
            "fuel_system": _gate(
                fuel - b.delivered_energy_j - loss, fuel, "fuel total"
            ),
            "demand": _gate(
                b.demand_energy_j - b.delivered_energy_j - b.unmet_energy_j,
                b.demand_energy_j,
                "demand total",
            ),
        }
        for name, state in zip(
            self.config.plant.layout.boilers, b.states, strict=True
        ):
            balances[f"{name}.fuel"] = _gate(
                state.fuel_energy_j
                - state.useful_energy_j
                - state.start_loss_energy_j
                - state.combustion_loss_energy_j,
                state.fuel_energy_j,
                f"{name} fuel total",
            )
        return dict(
            result_version="2.0",
            passed=True,
            accepted_intervals=len(b.rows),
            rejected_attempts=sum(not a[0] for a in self.simulation.attempts),
            balance_residual_j=useful - b.delivered_energy_j,
            balances=balances,
            water_absolute_residual_j=b.water_absolute_residual_j,
            delivered_energy_j=b.delivered_energy_j,
            unmet_energy_j=b.unmet_energy_j,
            demand_energy_j=b.demand_energy_j,
            boilers={
                name: asdict(state)
                for name, state in zip(
                    self.config.plant.layout.boilers, b.states, strict=True
                )
            },
            timing=(
                "interval_end; powers are interval means; "
                "modes are endpoint states"
            ),
            boiler_modes={"off": 0, "starting": 1, "running": 2},
            initial_time_s=0.0,
            initial_state={
                name: state.model_dump()
                for name, state in self.config.scenario.initial_state.items()
            },
            intervals=b.rows.copy() if isinstance(b.rows, list) else [],
        )

    def export(self, output):
        from enersyslab.result_processing import check_export_directory

        check_export_directory(output, self.config.scenario.result_export)
        result = self.run()
        path = Path(output)
        path.mkdir(parents=True, exist_ok=True)
        snapshot = convert_document(self.config.model_dump())
        for section in ("plant", "controls", "scenario"):
            snapshot[section]["schema_version"] = "0.2"
        (path / "modular_configuration.json").write_text(
            json.dumps(snapshot, indent=2) + "\n"
        )
        # Component identifiers can themselves end in a unit suffix. Convert
        # values independently so arbitrary boiler names survive export.
        portable = convert_document(
            {
                k: v
                for k, v in result.items()
                if k not in ("boilers", "intervals")
            }
        )
        portable["boilers"] = {
            name: convert_document(state)
            for name, state in result["boilers"].items()
        }
        portable["intervals"] = []
        for row in result["intervals"]:
            converted = convert_document(
                {k: v for k, v in row.items() if k != "boilers"}
            )
            converted["boilers"] = {
                name: convert_document(state)
                for name, state in row["boilers"].items()
            }
            portable["intervals"].append(converted)
        (path / "modular_result.json").write_text(
            json.dumps(portable, indent=2) + "\n"
        )
        from enersyslab.modular_results import export_reference

        export_reference(self, result, path)
        return result


def build_supply_assembly(configuration):
    """Contribute an analytic subproblem; the plant owns its PathSim graph."""
    from enersyslab.plant_runtime import AssemblyRuntime

    config = SupplyConfiguration.model_validate(configuration.model_dump())
    coordinator = SupplyCoordinator(config)
    return AssemblyRuntime(
        SupplyRuntime(config, None, coordinator),
        [coordinator],
        [],
        (coordinator,),
        coordinator.fingerprint,
    )


def build_heat_supply(configuration):
    """Compatibility entry point using the shared plant builder."""
    from enersyslab.modular_runtime import build_modular

    return build_modular(configuration)
