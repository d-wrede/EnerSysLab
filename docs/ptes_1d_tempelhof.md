# Tempelhof: two-circuit stratified PTES

Implemented on 2026-12-06. This is a numerical model comparison with illustrative
plant parameters, not validation against site measurements. The operational scenario `try_stratified.yaml` uses the solar pump controller.
The historical storage-model comparison script explicitly selects fixed-flow
controls for both models, including `try_mixed_comparison.yaml`. Both start uniformly at **333.15 K
(60 °C)**, with 5000 m³, constant density 1000 kg/m³, cp 4180 J/(kg K),
UA 250 W/K and storage surroundings at 283.15 K.

## Run and reproduce

```bash
uv run --locked --extra tes-1d enersyslab validate \
  tests/fixtures/tempelhof_legacy/scenarios/try_stratified.yaml
uv run --locked --extra tes-1d enersyslab simulate \
  tests/fixtures/tempelhof_legacy/scenarios/try_stratified.yaml \
  --duration-s 259200 --output results/ptes-smoke
uv run --locked --extra tes-1d python scripts/compare_ptes.py
uv run --locked --extra tes-1d python scripts/compare_ptes.py \
  --duration-s 31536000 --steps 150 75 --output results/ptes-year
```

The weather files must first be prepared as described in the project README.
The script creates explicit scenario YAML for every run, invokes the existing
`simulate` CLI, and retains accepted-step CSV, balances, manifests and CLI output.
`comparison.json` includes energy totals, solver statistics and refinement
checks. Only comparison temperatures are linearly interpolated onto a grid with
spacing equal to the smallest requested maximum interval; native traces remain
unchanged. A reference compared with itself is not convergence evidence.
The default suite needs no weather download; the optional synthetic tests use
small generated weather files. No third-party data or full traces are committed.

## Explicit physical configuration

`plant_stratified.yaml` selects `stratified_water_1d`. The first variant uses a
**cylindrical approximation**, 10 m high, five equal-volume layers, upwind
advection, effective conductivity 3.315 W/(m K), the library's buoyancy adjustment,
constant water properties, explicit Euler with automatic stability substeps,
and no headspace or internal heat exchanger. The loss model is
`constant_ambient`: the configured total UA is divided by total wall, lid and
floor area, and local layer temperature determines each area's loss. This gives
the same total UA as the mixed model at uniform temperature. It is not a
transient soil or calibrated PTES geometry model.

The current example uses five layers for annual exploratory runs. The historical
comparison records below used 20 layers and remain specific to that resolution.

Port heights are measured above the floor:

| Circuit | Inlet height | Outlet height | Purpose |
| --- | ---: | ---: | --- |
| Solar | 10 m | 0 m | Upper injection, bottom withdrawal |
| Consumers/boiler | 0 m | 10 m | Bottom return, upper withdrawal |

These positions are explicit assumptions, not surveyed dimensions. With five
layers, the solar inlet and consumer outlet share the top cell,
and the solar outlet and consumer inlet share the bottom cell. The ports remain
separate circuit connections; this coarse grid does not resolve their height
differences within a cell. The pinned
TES-1D PointDiffusor maps each height to its nearest layer centre. A separate
synthetic simultaneous test uses coincident upper/lower connection cells and
checks the resulting header mixing and nonzero interface energy discrepancy.
Sharing a top or bottom connection level is physically legitimate. The large
energy discrepancy is a circuit-coupling defect, not evidence that shared
levels or five storage layers are inherently invalid. Changing heights, layer
count or flow may hide this defect rather than correct it.
The initial profile is top first and must contain exactly one positive, finite
Kelvin value per layer. Initial profile is scenario state, not plant design.

## Coupling and observations

PathSim 0.32.1 owns attempted dt, events, rejection and acceptance. The adapter
uses the transactional lifecycle from the
[original probe](tes_1d_probe.md), using the pinned TES-1D 2.1.0 MIT source from
`uv.lock`. Within each attempted interval, a damped Newton solve matches both
circuit withdrawal temperatures to TES-1D's calculated interval-mean outlet
temperatures. Its two residuals are `T_out_mean - T_circuit_in` [K]. Finite
differences use 1e-4 K increments; convergence requires a maximum residual of
1e-10 K, with at most 40 iterations and backtracking down to 1/32 of the Newton
correction. Nonconvergence produces an error status rather than accepting an
inconsistent candidate.

Each residual evaluation recalculates the memoryless circuit powers and return
temperatures and advances a fresh copy of the committed external model/state
through the entire attempted dt. Shared upper and lower connection cells retain
the external model's header-mixing semantics. No port is relocated and no stored
energy or circuit heat is corrected after the solve.

Weather and discrete pump commands are held from the committed interval start.
Solar curtailment observes the committed top layer; collector performance and
the boiler/consumer circuit use the iterated outlet means. This held taper
can overshoot its temperature threshold during a coarse interval; it is not
an endpoint thermostat. Conservation does not establish controller accuracy. The final evaluated
circuits supply the accepted component observations and energy integrals. Only
PathSim's successful `sample` commits the candidate. Rejection discards pending
model/state/input data, and reset restores the original state deterministically.
TES-1D still owns internal stability substeps. The dummy PathSim engine provides
no TES error estimate, so temporal refinement remains necessary for accuracy.

The instantaneous outlet-layer channels replace the historical names
`charge_port_temperature_k` and `discharge_port_temperature_k`. They observe
`charge_out_height_m` (bottom in Tempelhof) and `discharge_out_height_m` (top),
respectively, not the charge inlet. Existing saved files keep their old names.

CSV separates `top_temperature_k`, `charge_outlet_temperature_k`,
`discharge_outlet_temperature_k`, and `charge_outlet_mean_temperature_k` /
`discharge_outlet_mean_temperature_k`. The latter two describe the **interval
ending at the row timestamp**; at initialization they equal initial port-layer
observations. `layer_0_temperature_k` is the top layer; `mean_temperature_k` (historically `temperature_k`) is the
volume-weighted mean water temperature. TES-1D outlet means can include substep evolution
and, with shared cells, immediate inlet/outlet header mixing. They are not
instantaneous layer temperatures.

Hourly radiation changes through the existing PathSim Schedule. A step ending
at an hourly boundary uses the old radiation; the next interval uses the new
value. Trials crossing a boundary are backtracked by PathSim. No adapter clock,
second scheduler or interpolation of hourly radiation is introduced. Continuous
outdoor temperature is sampled at the interval start for the stratified path;
the mixed reference retains its existing RK stage evaluation.

## Separate conservation and interface accounting

For each accepted interval k and circuit i, TES-1D supplies the outgoing interval
mean. All energies below have units J; positive flow energy enters storage:

```text
E_port,i += dt * m_i * cp * (T_in,i - T_out_mean,i)
E_loss   += dt * Q_loss_mean
R_storage = E_stored(final) - E_stored(initial) - sum(E_port,i) + E_loss

E_circuit,charge = E_solar
E_circuit,discharge = E_boiler - E_delivered
D_i += E_port_interval,i - E_circuit_interval,i
A_i += abs(E_port_interval,i - E_circuit_interval,i)
R_system = delta_E - E_solar - E_boiler + E_delivered + E_loss
         = R_storage + D_charge + D_discharge
```

`charge_flow_energy_j` and `discharge_flow_energy_j` are TES port energies.
`*_interface_energy_j` are the signed D_i; `*_interface_absolute_energy_j`
accumulate A_i to expose cancellation between intervals. Both circuits are
reported individually. `stored_energy_j` uses the external library's reference
at 0 °C. Demand separately checks `E_requested-E_delivered-E_unmet`.

The numerical conservation gate remains `1e-3 J + 1e-8 * scale`, where scale is
the largest absolute storage change, solar, boiler, delivered or loss energy.
`within_tolerance` requires storage, demand, total-system and interface
conservation. `system_within_tolerance` checks `abs(R_system)` and
`interface_within_tolerance` checks `A_charge + A_discharge`, both against the
same numerical tolerance. Accumulated absolute errors prevent cancellation
between circuits or intervals. The former 1 kWh + 0.5% engineering allowance no
longer determines coupling success. The CLI returns status 1 if any mandatory
gate fails, even when the internal storage balance closes.

Refinement acceptance relative to the finest interval requires **all** maximum
port/mean temperature differences <= **0.25 K**, and each solar, boiler, unmet,
delivered, loss and stored-change energy difference <= **0.01 MWh + 0.5%** of
the finest run's absolute energy. These are explicit exploratory engineering
tolerances for this comparison, not measurement uncertainty or universal model
accuracy. They intentionally distinguish small unmet-heat totals from large
annual throughput. The mandatory conservation gates and these separate refinement criteria must
both pass before interpreting a comparison as temporally resolved.

## Synthetic acceptance evidence

`tests/test_tes_1d_coupled.py` covers charge-only, discharge-only and simultaneous
operation from `[70, 60, 50, 40] °C`, including internal stability substeps,
shared upper/lower cells, equal opposing flows, and circuit returns that depend
on solved outlet temperatures. At 2 / 1 / 0.5 s, a fresh external model replays
every accepted interval: layers agree within 1e-10 K and storage, circuit and
total-system energies close within 1e-6 J. Tests verify that the solved header
outlets differ from instantaneous layer observations. Deliberately corrupted
circuit powers fail export and CLI success, including opposite errors which
cancel in the signed system balance. An unsolvable lossless equal-flow loop
fails without changing committed state.

The full YAML/weather/feedback path starts with a 5000 s attempt and produces
real PathSim event rejections at hourly discontinuities. Fingerprints of the
committed model and state, clock, energies and outlet observations are identical
before/after rejected attempts; only successful samples enter the CSV. The
hourly synthetic radiation sequence 0 / 800 / 100 W/m² integrates to exactly
900 Wh/m² (1e-5 J/m² absolute tolerance), including the first accepted step after
the switch. Both standalone and full coupled reset runs are array-identical.
The original probe continues to test genuine adaptive LTE rejections separately.

## Historical Tempelhof comparison results (before conservative coupling)

The numbers below record the previous coupling implementation and are not
acceptance evidence for the current solver. In particular, the later shared-cell
review exposed errors that the earlier success status did not reject. Annual
runs have not been repeated for the conservative coupling change.

All comparisons below start with the same uniform 60 °C profile.

The prescribed solar flow (15 kg/s) and consumer flow (8 kg/s) remain active
throughout, including zero-yield hours. This is inherited idealized operation,
not a solar pump switching strategy; recirculation can affect stratification.
No conclusions about practical controller superiority follow from these runs.

### First three January days

All six runs pass conservation and the refinement criteria. The held ambient
and demand explain the small delivered-energy difference between the stratified
left-endpoint approximation and the mixed RK reference.

| Model / max interval | Solar MWh | Boiler MWh | Delivered MWh | Unmet MWh | Loss MWh |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mixed / 300 s | 0 | 1.907671 | 28.557001 | 0 | 0.855190 |
| Mixed / 150 s | 0 | 1.907671 | 28.556999 | 0 | 0.855190 |
| Mixed / 75 s | 0 | 1.907671 | 28.557000 | 0 | 0.855190 |
| 1D / 300 s | 0 | 1.336831 | 28.560333 | 0 | 0.816704 |
| 1D / 150 s | 0 | 1.336892 | 28.558667 | 0 | 0.816684 |
| 1D / 75 s | 0 | 1.336923 | 28.557833 | 0 | 0.816675 |

Against 75 s, maximum 1D lower/upper port differences are respectively
**0.006582 / 0.001542 K** at 300 s and **0.002191 / 0.000513 K** at 150 s.
Largest 300/75 energy difference is stored change, **0.002622 MWh**;
boiler differs by **0.000092 MWh**. At the final 75 s timestamp the 1D lower
port is **51.879609 °C**, upper port **56.323782 °C**, volume mean
**55.170560 °C**; the mixed tank is **55.262379 °C**.

The largest absolute conservation residual over the six runs is **0.024828 J**.
Both signed and accumulated absolute interface discrepancies are **0 J** for
these particular configurations and intervals. Distinct connection cells and
one external explicit substep make the outgoing mean equal to the initial
port-layer value here. This equality is not asserted for other configurations;
the coincident-port/substepped synthetic tests explicitly exercise the difference.

These first January days have **zero admitted solar yield**: this study alone
cannot assess solar-yield refinement. The annual 150/75 s pair below additionally
checks the period with useful solar collection and curtailment.

### Full TRY year, plus 150/75 s sensitivity

| Model / max interval | Solar MWh | Boiler MWh | Delivered MWh | Unmet MWh | Loss MWh |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mixed / 150 s | 967.861349 | 1224.557975 | 2167.073737 | 12.042059 | 107.882855 |
| Mixed / 75 s | 967.863967 | 1224.558276 | 2167.076962 | 12.042061 | 107.882549 |
| 1D / 150 s | 985.263553 | 1203.984396 | 2165.729701 | 13.242712 | 106.625740 |
| 1D / 75 s | 985.364872 | 1203.964502 | 2165.809716 | 13.240581 | 106.626622 |

At 75 s, stratification changes solar yield by **+17.500905 MWh**, boiler heat
by **-20.593774 MWh**, unmet heat by **+1.198520 MWh**, and delivered heat by
**-1.267246 MWh** relative to the mixed reference. Lower boiler heat is therefore
not equivalent to improved heat service. Stored-energy change is -83.106964 MWh
(1D) versus -82.537268 MWh (mixed). Annual requested demand also differs because
1D holds the weather/demand from each interval start; the 150/75 pair exposes
this temporal approximation rather than treating it as an exact common forcing.

Both models pass annual refinement. For 1D, 150 versus 75 s changes solar yield
by **0.101319 MWh**, boiler heat by **0.019894 MWh**, unmet heat by
**0.002131 MWh**, delivered heat by **0.080015 MWh**, and losses by
**0.000882 MWh**. Maximum lower/upper port differences are
**0.005766 / 0.015150 K**; volume-mean difference is **0.003228 K**.
The mixed temperature difference is at most **0.000668 K**.

All four annual storage and demand balances pass. The largest absolute storage
residual is **0.151856 J**. Both circuits' signed and accumulated absolute
interface discrepancies remain **0 J** for this variant at both intervals,
for the explicit/disjoint-cell reason given above. Their engineering gates pass.
The annual 1D 75 s run has exactly **420480 accepted intervals**, no rejections,
and **420481 trace rows** including initialization. The 150 s run has 210240
accepted intervals. Lack of annual rejection does not replace the synthetic
rejection test. The mixed 75 s run has 420886 accepted and 572 rejected attempts.

Local artifacts are `results/ptes-3day/`, `results/ptes-annual/` (75 s), and
`results/ptes-annual-150/`. The joined machine-readable annual assessment is
`results/ptes-annual/annual_comparison_150_75.json`; the overview plot is
`results/ptes-annual/comparison.png`. Manifests retain configuration, data, source
and lock hashes. All four annual runs used identical controls hash
`95e39c5f89e7e9d2d7986e6d7ffc01584ddbf41875e5f9aeb33ecd3a15567697`
and lock hash `fa4ea2d8042e33da435324696e1f8b0a0b17560d1ae21c9123c2938dc7d1e83d`.
Their agreement was checked after concurrent workspace edits began.

The initial optional suite passed **57 tests**, Ruff lint and format checks
passed, and the synthetic thermal-loop YAML validated and simulated successfully.
The annual numbers above describe the fixed-flow comparison with the recorded
hashes, not a sampled pump-hysteresis experiment. After concurrent schema,
controller and reporting changes, all six three-day runs were repeated through
the integrated CLI: every energy-balance dictionary is exactly identical to its
original run. The parallel working tree used schema 0.2 display units, normalized
to the same canonical SI configuration.

The comparison explicitly selects `controls_ptes_comparison.yaml` for both
`try_mixed_comparison.yaml` and `try_stratified.yaml`. This preserves the
fixed-flow experiment alongside the parallel migration of the main project
scenario to schema 0.2 and sampled solar-pump hysteresis. The integrated working
tree also accepted schema 0.1 SI inputs. The comparison used the same pump
strategy for both storage models.

Verification of the integrated working tree on 2026-12-06: **99 passed** with `tes-1d`;
**85 passed, 10 skipped** in an independently copied environment with the extra
removed. Ruff lint and format checks pass. The synthetic thermal-loop YAML
validates and simulates with its balance passing. Without the extra, stratified
YAML validation still succeeds and stratified execution fails with the explicit
extra-installation hint; the mixed comparison executes successfully. Canonical
plant, initial state, inputs, solver, weather and normalized comparison controls
were checked equal to those used in the annual runs. The local native CSV hashes
and all per-run manifests remain available with the annual comparison artifact.


## Physical plausibility review (2026-12-06)

The operational scenario now selects `controls.yaml`, so the solar pump is
controlled. The equivalent `try_stratified_solar_pump.yaml` was subsequently
removed; use `tests/fixtures/tempelhof_legacy/scenarios/try_stratified.yaml`
for this historical five-layer, full-TRY regression. The four logical circuit ports
are now explicitly at two height levels: 0 m and 10 m. This expresses the
requested flow directions, but does not add an external shared manifold or a
hydraulic pressure calculation. Earlier run manifests retain their original
1 m / 9 m withdrawal heights; their five-layer mapping was already identical.

### Findings requiring model/control work

1. **Historical coupling defect; resolved by the conservative interval solve above.** `TwoCircuitStorage.buffer`
   calls the circuits with the committed withdrawal-layer temperatures. TES-1D
   instead returns outlet temperatures that include same-cell inlet/outlet
   mixing. `trial_values` records the resulting discrepancy but does not feed
   those outlet temperatures back into the circuit calculation. The preceding
   annual runs have signed system residuals of +1808.016 MWh (fixed solar pump)
   and -481.691 MWh (controlled solar pump), despite internal storage residuals
   below 0.1 J. Correct, conservative coupling of the common upper/lower
   connections is required; separating the connection heights to hide the
   error is not a physical solution. Five layers can represent the intended
   connection levels, although spatial accuracy still needs refinement checks.
2. **The supply pump runs continuously at 8 kg/s.** There is no supply-pump
   controller in the schema or runtime. `circuit_powers` enables the load path
   unconditionally. At 30 kW summer base demand, 60 °C upper withdrawal and
   cp=4180 J/(kg K), it returns water at 59.10 °C, rather than at its 35 °C
   reference. At 80 °C supply and 430 kW demand, return is 67.14 °C. These
   temperatures follow energy conservation for fixed flow, but continually
   recirculate hot water into the bottom and weaken useful stratification.
   A demand-based flow controller, flow limit and explicit supply mixing are
   needed. As an illustrative calculation, 30 kW at 60/35 °C requires only
   0.287 kg/s. This is not a calibrated pump setting. The present 30 kW base
   demand never turns off, so even a demand-controlled pump would generally
   continue to run at a lower flow throughout summer.
3. **Solar pump control does not ensure a hot upper inlet.** It uses potential
   collector power thresholds (20/5 kW), not a measured collector/store
   temperature difference. At 20 °C bottom and ambient, 1000 W/m² POA and the
   configured nominal 15 kg/s, the collector produces 1560 kW and exits at
   44.88 °C. With a 60 °C top, it still pumps this cooler water into the top.
   Positive solar heat therefore does not imply a stratification-preserving
   upper injection. Variable flow or a bypass with an appropriate temperature
   condition must accompany the intended upper connection. The zero-capacity
   collector has no stagnation/sensor state, so a real differential thermostat
   cannot simply be inferred from its off-state outlet signal.
4. **Boiler supply control can unintentionally charge the PTES.** With 30 °C
   upper storage, 0 °C outdoor, no solar, and 430 kW demand, the fixed-flow
   boiler reaches its 500 kW limit. Supply reaches only 44.95 °C instead of the
   58.89 °C heating-curve requirement. The emitter model delivers 179.14 kW,
   reports 250.86 kW unmet, and returns at 39.59 °C. Thus 320.86 kW of boiler
   heat enters the storage while the houses remain undersupplied. The boiler
   equation regulates temperature of the entire fixed flow, rather than
   coordinating heat demand and flow. The intended backup role needs an
   explicit control/hydraulic design; surplus PTES charging must be deliberate.
5. **The supply temperature is not mixed down.** A hot PTES can send 80–90 °C
   directly through the consumers even when the heating curve requests 45 °C.
   `required_supply_temperature_k` is used for boiler control and emitter
   derating, not as a mixing-valve setpoint. Model a consumer-side mixing path
   or explicitly adopt direct high-temperature network operation.
6. **Historical CLI success defect; resolved by the mandatory gates above.** `simulate`
   returns success based on `within_tolerance` alone; it ignores
   `interface_within_tolerance`. The short YAML run at
   `results/ptes-plausibility-review/synthetic-sunny/run` reproduces this
   behavior under simultaneous solar/supply operation. The three-day January
   smoke run in `results/ptes-plausibility-review/controlled-smoke` has no solar
   pumping and closes both balances; this does not exercise the shared-port
   coupling defect.
   A failed coupling gate must be treated as failed physical readiness.

### Sizing and assumptions that remain open

- Synthetic heat demand jumps from approximately 130 kW just below 15 °C
  outdoor to 30 kW at 15 °C, because the 20 kW/K building heat loss is simply
  switched off. There is no building capacity or thermostat hysteresis.
- At the -12 °C design point, demand is 670 kW. The 500 kW boiler alone cannot
  cover it; a depleted/cold PTES implies a capacity shortfall of at least
  170 kW, even before supply-temperature and flow limitations. Whether this is
  acceptable requires an explicit design objective.
- The 5000 m³ water inventory holds 5.806 MWh/K. Uniform initial 60 °C gives
  145.14 MWh above the illustrative 35 °C return reference. This is initial
  inventory, not energy produced during the run, and not all necessarily
  deliverable at the heating-curve temperature. One year from this chosen
  profile does not establish a cyclic seasonal operating state.
- UA=250 W/K gives 12.5 kW loss at uniform 60 °C and 10 °C surroundings.
  The illustrative cylinder, fixed surroundings, effective conductivity and
  total UA are uncalibrated. No transient ground loss or inlet-jet/diffusor
  mixing beyond the external library's point-port/buoyancy model is resolved.
- The solar loop uses the same constant-property water as the storage, with
  no heat exchanger, glycol/freezing model, collector thermal mass or explicit
  stagnation/overheat behavior. Temperature tapering assumes an ideal bypass
  or rejected heat. It does not demonstrate how the physical installation
  handles curtailed solar heat.
- Pipe losses, pump electricity, pressure/head curves and network transport
  delay are absent. They cannot be estimated from the prescribed mass flows.

The model is therefore not ready for a physically meaningful annual energy
assessment. Conservative coupling is now implemented and verified synthetically. Remaining
implementation priorities include demand-based supply flow with temperature
mixing and temperature-compatible solar charging. These findings are an audit of the current equations and
configuration, not calibrated design recommendations for the real installation.

## Integrated operational acceptance follow-up

The local house mixing/bypass controller and temperature-compatible solar
admission have since been implemented. The historical findings above remain an
audit trail; they do not describe the current operational controls. The
[integrated acceptance workflow](integrated_validation.md) tests their combined
behavior, physical balances, temporal refinement and spatial sensitivity and
repeats the TRY year. Its combined machine-readable gate supersedes historical
annual success labels for interpreting the operational scenario.
