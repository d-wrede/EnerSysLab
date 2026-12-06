# Sampled solar pump hysteresis

The illustrative Tempelhof controller in `controls.yaml` owns `solar_pump`.
It samples every 300 s, switches on at >=20 kW and off at <=5 kW.
These are assumed settings, not calibrated device values. Between thresholds
it retains its previous command. State starts off; the PathSim event at t=0
can immediately enable pumping. With no pump controller the existing fixed-flow
mode remains available for baseline comparisons.

The switching observation is the potential useful collector power at the
configured nominal charge flow, even while the actual pump is off:

```text
Q_potential = A * max(0, eta0 * G_POA - a1 * (T_withdrawal - T_air))
f_collector = clip((T_max - T_top) / proportional_band, 0, 1)
Q_useful_potential = Q_potential * f_collector
```

The current collector assumes inlet-temperature-dependent efficiency and no
thermal capacity; its potential power is independent of flow. Nominal flow
sets the potential outlet temperature through Q/(m_dot*cp). This is an explicit
startup proxy, not a stagnation-temperature or differential-temperature model.
The mixed store supplies its bulk temperature; the 1D store supplies its charge
withdrawal layer and top layer separately. The existing proportional command
still belongs to the collector. It continuously limits actual heat (held over
coupling intervals for 1D). At the temperature limit its zero admission makes
the sampled pump switch off; this is not an instantaneous pump safety interlock.

A false pump command sets the entire charging circuit's flow and solar heat to
zero. No Q/(m_dot*cp) calculation is made at zero flow. Inactive stream
temperatures are finite pass-through observations, not stagnation predictions.
TES-1D omits inactive ports; outlet means are resolved by port label with the
committed withdrawal-layer temperature as the inactive-circuit fallback.

PathSim `Schedule` owns hourly radiation and controller ticks. At a shared
boundary the new pump command observes the new radiation interval, independently
of event-list order. All RK stages / the held external solve completing the
boundary use the previous command and radiation. The event observes the endpoint
state (including a TES candidate, which is committed during successful sampling).
Rejected trials do not invoke control transitions or append switch records.
Controller and radiation state reset before each `Runtime.run()`.

`ptes.csv` adds right-continuous `solar_pump_command` (0/1) and
`solar_mass_flow_kg_per_s` at native accepted times. Energy increments at such a
row refer to the interval just completed; the command applies to the following
interval. `solar_pump_switches.csv` records only transitions, with exact scheduled
`time_s`, command, effective flow and `potential_useful_power_w`. A sunny t=0
start is a transition; initial off is not. Pump electric power is not modeled.

Run the controlled 1D example through its YAML entry point:

```bash
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/try_stratified_solar_pump.yaml \
  --output results/solar-pump-controlled
```

The operational `try_stratified.yaml` now also uses `controls.yaml` and the
controlled solar pump. The historical storage-model comparison script explicitly
selects `controls_ptes_comparison.yaml` for both models. For a pump comparison on the same 1D plant:

```bash
uv run --locked --extra tes-1d python scripts/compare_solar_pump.py
```

This writes both YAML entry points, a common frozen plant, controls, native
traces, switch logs, balances, manifests and `comparison.json` to
`results/solar-pump-annual`. The default duration is 31,536,000 s and maximum
coupling step 150 s in both runs. Plant and weather hashes are included. Only
pump ownership changes; storage, collector, nominal flow, initial conditions,
weather, load, boiler and collector curtailment stay identical. Pump operating
hours integrate the previous endpoint's held command over actual accepted dt.
Use `--duration-s 10800` for a smoke comparison. Conservation and interface
acceptance remain separate from any engineering benefit of the controller.

Synthetic tests in `tests/test_solar_pump.py` exercise exact threshold equality,
both retained states between thresholds, night startup, simultaneous weather
updates, temperature-limit shutdown, native flow exports, real event rejection
and deterministic replay for mixed and optional stratified storage.

## Annual execution record (2026-12-06)

The full TRY year completed through the generated YAML/CLI entry points in
`results/solar-pump-annual/{fixed,controlled}`. Both runs used 210,240 accepted
150 s intervals, the same 20-layer, 5000 m³ storage, nominal charge flow
15 kg/s, initial 60 °C profile and unchanged weather, collector, load and boiler.
The normalized common plant SHA-256 is
`e48c05b226816b911f5a9fa409d837c9bf959920904b021a11fcba64a5efee81`.
Prepared weather SHA-256 is
`edab4b0a03cc18ed07b946efebb897aba7f4c2ff76e2ec77116f58dc040b0626`;
POA SHA-256 is
`ce2d9febe34eb6276f7a66fc8927b1b0d84f7b66e489601f046b2603940ba088`.

| Metric | Fixed pump | Hysteresis pump |
| --- | ---: | ---: |
| Pump operating time, h | 8760.00 | 2003.75 |
| On/off transitions | 0 | 648 |
| Solar heat, MWh | 985.264 | 996.553 |
| Boiler heat, MWh | 1203.984 | 1188.607 |
| Unmet heat, MWh | 13.243 | 16.492 |
| Storage loss, MWh | 106.626 | 106.675 |

Pump operating time decreases by 77.13%. Solar heat increases by 11.289 MWh
and boiler heat decreases by 15.377 MWh, while unmet heat increases by
3.249 MWh. Switching changes circulation and therefore stratification and
consumer supply; the assumed thresholds do not guarantee better heat service.
These are model comparisons, not measured benefits or controller optimization.
No electric pump saving is quantified without an electric pump model.

Both storage and demand balances pass. Storage residuals are -0.00983 J
(fixed) and +0.08246 J (controlled), versus approximately 77.9 kJ acceptance
tolerances. Both engineering interface gates also pass. The detailed totals,
actual solver timings and common hashes are in `comparison.json`; each run
retains its native traces, source/configuration manifest and switch CSV.
Repeatability and actual rejected-trial immunity are tested on synthetic mixed
and 1D runs; the annual runs are separate strategy comparisons.

## Five-layer annual execution (2026-12-06)

The current plant and both stratified scenario profiles use five equal-volume
layers. The full 8760 h TRY comparison completed in
`results/solar-pump-annual-5layers/{fixed,controlled}`, with 210,240 accepted
150 s intervals per run. Each profile initially contains five values of 60 °C.
The earlier 20-layer execution record above remains unchanged.

**These five-layer runs fail the engineering interface acceptance gate.**
The top and bottom cells now each contain ports from both circuits. TES-1D
outlet means include immediate header mixing, while the connected circuits
use held withdrawal-layer temperatures. The existing coupling does not close
system energy in this configuration. A closed internal storage balance is
insufficient to interpret the resulting solar/boiler yields or rank controllers.

| Diagnostic | Fixed pump | Hysteresis pump |
| --- | ---: | ---: |
| Storage residual, J | -0.059 | -0.036 |
| Signed system residual, MWh | 1808.016 | -481.691 |
| Absolute interface discrepancy, MWh | 2419.195 | 609.423 |
| Interface tolerance, MWh | 14.210 | 24.016 |

Pump command time is 8760.00 h (fixed) and 2248.25 h (controlled, 662
transitions). No electric pump consumption is modeled. Both storage and
demand numerical gates pass; both interface gates fail. Native traces,
plots and `comparison.json` are retained for diagnosis. Five layers are
a coarse exploratory choice, not evidence of spatial convergence. The
circuit coupling for shared port cells requires correction before this
configuration can support a meaningful controller comparison.
