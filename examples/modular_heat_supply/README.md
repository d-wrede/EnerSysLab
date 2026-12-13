# Modular heat supply

Run the short synthetic reference from the repository root:

```sh
uv run --locked enersyslab validate-modular examples/modular_heat_supply/scenario.yaml
uv run --locked enersyslab simulate-modular examples/modular_heat_supply/scenario.yaml --output /tmp/modular-heat-supply
```

This assembly needs no TES extra. `modular_version: heat-supply-1` selects the
bounded lossless loop `network pump → lead → follower → substation → pump`.
Plant YAML declares physical components, identified water connections, layout
roles and one `interval/analytic` execution group. Controls declare the pump
owner, ordered cascade ownership, enable, temperature ceiling and hysteresis.
The scenario owns initial boiler modes and piecewise-constant demand/setpoint
inputs. All component identities are configurable; the existing cascade has
exactly two units with fixed lead order. They may have different designs.

The shared registry validates the unchanged `pellet_boiler_dynamic`,
`aggregate_heat_substation` and `prescribed_mass_flow` parameter contracts.
The station's heating-curve parameters remain part of that existing contract;
this reference supplies demand and supply setpoint explicitly, without using
weather or a building model. The design return temperature does not prescribe
actual primary return. Primary flow uses the station's existing bounded
operating-point calculation at the supply setpoint. Zero demand stops the pump;
positive demand selects 0.5–8 kg/s. There is no hydraulic pressure solution or
pump electricity model.

| Time (s) | Demand (kW) | Purpose |
| --- | ---: | --- |
| 0–43 | 150 | Lead startup, exact completion after 12 s, then single-unit duty |
| 43–92 | 400 | Follower startup for 17 s; lead retains actual available duty |
| 92–127 | 240 | Both stay on through staging hysteresis |
| 127–153 | 230 | Follower switches off at the existing off threshold |
| 153–178 | 20 | Below minimum: shutdown, no surplus or hidden heat sink |
| 178–203 | 79 | Below the cold restart threshold: remains off |
| 203–247 | 150 | Lead restarts |
| 247–289 | 1000 | Maximum flow, finite-UA and total boiler rating limit service |
| 289–310 | 0 | Standstill |

Both units have provisional 250/75 kW nominal/minimum ratings and 0.80/0.88
minimum/nominal efficiencies. Short **synthetic** startup times/energies
(12 s/0.1 kWh and 17 s/0.15 kWh) keep the example small. Production parameters
are unchanged. Fuel consumption is energy, not mass: no lower heating value
is assumed.

`modular_result.json` exports accepted interval endpoints and actual `dt_s`,
network supply/return/setpoint, flow, request, delivered/unmet/capacity powers,
commands, actual unit heat, serial inlet/outlet temperatures and endpoint modes,
startup counters/timers and cumulative useful/fuel/loss energies. Powers and
network temperatures represent the held interval operating point; a startup
crossing uses actual interval-mean water heat. Initial modes are recorded
separately at time zero. Saved units are °C, kW and kWh; Python values are SI.
`modular_configuration.json` is revalidatable through `SupplyConfiguration`.

At 7 s maximum step the example accepts 47 intervals, delivers 16.008333 kWh
and reports 9.409722 kWh unmet demand. Each boiler starts twice. Water, demand,
individual fuel and whole fuel-system balances must satisfy
`1e-3 J + 1e-8 * energy scale`. The network has no inventory or losses, so
boiler useful heat equals delivered station heat. Existing epsilon-NTU equations
allow direct stationary inversion here; neither a nonlinear loop nor a new
physical model is needed. Native PathSim owns time, event alignment and atomic
acceptance/discard. The analytic candidate has no independent LTE estimator.

See [the C3b report](../../docs/modular_heat_supply_c3b.md) for scope and checks.
