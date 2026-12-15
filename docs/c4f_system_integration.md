# C4f integrated Solar-70 reference

## Scope and integration basis

The integration branch combines C4a `dc311f3`, C4b `015c435`, C4c `b3f12e7`,
C4d `467556b`, and C4e `90ca6cf`, reviewed with their five implementation documents
before integration. The independent entry is
[`solar_70_reference.yaml`](../projects/schloss_tempelhof/scenarios/solar_70_reference.yaml).
C3 plants, physical benchmark inputs, numerical defaults and stored references
remain unchanged. No annual simulation or parameter optimization belongs to C4f;
annual/monthly application acceptance remains C4g. The historical engineering
43.573 MWh unmet heat (April 15.218, December 13.943) is a motivation, not an
integrated result or a quantity to subtract retrospectively.

## Physical and control contracts

One equivalent 3020 m² **gross** water collector field uses the complete C4d
HTHEATstore parameter set, with south/30° preparation and the existing 2.05–15 kg/s
flow range. Both solar pipes retain 400 m length and 0.3 W/(m K) linear loss.
Direct network delivery has priority, followed by PTES charging. Setting the
`assemblies.thermal.buffer_charge_source: pellet` selects exclusive pellet-buffer
hydraulics, validated together with the `buffer_cascade` controller. It closes
the solar buffer branch, including its
influence on collector return mixing and PTES admission. The independent
`pellet_cascade` strategy retains the C3 parallel solar-storage routing.
There is no selection by project name.

The 10500 m³, ten-layer truncated-pyramid PTES, transient soil, bidirectional
endpoint ports, net-flow reduction and conservative mixing remain unchanged.
There is no pellet-to-PTES path. The aggregate 15 m³ mixed buffer has UA 15 W/K
and 20 °C ambient. It receives only actual boiler surplus and discharges only
usable inventory above 60 °C. Both boilers retain 250/75 kW nominal/minimum heat,
90% stationary efficiency, 600 s startup and 5 kWh startup fuel.

The C4b outdoor/return curve is configured explicitly as
(-12,45), (0,47), (10,49), (20,52) °C; these remain engineering assumptions.
The network setpoint is 60 °C and the original exchanger UA and secondary limits
are preserved. The network pump remains **0.5–8 kg/s**. The buffer charge pump
also retains 1.092715 kg/s and its discharge pump 8 kg/s.

The buffer charging source is **80 °C**, within the pre-existing 80 °C boiler
limit. C4c's example 75 °C is insufficient for the 1 kW residual case with this
unchanged charge flow: absorbing the 74 kW minimum-output surplus requires
16.20 K source-to-buffer lift, limiting charging to below 58.8 °C. At 80 °C the
same surplus can be absorbed above the 60 °C network setpoint. This is a declared
operating setpoint, not larger equipment or a temperature correction.

The controller uses 3/10 K buffer hysteresis, 1200 s minimum run and 600 s minimum
off time, zero stage-on margin and 20 kW stage-off margin. Known initially off
boilers start with a satisfied off timer; physical restart still resets control
memory. Running initial boilers conservatively begin a fresh minimum-run timer.
When stable minimum output no longer fits the physical sink, safety stops the
unit and completes the charging latch. This prevents repeated starts merely to
reach an exact upper threshold which cannot absorb a complete interval of
minimum output. Safety still overrides minimum run time.

The residual request is computed at the desired station operating point after
solar/PTES supply, with buffer preheating disabled. Startup's zero actual output
cannot cancel its own request. Subtractions leaving a residual at or below the
existing 1e-6 W station tolerance are numerical zero for the new controller;
otherwise fully covered PTES duty could cause roundoff-driven starts. No tolerance
is increased. Dispatch returns distinct actual boiler-to-network,
boiler-to-buffer and buffer-to-network heat. Minima are reserved before priority
allocation: 255 kW is shared as 180/75 kW. During follower startup the lead can use
its remaining capacity, with reserve bridging the remainder when available.
No flow supplies more heat than its actual temperature, inventory and rating allow.

For C4f, a hot PTES return is explicitly tested as part of the shared solar
operating point. Admission based only on the colder pure-network return can
otherwise miss a feasible mixed return and charge/discharge the PTES while
claiming no direct solar heat. A bounded Brent solve allocates the real common
collector flow to network and PTES at their mixed return. At maximum flow it
solves the network fraction; when admission requires less flow, the network
branch at the admission temperature is analytical and only the common flow is
solved. Both receiver temperatures are checked. There is no nested flow solve
or storage trial inside this scalar stationary
calculation. This retains the existing flow/temperature limits and actual pipe
exchanges; C3 retains its original admission policy.

## Numerical ownership and supply limits

The existing explicit PTES coupling and single analytical mixed-buffer advance
are retained. Buffer capabilities use committed temperature and the exact
constant-power tank response, bounded interval headroom and conservative losses.
Charge flow is bounded at the end of the complete attempted interval, not merely
at its beginning. Discharge keeps the final tank at or above the network
setpoint and respects its return-dependent flow limit. No second storage solve,
nested integration, controller clock or general hydraulic solver is introduced.

A native PathSim `ZeroCrossing` observes the existing committed startup deadline.
It localizes completion before accepting a step with water heat, including
irregular forcing epochs. Maximum communication step must not exceed the
shortest boiler startup duration. The existing native input-event list still
owns forcing boundaries. Controller, boiler, storage, origin inventories and
ledgers are prepared privately and installed by the same acceptance barrier.
Rejected trials and failed preparation retain the committed state, including soil.

An initially cold buffer cannot bridge a cold boiler start. The corresponding
shortage is retained. The reserve heuristic uses held residual duty over startup
plus one attempted interval; it does not forecast abrupt load increases. A load
above available source/exchanger capacity remains unmet. No deficit is filled by
synthetic energy, state correction, pump resizing or retroactive bookkeeping.

The return curve changes requested circulation. At the maximum flow, its reference
lifts imply 501.60 kW at 60/45 °C and 267.52 kW at 60/52 °C. These are **reference
return** powers, not hard network limits. Actual return can be colder, and a
clipped pump can still deliver 500 kW. Actual maximum transfer is evaluated from
the unchanged finite-UA exchanger at available supply and flow. Exports retain
requested/actual flow, clipping, target/actual return, capacity, delivered/unmet
power and supply shortfall separately. The 900 kW synthetic case retains real
shortage with the pump at 8 kg/s; the 500 kW case demonstrates clipping without
shortage. No automatic design inference is made from the curve.

## Exchanges, origins and saved tools

All physical balances use actual shared accepted exchanges. Boiler generation
is not pellet network delivery when some output charges the buffer. Dedicated
channels record `pellet_direct`, `pellet_charge`, `pellet_buffer_delivery`,
`new_direct`, `new_charge`, `ptes_discharge`, collector heat, pipe losses and unmet
heat. Here `pellet_buffer_delivery` names the physical buffer path, including any
separately attributed initial inventory; it is not itself an origin assertion.
Boiler traces retain total water heat, network heat and buffer-charge heat;
network-path outlet temperatures use only actual network heat.

`heat_origin.origin_interval` adds a **passive pooled energy-allocation model**.
Each store keeps solar, pellet and unknown water-energy inventories relative to
0 °C. Initially all stored heat is unknown. Solar inputs enter only the PTES;
pellet inputs only the buffer. Incoming labels mix within each energy pool;
withdrawals and positive water-side losses remove proportional labels. Negative
losses enter as unknown environmental gains. This leaves every physical model,
exchange and temperature unchanged and closes independently against actual final
water inventory. Direct solar and direct pellet heat bypass these pools.

Primary coverage uses plant assignment from the validated routed layout:
`buffer_charge_source: pellet` means solar direct plus all PTES discharge is
solar network heat, and pellet direct plus all buffer discharge is pellet
network heat. Divide solar network heat by total demand, including unmet demand.
Charging is not delivery. This convention includes initial stored heat and does
not depend on pool initialization. Report PTES and buffer water inventory changes
separately; substantial depletion can make period coverage unrepresentative of
sustainable annual supply. Mixed-source stores must use an existing tracer or
leave source coverage unavailable; this assignment must not be extrapolated to
them. Primary JSON channels and comparison/replay use this same convention.
The retained pools below are secondary diagnostics only.

Solar-labelled loss and inventory channels support
net-yield and stock-change diagnostics. Boiler CSVs also preserve cumulative
starts, running seconds, useful/fuel energy and separate startup/combustion losses. **Pooled origin allocation is not spatial
source tracing through stratified PTES layers.** Its allocation convention is a
model assumption; do not interpret it as a validated layer-resolved provenance
or a calibrated external source fraction. A physical restart resets all restored
inventory to unknown because the existing format restores physical state, not
source history or controller memory.

The C3 metric definitions retain their original scope. A compatibility guard
rejects boiler-storage charging with that adapter. Select the reviewed C4f
adapter explicitly:

```sh
uv run --locked enersyslab compare-reference /tmp/c4f-winter \
  --reference projects/schloss_tempelhof/reference_data/solites_solar_70.yaml \
  --mapping projects/schloss_tempelhof/reference_data/solites_solar_70_c4f_mapping.yaml
```

The adapter provides actual 3020 m² gross area and separate physical exchanges,
solar/pellet/unknown delivery, solar stock change and solar net yield. Common
collector output is not split into fictitious existing/new fields. External
connection-loss scope and periodic year-five initial conditions remain different;
partial windows have no annual deviation. Replay excludes pellet charging from
solar admission, retains separate origin totals and integrates accepted interval
energy. Plotting and physical restart reuse the common result format.

## Reproduction and bounded validation

Prepare radiation **offline**, in a separate local file so C3 forcing is untouched:

```sh
uv run --locked enersyslab prepare-solar \
  data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr/weather.csv \
  --output data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr/solar_south_30_components.csv \
  --latitude-deg 49.12812418 --longitude-deg 10.20565679 \
  --tilt-deg 30 --azimuth-deg 180 --albedo 0.2
uv run --locked enersyslab validate projects/schloss_tempelhof/scenarios/solar_70_reference.yaml
uv run --locked enersyslab simulate projects/schloss_tempelhof/scenarios/solar_70_reference.yaml \
  --duration 24h --output /tmp/c4f-winter
```

The existing TRY2015 weather/demand and source metadata are reused; beam/diffuse
components and incidence angles are required by the C4d IAM. These local weather
artifacts stay unversioned. No runtime geometry reconstruction is performed.

The bounded benchmark reuses the independent selection and diagnostics in
`scripts/benchmark_modular_seasons.py`. Prepare its window metadata from the
existing legacy archive, without rerunning that year:

```sh
uv run --locked python scripts/benchmark_modular_seasons.py prepare \
  --archive /tmp/c3d/legacy-annual --output /tmp/c4f-windows
uv run --locked python scripts/benchmark_c4f.py \
  --windows /tmp/c4f-windows/windows.json --output /tmp/c4f-seasons
uv run --locked python scripts/benchmark_c4f.py --baseline \
  --windows /tmp/c4f-windows/windows.json --output /tmp/c4f-E
```

Winter (day 0), spring (day 99), summer (day 181) and optional autumn (day 273)
reuse legacy PTES/soil and boiler states; the old equal-volume buffer layers reduce
to the same mean inventory for both mixed-buffer configurations. They are
independent engineering windows, not C4 seasonal equilibria. Optional
`--seasons december` uses December 1 forcing with the reference winter inventory,
explicitly a cold-start probe rather than an annual December state. `--dt-s 75`
selects the detailed numerical reference without changing physics.

### Acceptance results, 2026-12-15

The five one-day 300 s windows passed all independent water, fuel, storage,
station and port balance gates. The largest aggregate residual was 0.00571 J;
existing scale-dependent tolerances and the zero interface approximation budget
were retained. Each window accepted 288 intervals without failed attempts.

| Independent window | Variant E unmet heat (kWh) | C4f unmet heat (kWh) | C4f below 60 °C (h) | C4f starts, lead/follower |
| --- | ---: | ---: | ---: | --- |
| Winter, January 1 | 20.464 | 3.830 | 0.333 | 1 / 1 |
| Transition, April 10 | 172.658 | 0.000 | 0.167 | 1 / 0 |
| Summer, July 1 | 0.000 | 0.000 | 0.000 | 0 / 0 |
| Autumn, October 1 | 0.000 | 0.000 | 0.000 | 0 / 0 |
| December 1, winter initial inventory | 20.134 | 0.000 | 0.333 | 1 / 1 |

**Zero unmet energy does not prove a 60 °C supply.** Cold initial buffer/startup
and later staging still leave 10–20 minutes below the target in these windows.
The largest recorded shortfall was 12.04 K in the December cold-start probe.
These are retained limitations, not corrected temperatures. The isolated reserve
cases demonstrate bridging when usable reserve actually exists; the controller
cannot forecast an abrupt load increase or create missing initial reserve.

The summer collector produced 8.91617 MWh, with 0.12793 MWh pipe losses and
8.78824 MWh solar admission. Actual direct delivery was 0.362465 MWh, PTES charge
8.425778 MWh and PTES discharge 0.554209 MWh. Replacing avoidable PTES circulation
with direct delivery preserves the collector/pipe total and net store exchange.
Solar-labelled network delivery was 0.365279 MWh and unknown-origin delivery
0.551394 MWh; their sum is the actual 0.916673 MWh delivered. Boiler generation,
pellet-buffer charge and boiler starts were zero. This single initialized day is
not a seasonal or annual solar fraction.

The paired spring 300/75 s check delivered the same 5.716992 MWh without unmet
energy. Boiler heat differed by 2.060 kWh (0.0435%), offset by PTES withdrawal.
This bounded check does not establish annual accuracy or the local 0.1 K buffer
criterion for every switching trajectory.

| 300 s window | E / C4f residual evaluations | E / C4f routing evaluations | E / C4f solar evaluations |
| --- | ---: | ---: | ---: |
| Winter | 576 / 576 | 571 / 360 | 5024 / 2956 |
| Spring | 576 / 576 | 576 / 536 | 14176 / 3200 |
| Summer | 1092 / 576 | 1092 / 576 | 22615 / 8137 |

Both variants use exactly 288 PTES copies/advances/internal substeps and 288
analytical buffer advances, with zero buffer copies per day. Summer C4f needs no
Newton update/Jacobian, versus 132 in E. Scalar shared-flow roots are counted
separately and advance no storage. The new buffer remains a direct analytical
held-power calculation. Variant E and C4f intentionally differ physically;
this is a work comparison, not a pure numerical convergence experiment.

A narrow timing repeat addressed the large variation in individual window
measurements: three fresh runs per variant/window, alternating E/C4f order in
one process, integration plus gates, excluding construction/export and without a
separate warmup. Pure caches were retained. Median seconds were:

| Window | Variant E | C4f | Change |
| --- | ---: | ---: | ---: |
| Winter | 0.659 | 0.843 | +27.9% |
| Spring | 0.782 | 0.789 | +0.9% |
| Summer | 1.186 | 0.928 | -21.8% |

**The winter slowdown remains a limitation.** These different physical/control
configurations are not a pure code benchmark. Individual C4f samples ranged
0.740–0.985 s in winter and 0.754–1.187 s in summer. The lower deterministic
summer work does not establish a uniform speedup across operating regimes.
No physical constraint or numerical tolerance was relaxed to improve timings.

The unchanged three-case stored C3 performance check has matching configuration,
physical results and deterministic work in every case. Its final serial medians
were 2.034 s winter/detailed (+14.3%), 2.953 s summer/detailed (+14.4%), and
0.773 s summer/engineering (+18.0%). All three retain **timing warnings**. An
earlier summer/engineering measurement reached +25.9% (`potential_regression`);
that level was not confirmed by the final repeat. No limits or stored reference
were raised. Host/load variability and residual timing overhead remain unresolved;
unchanged work and results do not prove equal wall time.

Validation completed with TES-1D 2.1.0:

- `uv run --locked ruff check .`: passed.
- `uv run --locked ruff format --check .`: passed (238 files).
- `uv run --locked pytest`: **1509 passed**, 14 existing plotting warnings,
  178.69 s. This includes 23 focused C4f cases and all existing C3/TES tests.
- Both the synthetic thermal-loop and C4 reference YAML validated; the loop and
  reference winter/summer entries ran through the CLI with passing balances.
- The C4f `compare-reference` adapter ran on winter and summer exports; all
  topology-required aggregate metrics were available. Separate fictitious
  collector fields remain unavailable by design; partial years have no annual
  deviation.
- `npm run build` and `npm test` passed in `viewer` (three test files).
- Ten offline Chromium cases passed: C4f boiler-buffer charging path, the five
  existing C3/irregular result-tool cases, seasonal seeking, missing measurements
  and both portable Plotly exports. The existing locally installed Chromium was
  selected with `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`.

Replay draws buffer charging from the pellet boilers for this topology and
retains the solar-buffer path for C3. Physical restart resets boiler/control
history and source labels while retaining water/soil state, as documented above.
No annual run, automatic equipment resizing, retrospective balance repair or
parameter search was performed.

Saved runs with an explicit single-source routed layout can update their summary
and monthly/annual JSON without simulation:

```sh
uv run --locked python -m enersyslab.refresh_heat_attribution RUN_DIRECTORY
```

Native CSVs and physical balances remain unchanged. Replay and the C4f comparison
mapping can evaluate the saved receiver exchanges directly. The annual receiver
regression (1289 MWh demand) gives 832.473 MWh solar, 456.521 MWh pellet and
64.58% demand coverage; the rounded inputs leave 0.006 MWh unallocated.
