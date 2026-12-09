# Solar70 network supply and boiler request investigation

Investigated on 2026-12-09. Scope: the current `direct_buffer_ptes` assembly
with `aggregate_heat_substation` and the dynamic two-boiler cascade. Runtime
behavior was unchanged in that investigation; the correction and acceptance
evidence are recorded at the end of this document. Six characterization cases were added to
`tests/test_pellet_cascade.py::test_solar70_supply_setpoint_diagnosis`.

## Finding

The saved replay is consistent with the simulation. The network balance
enforces delivered heat, but does **not** enforce the configured 60 °C supply
temperature. At fixed primary flow, the substation can meet the requested heat
at lower supply temperature. Its return solver then accepts that operating
point, and storage can leave a zero residual boiler request. This is inconsistent
with treating 60 °C as an operating supply setpoint/minimum, although it matches
the currently documented load-based balance in `architecture.md` under
"Aggregate finite-UA heat substation" and "Dynamic pellet boilers and cascade".

## Saved-run evidence

Source: local `results/tempelhof_solar_70/year-6/`, including the embedded
gzip/base64 JSON in `replay.html`, native `consumers.csv`, `ptes.csv`,
`buffer.csv`, `thermal_dispatch.csv`, `boiler.csv`, and `boiler_2.csv`.
The quoted rounded values match replay grid times 8475300, 8476200 and
8477100 s: 9 April 2015, 02:15, 02:30 and 02:45 in the replay's fixed-MEZ
TRY display calendar. This is an identification from the supplied readings;
no explicit timestamp was supplied with the task.

At **8475300 s**:

| Signal | Native value |
| --- | ---: |
| Supply after both serial boilers / consumer inlet | 45.0909616404 °C |
| Primary network return | 39.9696794532 °C |
| Primary network mass flow | 8.000000 kg/s |
| Requested consumer heat | 171.255676338 kW |
| Delivered consumer heat | 171.255676338 kW |
| Unmet consumer heat | 0 kW |
| Substation available capacity at actual supply | 268.007492115 kW |
| PTES top, endpoint state | 46.9436006788 °C |
| PTES discharge outlet, preceding interval mean | 46.9453085483 °C |
| Buffer, endpoint state | 41.8632003326 °C |
| PTES heat to network | 171.255676338 kW |
| Buffer heat to network | 0 kW |
| Direct solar / solar charging / collector yield | 0 / 0 / 0 kW |
| Boiler 1 / boiler 2 actual water heat | 0 / 0 kW |
| Boiler 1 / boiler 2 mode | 0 / 0 (off) |
| Boiler 1 / boiler 2 remaining startup time | 0 / 0 s |
| Boiler 1 / boiler 2 cumulative starts | 55 / 6 |

Both boiler useful-energy counters remain unchanged in the following 75 s
interval. Thus the zero power is neither a running startup nor a display error.
Native boiler files do not record requests. The final request is **reconstructed**
from the routing equation and confirmed by the targeted case: network target
171.255676338 kW minus PTES 171.255676338 kW leaves **0 kW**, and the cascade
commands **(0, 0) kW**. These are inferred commands, not saved request channels.

The replay's 15-minute heat values are differences of resampled cumulative
energies (`src/enersyslab/replay.py:61`, `:102`). Native dispatch values also
come from cumulative energies, hence the approximately 4.4e-7 W rounding
difference from `consumers.csv`. Temperatures are interpolated state channels
(`replay.py:164`). At this grid edge the consumer readings equal native values.
The viewer uses total cascade water heat, and the final boiler's missing outlet
channel falls back to consumer supply (`viewer/src/Scene.tsx:37`, `:151`, `:156`).
It does not show individual requests or distinguish off from starting.

## Setpoint and control path

1. `projects/schloss_tempelhof/inputs/tempelhof_solar_70.yaml:17` specifies
   60 °C. Offline preparation writes 333.15 K into the hourly demand CSV
   (`scripts/prepare_tempelhof_solar_70.py:77`). The scenario references that
   CSV. The plant's fallback minimum/design supply temperatures are also 60 °C.
2. `src/enersyslab/routing_simulation.py:412` reads the demand row's heat,
   supply and reference return. `adapters/solar_routing.py:185` passes supply
   to `route_substation_network`. For the substation, the CSV return does not
   impose primary return: that return is solved from the exchanger balance.
3. `solar_routing.py:814` selects **8 kg/s whenever demand is positive**,
   otherwise zero. There is no temperature/load modulation of the network
   mass flow in this assembly. The separate `house_supply_command`
   (`controllers.py:46`) is not called here. `mixing_bypass: true` does not
   select that controller in this routed substation path. Actual PTES injection
   can be throttled independently of the 8 kg/s network circulation.
4. `solar_routing.py:821` evaluates the station at 60 °C to obtain target heat
   and a candidate upper return bound. The target heat is capped by requested
   consumer heat (`substation.py:52`). At the observed load it is 171.256 kW.
5. Storage contributions are capped by that heat target, local temperature
   lifts and discharge limits (`solar_routing.py:738`). At the accepted return,
   the buffer is below the return plus the configured 2 K discharge margin:
   41.863 < 41.970 °C. It contributes nothing. PTES can provide the full target;
   the ideal exchanger/bypass limits its output to demand, so the resulting
   mixed network supply can be cooler than the PTES outlet.
6. The cascade request is `min(left, temperature_headroom_to_80_C)`
   (`solar_routing.py:861`). The 80 °C value is a safety ceiling, not the
   60 °C operating setpoint. There is no independent request for supply
   undershoot. The setpoint-based `boiler_command` (`controllers.py:32`) is
   not called on this path. `pellet_cascade_command` (`controllers.py:70`)
   applies only load thresholds, ratings and hysteresis to the residual.
7. `solar_routing.py:872` computes actual supply from transported heat.
   The return solver accepts `station_delivered - sources_delivered == 0`
   within 1e-6 W (`:887`, `:903`), including points below 60 °C. Since the
   substation is demand-capped, this residual can have a whole plateau of
   zeros: **45.091 °C is a bisection-selected feasible point, not a separately
   controlled temperature**. At the observed return the enthalpy identity is
   `39.969679 + 171255.676338 / (8 * 4180) = 45.090962 °C`.
8. `network_unmet_power_w` measures only heat deficit (`:884`), which is zero
   here. No separate supply-setpoint deficit, duration or degree-hour channel
   is exported. The temperature undershoot is **14.909038 K** and must be
   derived manually. Passing energy-conservation checks does not check this
   temperature requirement.

## Targeted 75-second cases

Reproduce without private measurements or an annual rerun:

```sh
uv run --locked pytest tests/test_pellet_cascade.py -k supply_setpoint -q
```

The fixture uses the actual Solar70 plant/controller YAML, synthetic zero
irradiation and 0 °C ambient. The algebraic call fixes the PTES outlet at
46.943601 °C and buffer at 41.863200 °C and advances boiler candidates for
75 s. This isolates control behavior without conflating it with annual storage
evolution. The other PTES outlet is 47.85 °C and is inactive at zero solar.
The lead starts either off, starting with 300 s remaining, or already running;
the follower starts off in every case. Only the final accepted algebraic
evaluation's request is reported; trial requests do not commit boiler starts.

| Load kW | Initial lead | Final cascade request kW | Actual lead/follower kW | Supply °C | Final lead | Unmet kW |
| ---: | --- | ---: | ---: | ---: | --- | ---: |
| 171.256 | Off | 0 | 0 / 0 | 45.091 | Off | 0 |
| 171.256 | Starting, 300 s left | 0 | 0 / 0 | 45.091 | Off, start aborted | 0 |
| 171.256 | Running | 171.256 | 171.256 / 0 | 60.000 | Running | 0 |
| 400.000 | Off | 82.788 | 0 / 0 | 46.944 | Starting, 525 s left | 82.788 |
| 400.000 | Starting, 300 s left | 82.788 | 0 / 0 | 46.944 | Starting, 225 s left | 82.788 |
| 400.000 | Running | 218.606 | 218.606 / 0 | 53.481 | Running | 0 |

The follower request and final mode remain zero throughout. At 400 kW during
startup, buffer/PTES contribute 147.323/169.889 kW. The positive 82.788 kW
request exceeds the 80 kW restart threshold; zero water heat is then an actual
startup effect (`pellet.py:32`). With a running lead, PTES contributes
181.394 kW, buffer zero. The final residual is below the 260 kW follower-on
threshold, even though total network demand is 400 kW. That case establishes
that supply undershoot is also possible with available, running boiler capacity.
At 171 kW, a running lead instead satisfies the first, 60 °C candidate, with
54.879 °C return and no storage extraction. This state dependence follows from
accepting the first heat-balanced point rather than controlling temperature.

## Smallest meaningful correction

Keep this change local to `route_substation_network` and its control contract:
first attempt the operating point at the configured supply setpoint, calculating
the station return, storage preheat and boiler request consistently at that
point. Request the **enthalpy lift to the supply setpoint after preheat**,
bounded by the configured ceiling and cascade capabilities, rather than
accepting any zero heat residual below the setpoint. Use the existing
lower-temperature balance only when startup, rating, enable or minimum-load
constraints actually prevent the setpoint. Preserve candidate/commit behavior.
At 171.256 kW and the existing 8 kg/s, this first point needs 171.256 kW boiler
heat: its 54.879 °C return is warmer than both stores. A cold boiler should
retain this positive start request while its actual startup water heat is zero;
the fallback must not replace the request with zero and abort the start.

That is the smallest correction to enforce the temperature objective at the
current prescribed flow. For useful storage preheating, also introduce an
explicit network pump control using demand, setpoint and a return reference,
bounded by plant flow limits and checked against the finite-UA station. Do not
silently assume the separate house controller already controls Solar70. This
flow change needs an intentional configuration/architecture update.

Simply adding extra boiler heat at the old 39.970 °C return would violate
station/network energy balance: return and source allocation must be recomputed.
Record total/per-boiler requests and `max(0, setpoint - actual_supply)` while
flowing, separately from unmet heat, to make startup and temperature deficits
auditable. Minimum stable boiler load remains a real limit; continuous low-load
service would require explicit cycling/buffering policy. No runtime correction
or annual-result regeneration was included in this investigation.

## Correction and acceptance (2026-12-09)

The routed substation now controls flow and supply temperature together. Solar70
configures a **provisional active range of 0.5–8 kg/s** on `load_pump`; its
existing 8 kg/s design limit remains. A monotone capacity solve finds the
smallest admissible primary flow transferring requested duty at the supply
setpoint, clamping at the operating limits. At zero demand the pump stops.
There is no hydraulic pump curve, flow ramp or electrical pump-energy model.

The station first determines primary return at that flow and setpoint. Available
direct solar and serial buffer/PTES exchangers preheat this return. The cascade
request is the remaining enthalpy lift to the operating setpoint, bounded by its
water-temperature ceiling. This request is evaluated once per coupled boundary
trial from committed boiler states, then held while the actual-power return
balance recalculates storage contributions and PTES inlet/flow. Startup and
rating limits can lower actual supply without replacing the start request with
a zero load residual. Source states, energy counters and observations still
commit only on accepted PathSim intervals. Rejected trials and fresh-run reset
are covered by the existing snapshot/replay acceptance tests.

The original implementation from `HEAD:src/enersyslab/solar_routing.py` was loaded
separately for a six-case, 75 s algebraic baseline check. All six rows above
were reproduced, including **45.090962 °C, 8 kg/s and zero request** in the
171.256 kW off/starting cases. The revised six-case test uses identical fixed
storage outlet observations and boiler initial modes:

```sh
uv run --locked --extra tes-1d pytest tests/test_pellet_cascade.py -k supply_setpoint -q
```

| Load kW | Initial lead | Flow kg/s | Held request kW | Actual boiler kW | Supply °C | Unmet kW |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 171.256 | Off | 1.638818 | 89.439713 | 0 | 46.943601 | 89.439300 |
| 171.256 | Starting, 300 s left | 1.638818 | 89.439713 | 0 | 46.943601 | 89.439300 |
| 171.256 | Running | 1.638818 | 89.439713 | 89.439713 | 60.000000 | 0 |
| 400.000 | Off | 3.888217 | 212.202342 | 0 | 46.943601 | 208.902389 |
| 400.000 | Starting, 300 s left | 3.888217 | 212.202342 | 0 | 46.943601 | 208.902389 |
| 400.000 | Running | 3.888217 | 212.202342 | 212.202342 | 60.000000 | 0 |

Both stores now contribute to preheating at 171 kW: approximately 47.014 kW
buffer and 34.802 kW PTES at the setpoint operating point. The running-case
primary return is **35.000115 °C**. Starting cases retain the positive request
and mode 1 (525 s remaining from off, 225 s from the preexisting start).
The lower-flow station's large effectiveness explains the return near the
assumed 35 °C secondary inlet; this is a model result, not a measured network
return or a new prescribed return constraint. Both stores remain subject to
existing local discharge admission and flow limits.

### Integrated short YAML runs

```sh
uv run --locked --extra tes-1d python scripts/check_tempelhof_network_control.py
```

This generates synthetic zero-irradiation weather/demand, plant-referencing
scenario YAMLs, native traces and `check.json` under
`results/tempelhof_solar_70/network-control-check/`. It invokes
`enersyslab simulate <scenario.yaml> --output <directory>` in each case.
The real annual inputs/results are unchanged. The warm run starts with uniform
PTES at 46.943601 °C and buffer at 41.863200 °C and advances four hours with
75 s maximum intervals. Hour-end request differs slightly from the fixed-outlet
algebraic table because the stores cool during this simulation.

| Hour | Demand kW | Flow kg/s | Final supply °C | Final request / actual boiler kW | Unmet kWh | Active-flow time below setpoint s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0–1 | 171.256 | 1.638818 | 60.000000 | 89.505 / 89.505 | 14.907364 | 600 |
| 1–2 | 400.000 | 3.888217 | 60.000000 | 212.517 / 212.517 | 0 | 0 |
| 2–3 | 1.000 | 0.500000 | 35.478469 | 1.000 / 0 | 0 | 3600 |
| 3–4 | 0 | 0 | 60.000000 placeholder | 0 / 0 | 0 | 0 |

The 1 kW interval demonstrates why heat and temperature deficits are separate:
full requested duty is delivered below supply setpoint. The boiler cannot
sustain that request below its minimum output and does not invent an implicit
heat sink. The zero-flow supply/return values are placeholders and contribute
no time below setpoint.

A separate one-hour cold-source case starts both stores at 20 °C with 900 kW
demand. The pump saturates at **8 kg/s**. Station capacity at 60 °C is
663.979068 kW, which becomes the held boiler request without storage preheat.
After startup both boilers deliver their combined **500 kW** rating, with
**53.825895 °C** supply and **38.873742 °C** return. Unmet heat is
**483.333333 kWh** over the hour (including startup), and supply is below
setpoint for all **3600 s**. This exposes both generator and station limits.
All exported storage, interface, station, network, system, fuel and pump-bound
gates pass for both runs.

`consumers.csv` and accepted `network_*` storage channels additionally expose
`supply_setpoint_temperature_k`, `boiler_request_power_w`,
`boiler_heat_power_w` and `supply_deficit_temperature_k`, alongside actual
supply/return/flow and requested/delivered/unmet duty. The manifest declares
units and accepted interval timing. `routing_summary.json` reports
`unmet_heat_kwh` and `supply_below_setpoint_time_s` independently; time sums
actual accepted interval durations with flow > 0 and deficit > 1e-6 K, excluding
numerical roundoff. Existing cumulative J and MWh summary fields retain their
units. Temperature-only restart files still restart boilers cold/off.
