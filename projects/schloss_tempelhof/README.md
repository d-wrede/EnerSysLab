# Schloss Tempelhof: first TRY thermal-system example

This is an **uncalibrated example**, not a prediction of the installed system.
All equipment sizes, water properties, demand coefficients, controller settings,
initial conditions, soil temperature, collector orientation and albedo are
**assumptions**. Only the TRY grid location and supplied weather/provenance are
site-specific. Local weather and generated results remain outside Git.

## Reproduce from the repository root

The locally supplied TRY2015 representative year is required. There is no
implicit download or substitution with synthetic weather.

```bash
uv run --locked enersyslab import-try \
  data/weather/schloss_tempelhof/dwd_try/original/TRY_491281102057/TRY2015_491281102057_Jahr.dat \
  --output data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr
uv run --locked enersyslab prepare-solar \
  data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr/weather.csv \
  --output data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr/solar.csv \
  --latitude-deg 49.12812418 --longitude-deg 10.20565679 \
  --tilt-deg 40 --azimuth-deg 180 --albedo 0.2
uv run --locked enersyslab validate projects/schloss_tempelhof/scenarios/try_typical.yaml
uv run --locked enersyslab simulate projects/schloss_tempelhof/scenarios/try_typical.yaml \
  --duration-s 259200 --output results/schloss_tempelhof/smoke
uv run --locked enersyslab simulate projects/schloss_tempelhof/scenarios/try_typical.yaml \
  --output results/schloss_tempelhof/try_typical
```

The first run covers three January days; the second covers 31,536,000 s
(8760 hours). `--duration-s` overrides only the run duration and is validated.
The manifest records the effective duration as well as hashes of the original
YAML files. Relative paths in YAML resolve against the scenario file.

The source TRY checksum is
`792e7a023d925d12605435d4be6557e799ac8acc7d6412a92c46b4cb3460d226`.
See [weather provenance](../../docs/weather/schloss_tempelhof_try.md).

## Physical and control assumptions

The solar circuit is `PTES → pump → collector → PTES`. The load circuit is
`PTES → pump → biomass boiler → consumers → PTES`. Both have explicit return
connections and prescribed equal inlet/outlet flows. There are no pipe losses,
pump electricity, pressure calculations or transport delay. The solar command
represents an ideal modulating heat-transfer fraction/bypass. A separate sampled
hysteresis controller in `controls.yaml` enables the solar pump at >=20 kW
potential useful heat and disables it at <=5 kW, with a 300 s sample period.
It also requires a potential collector outlet at least 5 K above the PTES
receiving layer to start and stops at a difference <=2 K. A physical admission
guard closes the circuit if the actual calculated outlet is too cold.
The enabled flow equals the configured nominal flow; disabled flow and solar
heat are zero. The observation includes the collector's temperature taper.
See [pump timing, exports and comparison](../../docs/solar_pump_hysteresis.md).
The historical fixed-pump storage comparison script explicitly uses
`controls_ptes_comparison.yaml`. The operational stratified scenarios use
`controls.yaml`. The supply pump is still uncontrolled at 8 kg/s; see the
[physical plausibility review](../../docs/ptes_1d_tempelhof.md#physical-plausibility-review-2026-12-06)
for the required coupling and operating-control corrections.

The 5000 m³ PTES is perfectly mixed, with constant water density and heat
capacity, UA = 250 W/K and constant surroundings at 283.15 K. It has no
stratification. Its initial temperature is 333.15 K. Energy change is relative
to this initial state, not an absolute usable storage inventory. Stored heat
can be below the consumer's useful temperature. Signed loss can become heat
gain if the surroundings are warmer than the tank.

The 2000 m² collector uses
`Q_available = A * max(0, eta0 * G_POA - a1 * (T_in - T_air))`, with
`eta0=0.78`, `a1=3.5 W/(m² K)`. Inlet temperature approximates collector fluid
temperature. There is no collector thermal capacity, quadratic loss,
incidence-angle modifier, shading, snow, freezing or stagnation model.
The local solar controller admits fraction
`clip((363.15 K - T_store) / 2 K, 0, 1)` of available heat. Rejected/curtailed
solar heat is excluded from reported useful solar yield.

The boiler supplies up to 500 kW thermal output. Its local controller requests
`max(0, m_dot * cp * (min(T_required, 353.15 K) - T_in))`.
Thermal output is capped by the design rating; fuel energy is thermal energy
/ 0.85. It has no minimum firing rate, ignition energy, timers or inertia.
Both controllers are deterministic, memoryless functions evaluated continuously
by the solver; they do not represent sampled hardware controllers or safety.
Each actuator has exactly one owner declared in `controls.yaml`.

Synthetic demand is `30 kW + 20 kW/K * max(293.15 K - T_air, 0)` below
288.15 K outdoor temperature; above that heating limit only the 30 kW base load
remains. The steady model has an intentional discontinuity at the heating
limit, no building thermal capacity and no measured consumption calibration.
The supply heating curve rises linearly from 318.15 K at 288.15 K outdoors
to 343.15 K at 261.15 K outdoors and is clipped at both ends. Fixed consumer
reference return is 308.15 K. Delivered heat is

```text
f = clip((T_actual_supply - T_return) / (T_required - T_return), 0, 1)
Q_delivered = min(Q_demand * f, max(0, m_dot * cp * (T_actual_supply - T_return)))
Q_unmet = Q_demand - Q_delivered
```

This explicit emitter approximation gives partial delivery below the heating
curve requirement and never extracts heat below the reference return. Required
supply and actual boiler outlet temperature are distinct. At partial demand the
actual return can be warmer than its reference. Biomass can also charge storage
when maintaining the supply setpoint produces more heat than consumers extract.

## Horizontal radiation to the collector plane

Transposition is an **offline** step (`prepare-solar`), producing hourly
`solar.csv` plus `solar.metadata.json` with geometry, method and checksums.
Runtime rejects a modified solar file or one prepared from different weather.
DWD `B` is direct **horizontal** radiation; `D` is diffuse horizontal radiation.
Both are preceding-hour means. The time origin is January 1 00:00 fixed MEZ
(UTC+01:00, no DST), with no observed calendar year assigned to TRY2015.

The implementation evaluates the approximate
[NOAA solar-position equations](https://www.gml.noaa.gov/grad/solcalc/solareqns.PDF)
at each hour's midpoint of an abstract 365-day year. Equation of time and east
longitude convert MEZ to apparent solar time. The solar unit vector is expressed
as east/north/up; its dot product with the collector normal gives `cos(theta)`.
Azimuth is clockwise from north: the assumed 180° is south; assumed tilt
`beta=40°` is measured from horizontal.

```text
GHI = B + D
G_beam = B * max(cos(theta), 0) / max(cos(zenith), 0.1)  [sun above horizon]
G_beam = 0                                            [sun below horizon]
G_sky = D * (1 + cos(beta)) / 2
G_ground = GHI * albedo * (1 - cos(beta)) / 2
G_POA = G_beam + G_sky + G_ground
```

The [isotropic sky model](https://pvlib-python.readthedocs.io/en/stable/reference/generated/pvlib.irradiance.isotropic.html)
and [beam/sky/ground decomposition](https://pvlib-python.readthedocs.io/en/stable/reference/generated/pvlib.irradiance.get_total_irradiance.html)
are used without a pvlib runtime dependency. Assumed albedo is 0.2. The
`cos(zenith)` floor of 0.1 limits ill-conditioned low-sun reconstruction of DNI;
it intentionally reduces low-sun beam estimates. Below-horizon midpoint beam
is discarded even if the hourly mean includes sunrise/sunset radiation. Sky and
ground components remain as given. Midpoint geometry, isotropic sky and the
low-sun treatment are approximations, not measured collector-plane irradiance.

Each derived POA value is treated as an hourly mean and held over the source
hour. Horizontal input energy remains unchanged in `weather.csv`; transposition
changes incident energy by the documented orientation factors. POA incident
energy integrates exactly over irregular subhour steps, with no interpolation
of radiation across hour boundaries. Temperature is still interpolated linearly
between hourly centres, holding the first/last sample over the outer half hour.

## Outputs, numerical handling and verification

`energy_balance.json` and stdout provide useful solar yield, boiler thermal and
fuel heat, requested/delivered/unmet demand, signed storage losses, incident POA
energy per m², and storage energy change, in SI units. Convert J to MWh with
`3.6e9`. Acceptance checks are

```text
storage residual = delta_E_store - E_solar - E_boiler + E_delivered + E_loss
load residual = E_demand - E_delivered - E_unmet
limit = 1e-3 J + 1e-8 * max(|delta_E_store|, E_solar, E_boiler, E_delivered, |E_loss|)
```

Both residuals must meet this limit or the CLI exits unsuccessfully.
`ptes.csv` retains every accepted integration step, including initial state:
actual `time_s`, `dt_s`, temperature and all seven integrated energy channels.
This native trace is never resampled; rejected trial states are excluded.
`manifest.json` records validated plant/scenario, exact input/source/lock hashes,
weather/solar metadata hashes, git revision, solver settings and step statistics.
The source hashes also identify modifications beyond the recorded git revision.
There is no random demand generation or implicit annual weather repetition.

PathSim RKBS32 owns integration, rollback and hourly `Schedule` events. The
adapter reduces the declared zero-capacity series components to tank inlet
streams, then calls the mixed-water enthalpy model. The adapter supports exactly
one mixed tank, collector, boiler and load, with two closed tank paths and any
consistent prescribed pumps; it rejects bypass cycles and unsupported models.
One PathSim ODE integrates tank temperature and all energy channels at the same
RK stages. Each interval's endpoint stage sees the old radiation; only the
accepted event switches the next step to the new radiation. At the final weather
endpoint, temperature uses the last sample and radiation uses the last held
interval; the half-open provider itself remains unchanged.

Synthetic tests check curtailed solar heat, heating-curve delivery, undersized
backup/unmet heat, controller ownership, topology restrictions, hourly step
alignment, rejected trials, exact POA integral, storage/load balances and exact
repeatability of accepted states after reset. They require no private TRY data.
For actual execution results see [the run record](../../docs/schloss_tempelhof_run.md).


## Optional stratified PTES comparison

`plant_stratified.yaml` and `scenarios/try_stratified.yaml` select
`stratified_water_1d` with the optional `tes-1d` extra. The fixed-flow mixed baseline
`scenarios/try_mixed_comparison.yaml` starts at 60 °C, as does this variant.
The operational stratified scenario uses the controlled solar pump in
`controls.yaml`; the comparison script explicitly overrides both models to
`controls_ptes_comparison.yaml` for the historical fixed-pump experiment.
The PTES has five equal-volume layers;
both stratified scenarios define a full 365-day TRY year. Execute through the
same CLI:

```bash
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/try_stratified.yaml \
  --duration-s 259200 --output results/ptes-stratified
uv run --locked --extra tes-1d python scripts/compare_ptes.py
```

Plot a saved stratified run, including every exported PTES layer:

```bash
uv run --locked enersyslab plot results/ptes-stratified --show
```

`plots/ptes_layers.png` shows each layer temperature in °C over native time.
The legend gives cell-centre heights when saved in the manifest, otherwise the
exported layer indices. Older TES-1D results are supported without rerunning
the simulation. Mixed-tank runs such as `try_typical` have only one storage
temperature and cannot produce a layer plot.

See the [coupling contract and comparison record](../../docs/ptes_1d_tempelhof.md)
for explicit geometry/port assumptions, interval feedback, separate TES and
circuit energy accounting, engineering tolerances and annual results.

### Historical annual solar pump comparison with five layers

```bash
uv run --locked --extra tes-1d python scripts/compare_solar_pump.py \
  --output results/solar-pump-annual-5layers
uv run --locked enersyslab plot results/solar-pump-annual-5layers/fixed
uv run --locked enersyslab plot results/solar-pump-annual-5layers/controlled
```

The operational annual entry point is `scenarios/try_stratified.yaml`; it uses
the controlled solar pump. The comparison command above is retained only for
explicit diagnostic experiments.

Both comparison runs use the same five-layer, 5000 m³ PTES, initially 60 °C, the full TRY
weather year (8760 h), and a maximum coupling interval of 150 s. The scenarios
retain their 75 s interval for direct CLI runs; the comparison script explicitly
overrides it equally for both variants. Results and generated YAML are kept in
this separate directory to preserve the earlier 20-layer comparison.
The existing controller switches nominal flow based on useful collector power
with temperature-dependent collector performance and storage temperature
curtailment; it is not a differential-temperature pump controller.
At this resolution, upper and lower ports from different circuits share cells.
The current held-input coupling can then produce a large interface energy
mismatch despite a closed internal storage balance. Inspect
`interface_within_tolerance` in each `energy_balance.json` before interpreting
heat yields or comparing controllers; the five-layer annual runs fail this gate.
See [pump control and comparison details](../../docs/solar_pump_hysteresis.md).

### YAML input units

Plant, controls and scenarios use `schema_version: '0.2'`. Absolute temperatures
use `*_deg_c`, including initial storage profiles (`temperatures_deg_c`), and
thermal powers use `*_kw`. Temperature differences (`proportional_band_k`),
water properties, volume, mass flow and solver step sizes keep their units.
Legacy `0.1` YAML files with K/W fields remain supported. Parsing converts once
to the canonical `0.1` SI configuration; manifests retain this normalized
plant/controls/scenario and hashes of the original input files.

## Integrated validation with local controls

Run `uv run --locked --extra tes-1d python scripts/validate_plant.py` from the
repository root for six synthetic operating regimes, temporal refinement and
5/10/20-layer sensitivity. Add `--annual` for the operational TRY year at
150/75 s, with native traces, physical diagnostics and plots. Prepared weather
is required only for the year. The combined assessment starts unapproved and
marks the year evaluable only after its mandatory checks pass. See
[acceptance policy and model limitations](../../docs/integrated_validation.md).

## Solar-70 reference scenario

`scenarios/tempelhof_solar_70.yaml` uses a 10,500 m³ square PTES frustum with
52/21 m upper/lower sides and water height adjusted to 7.434505546 m. Lid and
top side strip use U = 0.15 W/(m² K) against TRY air; deeper sides and floor
use transient soil chains (10 m, ten cells, initial/far temperature 10 °C).
It has a 3,020 m² gross equivalent collector field, a provisional TRY2015
profile normalized to 1,289 MWh/a, 60 °C supply, 45–55 °C return reference and
500 kW pellet backup. Prepare its local inputs first with
`uv run --locked python scripts/prepare_tempelhof_solar_70.py`.
See [assumptions, reproduction and Solites comparison](../../docs/tempelhof_solar_70.md).

## Two fields, direct supply and existing buffer

The second Task-1 variant is `scenarios/tempelhof_direct_buffer.yaml`: separate
220/2,800 m² gross collector fields, a 15 m³ mixed buffer, solar direct delivery,
buffer/PTES discharge priority and network-only pellet backup. It shares Task
1's prepared weather/load, PTES design and initial profile. Temperature margins
are configurable in `controls_tempelhof_direct_buffer.yaml`.
[Assumptions, commands and separated outputs](../../docs/tempelhof_direct_buffer.md)
document the combined comparison against Task 1 and the **70.7% Solites reference**.

## Modular Solar-70 entry points

`plant_modular_solar_70.yaml` and `controls_modular_solar_70.yaml` migrate the
complete common field, pipe pair, transient-ground PTES, stratified 15 m³ buffer,
independent storage circuits and two-boiler network to the shared `plant-1`
runtime. Physical component dictionaries and controller settings match the
original Solar-70 YAMLs exactly. Assembly roles, identified links, execution
groups, explicit initially-off boilers and forcing-source references are
structural configuration changes. The common runtime keeps its native PathSim
clock, acceptance barrier and configured joint iterative coupling.

Prepare the existing local weather/solar/demand inputs as described above, then
run from the repository root:

```bash
# Prepare local weather/solar/demand as described above, then validate.
uv run --locked enersyslab validate \
  projects/schloss_tempelhof/scenarios/modular_solar_70.yaml

# Short runs; omit --duration to use the configured 24 hours.
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/modular_solar_70_summer.yaml \
  --duration 30m --output results/modular-solar70-summer
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/modular_solar_70_winter.yaml \
  --duration 30m --output results/modular-solar70-winter

# Saved-run tools need no TES dependency or physical model reconstruction.
uv run --locked enersyslab plot results/modular-solar70-summer --max-points 1000
uv run --locked enersyslab plot results/modular-solar70-winter --renderer matplotlib
uv run --locked enersyslab replay results/modular-solar70-summer --step-s 150
# Open results/modular-solar70-summer/replay.html in a browser.

# Physical restart: profiles only, new scenario time and energy books.
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/modular_solar_70_winter.yaml \
  --duration 30m --initial-state-from results/modular-solar70-summer \
  --output results/modular-solar70-restarted

# Existing lightweight diagnostics; Pyinstrument is optional.
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/modular_solar_70_summer.yaml \
  --duration 30m --profile --output results/modular-solar70-profile
uv run --locked --extra tes-1d --extra profiling enersyslab simulate \
  projects/schloss_tempelhof/scenarios/modular_solar_70_summer.yaml \
  --duration 30m --profile --profiler pyinstrument \
  --output results/modular-solar70-stacks
```

The full-period entry preserves the original 365-day forcing coverage; validation
does not execute that period. The short entries each run 24 hours at maximum
75 s: January 1 and July 1 of the prepared TRY year, respectively. Their source
offsets select weather/demand, while the original water/soil initial states are
applied at each run's own time zero. These are representative integration
windows, not seasonally warmed inventories or annual-yield predictions.

A short synthetic complete-plant case requiring no local data is available as
`examples/modular_routing/scenario.yaml`. Regular `validate`/`simulate` detect the
supported configuration from its YAML discriminator; `validate-modular` and
`simulate-modular` remain compatible aliases with the same restart/duration and
profiling options. `--duration-s` is also supported. Overrides shorten the run,
retain forcing events inside it, and leave the YAML files unchanged. The terminal
prints accepted intervals, demand/delivered/unmet/pellet heat and balance status.

`modular_configuration.json` remains the revalidatable normalized configuration;
`modular_result.json` remains the accepted-interval SI audit archive for `plant-1`.
The existing `manifest.json`, component CSVs, `energy_balance.json`,
`routing_summary.json`, `calendar_energy_report.json` and `restart_state.yaml`
now serve the standard saved-run tools. Portable CSVs use °C/kW/kWh; Python's
saved-run reader returns SI. Initial temperatures and ground profiles are real
initial states; unknown initial interval powers remain absent (NaN in CSV).
Profiles, header means, withdrawal means and actual net port exchanges stay
distinct. Monthly and run totals include routing splits, boiler fuel/loss/useful
energies and starts. The calendar report's water inventory combines PTES and
buffer; its displayed layer profile belongs to PTES. Non-boiler delivery includes
initial inventory and is not a solar-origin tracer.

Replay reuses the existing fixed Tempelhof renderer and saved explicit roles,
including arbitrary supported component IDs. It supports one routed assembly,
one PTES, one buffer and the existing cascade symbol; other modular reference
assemblies support plots but have no matching replay layout. Source offsets apply
to replay weather, sun and calendar labels as well as monthly reporting. Verified
original weather is optional for replay export; the exported HTML plays offline.
The existing renderer retains its aggregate boiler and buffer symbols.

Restart loads PTES water layers, all soil cells and buffer water layers through
the existing YAML unit mechanism, replacing each complete saved component state.
It resets clock, forcing position to the selected scenario's source offset,
controller/boiler state and all energy books. This is not a numerical checkpoint
or seamless continuation; ground inventory changes are relative to the restarted
profile. `validate --initial-state-from ...` checks compatibility before a run.

Profiling writes the existing `diagnostics/` files, with component TES copy/advance
scopes, routing/execution-group work, outer coupling evaluations, native solver
acceptance/rejection, recording and export. With profiling off no timing wrappers
are installed. Ordinary CLI runs disable full per-attempt rollback fingerprints;
programmatic runtimes retain the audit hook for targeted rejection tests. Result
history and scalar attempt records grow linearly; no historical rows are copied
into each fingerprint. Broader seasonal/annual validation belongs to C3d. The old
`scenarios/tempelhof_solar_70.yaml` remains executable through `simulate`.

For technical comparisons of existing complete-year archives, use
`uv run --locked python scripts/compare_modular_solar70.py LEGACY MODULAR
--output /tmp/solar70-comparison.json`. It checks physical configuration,
initial storage states, controls and forcing hashes before comparing energies.
It streams the original SI `plant-1` archive and portable legacy CSV, retaining
monthly totals and daily noon temperature/mode samples. Non-boiler network
heat is delivered heat minus pellet heat and includes initial storage inventory;
it does not identify heat generated by solar collectors during that year.

The 75 s communication bound is not an external LTE estimate. Charge-active-set
recovery conservatively suppresses solar charging when the joint interval solve
fails. Different nonlinear solvers can consequently produce similar annual
energies but different boiler start/abort counts and short supply-temperature
transients. Agreement of annual energy totals does not certify these switching
trajectories or unrestricted replacement of the original runtime.


For bounded seasonal performance regressions, use
[`benchmark_modular_seasons.py`](../../scripts/benchmark_modular_seasons.py)
with an existing reference archive, as described in
[performance diagnostics](../../docs/performance.md#independent-seasonal-full-plant-regression-windows).
It creates independent one-day or seven-day windows with seasonal water/soil
inventories and original weather/solar/demand offsets; it never runs a year.

The modular routed buffer also accepts the existing `mixed_water_tank` model:
retain its volume and total UA, replace the layer profile with scalar
`temperature_deg_c` of equal initial inventory, and remove stratified-only design
fields. This uses the same held ideal-exchanger powers and analytical evolution
as the legacy mixed buffer. It changes physical model fidelity. Use the store
group's `nonlinear_solver: production` with `strategy: iterative` as reference,
or `strategy: explicit` for guarded explicit external PTES coupling, including
transient soil. Actual withdrawals and all strict conservation gates must still
pass; internal TES substeps are retained. The generated modular `scenario.yaml`
is a standard CLI entry point. The default stratified Solar-70 YAML retains its
physical parameters and selects the production nonlinear solver; `hybr` remains
selectable for numerical comparisons.

Numerical `detailed` (75 s), `engineering` (300 s) and `screening` (900 s)
profiles are available for `plant-1` scenarios. They preserve the selected physical
models and coupling strategy. See [profile selection and short comparisons](../../docs/performance.md#numerical-profiles-and-short-accuracy-comparisons)
before using coarser intervals on a changed installation.


The modular runtime is the regular development path. The mixed-buffer,
explicit-PTES engineering candidate has a regular YAML entry point:

```bash
uv run --locked enersyslab validate \
  projects/schloss_tempelhof/scenarios/modular_solar_70_engineering.yaml
```

It preserves the C3g benchmark plant, controls, water/soil initial state and
forcing, with strict 300 s numerics. The resumed C3h.3 annual validation passes
runtime gates and the selected annual/monthly energy requirements. This is the
recommended regular entry for that energy-study purpose. The 300 s configuration
fails the predeclared local 0.1 K buffer criterion (0.374 K versus 75 s); use the
finer reference entry for transient investigations:

```bash
uv run --locked enersyslab validate \
  projects/schloss_tempelhof/scenarios/modular_solar_70_detailed.yaml
```

The 75 s run is a numerical reference, not physical truth. Short 75/37.5 s
comparisons support local refinement, without certifying a finer full year.
All three years retain about 43.5 MWh unmet demand and roughly 1234 hours below
the supply setpoint; these plant/model limitations are not repaired by numerical
agreement. Controller switching trajectories are sampling-sensitive.

See [compact acceptance evidence](../../docs/evidence/solar70_c3h3_acceptance.json)
and [bounded diagnostics](../../docs/performance.md#bounded-release-acceptance-and-horizon-probes-c3h3)
for fixed budgets, initial abort, work, accuracy restrictions and retained artifacts.
The actual engineering year produced nine plots, a full replay, all portable
accepted-step CSVs, physical restart and successful restart compatibility
validation. The bounded worker stores a compact `acceptance.json` alongside
these files. The legacy executable reference remains available.
