# Bounded modular thermal reference

Run from the repository root:

```bash
uv run --locked enersyslab validate-modular examples/modular_thermal/charging.yaml
uv run --locked --extra tes-1d enersyslab simulate-modular examples/modular_thermal/charging.yaml --output /tmp/modular-charging
```

The CLI also runs `discharging.yaml`, `simultaneous.yaml`, `switching_c.yaml`
and `extended_c.yaml`. No Python changes or callback definitions are needed.
All fixtures are short synthetic 60 s scenarios, rather than yield forecasts.

| Entry | Demonstration |
| --- | --- |
| `charging.yaml` | Inverse controller A, storage charging, zero load flow |
| `discharging.yaml` | Solar disabled, prescribed 0.15 kg/s load flow and 2 kW demand |
| `simultaneous.yaml` | Independent solar/load flows, both physical headers active |
| `switching_c.yaml` | Controller C, 5 s ticks, solar off at 20 s, load starts at 35 s |
| `extended_c.yaml` | C; collector 12 m²; longer pipes; additional 3 m supply section; 1.5 m³/four-layer TES; changed demand |

`plant.yaml` contains component IDs, registered physical parameters, explicit
port connections, assembly roles and numerical groups. `controls_a.yaml` and
`controls_c.yaml` contain controller configuration, independent of plant design.
Entry points own initial state and piecewise-constant exogenous data. Temperature,
power and energy input/output use °C, kW and kWh; Python runtime values are SI.
Each pipe uses its own configured constant surrounding temperature. Ambient
scenario input applies to the collector. No weather preprocessing occurs at run
time.

The supported charge path is `pump → return pipe → quadratic collector → supply
pipe [→ optional supply pipe]`. It joins the hot/cold headers; the load and TES
complete the return paths. TES connections are physical bidirectional upper/lower
ports, with positive net charging into the upper port. Flow is prescribed by the
solar controller and independent scenario load-flow command; there is no pressure
solution. Setting equal controller minimum/maximum bounds prescribes solar flow.

Exactly two explicit numerical groups are supported: a root algebraic circuit
and a single TES interval owner. Iterative coupling is the reference default.
`explicit-single` requires an explicitly configured explicit TES method and an
actual single internal substep for every attempted interval; violations abort
without fallback or a committed trial. TES design fixes water properties, upwind
advection, point ports, no ground/exchanger dynamics and zero ambient loss. Native
PathSim owns scheduling and accepted-step lifecycle. The legacy production runtime,
D2 dynamic variants and joint multi-store assembly remain separate.

The load reuses the bounded heat-delivery model: power is derated when header
supply falls below `load_supply_temperature_deg_c`, and capped to avoid cooling
below `load_return_temperature_deg_c`. Insufficient delivery does not create
unphysical negative-temperature extraction; these short fixtures do not export a
full demand-service report. Stationary solar admission stops circulation below
the solar supply requirement, even when controller C requests warmup. No fluid or
absorber inventory exists in these stationary components.

The output directory contains a revalidatable engineering-unit configuration
snapshot and `modular_result.json`, including accepted times/dt and independent
interface/total balances. Component powers are integrated over their held accepted
intervals, consistently with TES interval means. Storage `net` is a closure claim
with zero external source energy, preventing storage exchange from being counted
twice. Work counts include rejected attempts. Tolerances are 1e-10 K for coupling
closure and 1e-3 J + 1e-8 times the appropriate energy scale for conservation.
Conservation alone does not establish temporal accuracy; choose communication
intervals appropriate to the intended experiment. There is no automatic solver
selection, topology partitioning or external LTE estimate.
