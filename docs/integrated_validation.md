# Integrated plant validation and operational TRY assessment

This acceptance workflow exercises the operational `controls.yaml`: differential
solar-pump hysteresis, collector temperature taper, boiler supply control and
variable-flow house supply with an explicit mixing/bypass assembly. It uses the
conservative two-circuit PTES coupling. Historical fixed-flow comparisons are
separate experiments and cannot be substituted for these results.

## Reproduction

```bash
# Synthetic acceptance and spatial sensitivity; no weather download required.
uv run --locked --extra tes-1d python scripts/validate_plant.py

# Full operational TRY year, plus halved coupling interval.
uv run --locked --extra tes-1d python scripts/validate_plant.py --annual

# Recheck saved native evidence and regenerate the assessment without simulation.
uv run --locked --extra tes-1d python scripts/validate_plant.py \
  --annual --assess-existing
```

Prepare local TRY weather as described in the project README before running the
annual command. `--output` selects an isolated artifact directory; `--step-s`
sets the coarse interval (default 150 s; fine interval 75 s). Every simulation
runs through an explicit generated YAML entry point and the normal `simulate`
CLI. Plant, controls, weather and runtime state remain separate. The script
changes only layer count, initial profile, solver interval and the explicitly
listed synthetic boundary/rating inputs. It does not substitute other controls.

Artifacts include generated YAML, component/native storage CSV, solver and source
manifests, independent energy/interface balances, `physical_validation.json`,
per-run `summary.json` and the combined `validation.json`. `annual_native.png` shows all layer temperatures, cumulative heat including
unmet heat, and native step sizes. `annual_overview.png` explicitly shows solar
heat, boiler heat, losses, unmet heat and both pump running times. Component
commands and energy-derived interval powers are available through the existing
`enersyslab plot <run-directory>` command. Biomass heat is water-side output;
fuel energy is reported separately using the configured 85% efficiency.

`--assess-existing` reads saved configuration and CSV, rechecks component
observations and time-axis equality, recomputes final storage/system/demand and
absolute interface residuals, and compares exported totals with the saved trace.
It retains the original energy balance and simulation manifest; the physical
report records the audit source hashes. A missing file aborts with the combined
assessment left at `evaluable: false`.

## Synthetic acceptance cases

Each case lasts six hours, including hourly radiation events. Diffuse radiation
is multiplied by `[0, 0, 1, 1, 0.25, 0]`; constant outdoor temperature is defined
at the usual hourly centres. Horizontal collectors make the artificial irradiance
explicit. The 1500 W/m² simultaneous case is a deliberate stress input, not a
representative TRY irradiance. Storage starts uniformly at the listed temperature.
All other illustrative Tempelhof plant parameters and local controls are retained.

| Case | Outdoor °C | Initial PTES °C | Peak radiation W/m² | Boiler rating kW | Purpose |
| --- | ---: | ---: | ---: | ---: | --- |
| Winter | -12 | 60 | 0 | 500 | Storage plus backup at design demand |
| Summer | 25 | 60 | 800 | 500 | Solar charging and low-flow base demand |
| Hot storage | 0 | 90 | 800 | 500 | Mixing down supply; suppressed solar admission |
| Cold storage | 0 | 25 | 0 | 500 | Storage bypass; boiler supplies demand alone |
| Simultaneous | 0 | 50 | 1500 | 500 | Concurrent charge/discharge at shared connection cells |
| Boiler limited | -12 | 25 | 0 | 100 | Explicit power shortfall and unmet heat |

Every case runs at both 150 and 75 s. The simultaneous test explicitly requires
nonzero solar flow and storage discharge during the same accepted interval.
The boiler-limited case requires positive unmet heat. Regression tests also
check its analytical 0.600 MWh boiler heat and 3.420 MWh unmet heat, and the cold
case's 2.580 MWh boiler heat with zero storage discharge. A conserved idle run
therefore cannot silently stand in for these operating cases.

## Acceptance policy and tolerances

The normal weather-run export checks accepted component observations, with no
new scheduler or physical integration:

- Source/load energy: `m_dot * cp * (T_out - T_in) = Q`, within 1e-5 W.
- House mixing energy: `cp * (m_house*T_mixed - m_storage*T_hot -
  m_bypass*T_return) = 0`, within 1e-5 W.
- Branch and connection mass continuity, within 1e-10 kg/s; negative flows or
  branches are rejected beyond 1e-12 kg/s. Flow remains below pump rating.
- Direct non-storage connections: equal stream temperatures within 1e-8 K.
  The physical bypass junction has its own mass and enthalpy checks. Storage
  connections use the independent integrated port/interface gates below.
- Boiler output lies between zero and rating; demand delivery never exceeds
  request. House supply stays at or below its heating-curve setpoint, return
  stays above its specified reference, and the boiler does not charge storage.
- Solar yield is nonnegative, and an active solar inlet is no colder than its
  receiving layer. Temperature guards use 1e-7 K numerical allowances.
- All layer temperatures remain in the declared liquid-water domain 0–100 °C.
  This is an applicability check for the unpressurized, no-phase-change model,
  not a pressure-dependent boiling calculation.
- Native accepted times increase strictly; `dt_s = diff(time_s)` within 1e-7 s;
  the initial time and dt are zero and the requested duration is completed.
  Nonfinite evidence always fails.

Storage, demand, total-system and **accumulated absolute** charge/discharge
interface energy discrepancies must each pass the existing numerical gate:
`1e-3 J + 1e-8 * max(abs(delta_E), E_solar, E_boiler, E_delivered, abs(E_loss))`.
Opposite interface errors cannot pass through cancellation. Each closed storage
stream has equal inlet/outlet mass by the prescribed-flow model contract;
a regression also checks the actual external solver's signed ports on every
evaluated trial, including simultaneous operation. No compressible inventory or
pressure solution is claimed. Component endpoint
checks supplement the energy integrals; they do not replace them.

Temporal refinement requires maximum differences of **0.25 K** for volume mean,
both outlet layers and **every individual layer**, and **0.01 MWh + 0.5%** of
the fine result for each solar, boiler, delivered, unmet, loss and stored-change
energy. Pump runtime may differ by **300 s + 0.5%** of the fine runtime (one
controller sample plus a relative annual allowance). Tolerances are fixed before
assessing the year. Comparisons evaluate the union of native timestamps using
linear interpolation only in the comparison; original CSV and dt are untouched.
Physical configuration, controls, initial state and weather hashes must agree
between temporal runs. A reference compared with itself is never counted.

The 5/10/20-layer simultaneous runs examine spatial sensitivity separately.
Port/mean temperature and energy differences are reported with the same strict
thresholds as a diagnostic; different layer indices are not compared as if they
represented equal heights. `spatial_converged: false` explicitly limits sizing
claims. This exploratory annual gate requires all spatial runs' physical checks,
but does not assert mesh convergence from the short stress test.

Only the combined assessment can mark the year `evaluable: true`, after all
synthetic and annual physical checks and all temporal comparisons pass. A single
`simulate` success cannot mark a year evaluable; its manifest says the integrated
suite is still required. Assessment starts by invalidating any previous success,
so interruptions and missing evidence cannot preserve a stale approval. Failed
physical checks also make the ordinary `simulate` CLI return status 1. Unmet heat
is a reported service deficit, not a conservation error; it never disappears as
part of this numerical approval.

## Model limitations and sizing questions

The cylindrical 5000 m³ PTES, constant water properties, effective conductivity,
UA=250 W/K and constant 10 °C surroundings are uncalibrated. Upwind advection,
point-port/header mixing, buoyancy adjustment and coarse layers may smear the
thermocline. Spatial sensitivity must be addressed before choosing inlet heights,
storage volume or drawing detailed stratification conclusions.

The solar loop has no collector capacity, glycol, heat exchanger, freezing or
stagnation model. Differential switching uses a zero-capacity potential-outlet
proxy at nominal flow; the temperature admission guard and taper represent ideal
curtailment. Their operation can limit annual solar yield even with available
radiation. Variable solar flow, alternative inlet height and hardware disposal
of curtailed heat remain design questions.

The house assembly has ideal instantaneous mixing, prescribed flow and no pipe
losses, pressure/head curves, pump electricity or transport delay. The 30 kW base
demand keeps the house pump running all year; a reduced flow is not an off period.
Pump hours cannot be converted into electricity without an additional pump model.

The boiler is an ideal modulating reheater with no minimum output, ignition,
cycling losses or inertia. At -12 °C, synthetic demand is 670 kW versus 500 kW
boiler capacity; service depends on available storage heat. Sizing the backup
requires a stated acceptable heat deficit. The demand model's step at the 15 °C
heating limit is not a calibrated building/thermostat model.

Uniform initial 60 °C water contains 145.14 MWh above the illustrative 35 °C
return reference. This initial inventory is not annual production. A year that
ends colder is not cyclic and cannot establish sustainable seasonal performance.
Multi-year spin-up, demand calibration, realistic site geometry/losses and an
explicit service objective remain necessary before equipment dimensioning.

## Recorded synthetic evidence (2026-12-06)

All twelve 150/75 s operating runs and both additional spatial runs pass the
component, connection, storage, interface and total-system checks. Every temporal
comparison passes. The largest layer/port temperature difference among the six
cases is **0.001164 K**; the largest energy difference is **0.000057 MWh**.
The ordinary and saved-evidence assessment paths agree.

The spatial stress study is **not converged** at five, ten or twenty layers:

| Refinement | Max. outlet-layer difference K | Boiler-heat difference MWh | Mean-temperature difference K |
| --- | ---: | ---: | ---: |
| 5 → 10 layers | 2.268291 | 0.077780 | 0.012614 |
| 10 → 20 layers | 3.799536 | 0.124039 | 0.020079 |

These six-hour differences grow with refinement and exceed the temporal-study
thresholds. Similar volume means do not establish accurate outlet temperatures
or boiler use. The results are suitable for examining the illustrative controls
at a declared resolution; they do not justify selecting five layers for PTES
sizing. Longer spatial studies, additional layers and realistic port/geometry
assumptions remain open work.

## Operational TRY year (2026-12-06)

The 150/75 s pair completes the full 31,536,000 s year with identical normalized
plant, local controls, initial state and weather checksums. Both annual runs pass
all conservation and physical checks; the saved-native-data audit also passes.
The combined assessment is **`evaluable: true` for exploratory energy studies at
five layers**, with **`spatial_converged: false`**. This does not release a
spatially resolved sizing study.

| Metric | 150 s | 75 s |
| --- | ---: | ---: |
| Solar heat MWh | 672.623382 | 672.588616 |
| Biomass heat MWh | 1415.970821 | 1416.084411 |
| Biomass fuel energy MWh | 1665.848025 | 1665.981660 |
| Requested heat MWh | 2178.972413 | 2179.050297 |
| Delivered heat MWh | 2172.075150 | 2172.154275 |
| **Unmet heat MWh** | **6.897264** | **6.896022** |
| Storage loss MWh | 63.966968 | 63.965795 |
| Stored-energy change MWh | -147.447915 | -147.447043 |
| Solar pump hours | 664.500000 | 664.416667 |
| House pump hours | 8760 | 8760 |
| Native accepted intervals | 210240 | 420480 |

The largest temporal layer-temperature difference is **0.026310 K** (layer 1),
versus 0.25 K allowed. Mean temperature differs by at most **0.014314 K**.
The largest energy difference is **0.113591 MWh** in boiler heat; unmet heat
differs by **0.001242 MWh**. Solar pump operation differs by exactly **300 s**;
house pump operation is unchanged. Every individual energy criterion passes.
The interval-held outdoor temperature explains the small change in requested
heat; this is not a common forcing-integral assumption hidden by resampling.

At 75 s, signed storage/system residuals are **0.032929 / 0.127656 J**;
accumulated absolute charge/discharge interface discrepancies sum to less than
**0.444 J**. The numerical annual energy tolerance is approximately **78.2 kJ**.
The PathSim dummy engine for external coupling accepts every 75 s interval;
this is not an external adaptive-error estimate. Actual native times and dt
remain in all component traces. Separate adaptive/rejected-step regressions
continue to check rollback and accepted-only recording.

The storage cools from 60 °C to approximately 34.6 °C mean and releases
147.447 MWh of initial inventory. The layers spread during summer, but this
illustrative configuration does not maintain a hot seasonal store through the
whole year. Backup covers much of the heating season; at low storage temperature
the bypass prevents boiler heat from entering PTES. The finite 500 kW rating
still leaves the reported service deficit. Solar collection is constrained by
the fixed 15 kg/s flow and temperature-compatible upper injection. These are
physically consistent consequences of the assumed topology and controls, not
calibrated predictions for Schloss Tempelhof.

Local artifacts are in `results/integrated-validation/`: `validation.json`,
`annual_overview.png`, `annual_native.png` and both annual run directories.
Native traces total approximately 715 MiB for the two years, plus small
synthetic traces. The manifest records revision
`50c7f3fff9ce70c2ea7108c7a5e9acc20ed9b18f` and exact working-file hashes; the
lock checksum is
`b3b70b3baf9c3594f8b5a5b1b779cd03e8c13daf867efba2c8fd09c27d980647`.
Raw TRY inputs and generated traces remain local, outside version control.

Repository verification: **494 tests pass** with the installed `tes-1d` extra;
`uv run --locked ruff check .` and `uv run --locked ruff format --check .` pass.
The synthetic thermal-loop YAML validates and its simulation energy balance
passes. Regression coverage includes corrupted component heat/mass, nonfinite
observations, changed native times/integrals, external signed-port mass closure,
CLI rejection and interrupted/failed assessment gates.
