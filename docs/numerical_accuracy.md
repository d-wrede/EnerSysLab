# Numerical accuracy, performance and validation

**Status:** Engineering guidance and scoped evidence through C3h.2, 2026-12-14.
Tolerance studies, generalized benchmark YAML, performance regressions and
saved-result validation are implemented; C3h.3 release acceptance remains open. This guide does not prescribe universal solver tolerances or certify
arbitrary plants. The current CLI and diagnostics are documented in
[performance.md](performance.md); physical methods in [numerical_methods.md](numerical_methods.md).

## 1. Accuracy is a property of the question, not of a residual

Keep these error sources and modeling choices separate:

| Category | Examples | Evidence needed |
| --- | --- | --- |
| Model fidelity | Mixed versus stratified tank; stationary versus dynamic pipe | Comparison with the required physical behavior and measurements where available |
| Parameter/input uncertainty | Collector fit, soil properties, hourly weather/load | Provenance, plausible ranges and sensitivity, separately from numerics |
| Spatial discretization | TES water layers and soil cells | Mesh refinement, actual geometry and state profiles |
| Temporal discretization | Communication interval, internal integration, sampling | Compare with finer intervals under identical physics and forcing |
| Algebraic error | Incomplete header, temperature, flow or power closure | Actual residuals, independent physical admission and interface checks |
| Conservation defect | Artificial energy at a model boundary | Independent signed and cumulative absolute balance errors |
| Reporting resolution | Sparse samples, downsampled plots, interval means | Native time semantics and sufficient resolution for the metric |

A small residual does not prove a good continuous-time solution. A closed
energy balance does not prove correct physical parameters, correct switching,
or convergence in time. A finer numerical result is a comparison reference,
not physical truth. For a seasonal energy study, resolving every short valve
transition may have no decision value. For control development, a small annual
energy difference can hide significant peak-temperature or service errors.

## 2. Engineering targets and invariants

The P1 targets are provisional, application-dependent assessment rules, not
new solver defaults or automatic authority to relax checks.

| Quantity | Assessment rule |
| --- | --- |
| Key long-term energy metrics | Aim for 1–2% numerical deviation; up to 5% requires justification against the actual decision |
| Artificial interface energy error | Aim for cumulative absolute mismatch below 0.5% of relevant throughput; specify interface and period |
| Storage temperatures | Typically investigate differences of 0.1–0.5 K; accept/reject by effect on relevant physical and control behavior |
| Outer algebraic temperature residual | Historical P1 orientation: 0.001–0.01 K; C3g.1/C3g.2 retain 1e-10 K defaults and assess explicit temperature/budget pairs |
| Control timing | Resolve the controller dynamics and events relevant to the study |

Use absolute criteria near zero. Example: a 1 kWh change can be large in percent
for a short unmet-heat period but unimportant for annual energy, or important
for service at that very time. Compare both absolute and relative values.
A desired temperature setpoint is not necessarily a physical maximum; delayed
control action and overshoot may be acceptable if independently justified.
Actual material/model/operating limits, finite states, mass conservation, internal
component energy conservation, transaction correctness and physical admission
remain mandatory. Do not equate idealized routing caps with verified hardware
safety; real control has independent protection.

## 3. Conservation, coupling errors and consistent tolerances

For an accepted interval and constant water properties, write the physical
energy entering a store as `E_port = dt*m_dot*cp*(T_in-T_out_mean)`. Compare it
independently to the assembly's signed energy claim `E_claim`. For each physical
member and logical circuit retain

```
e_k = E_port,k - E_claim,k
D = sum(e_k)                 # signed cumulative mismatch
A = sum(abs(e_k))            # cumulative absolute mismatch
R_store = delta_inventory - sum(E_port) + E_loss
```

Use signed quantities with one explicit orientation. Check water and ground
inventories separately; water-to-soil heat is internal to their combined
boundary. Do not sum absolute errors after different interfaces have cancelled.
Account for actual net port mass/enthalpy, gross useful circuit energy, component
loss, inventory and demanded/delivered/unmet energy independently. Do not count
initial heat as solar heat produced within the simulated period.

The existing strict numerical gate is `1e-3 J + 1e-8 * energy_scale`. The
coupling checks use net useful member or circuit energy scales, not large
absolute cp*T enthalpies. Exact scale selection remains check-specific; inspect
the contract and actual effective manifest. Independent port consistency can
legitimately use absolute enthalpy, but it is a poor denominator for an allowed
artificial useful-heat error.

For one interface with fixed m and cp, a temperature mismatch delta_T contributes
`abs(delta_E) = abs(m_dot)*cp*abs(delta_T)*dt`. If the gate scale is useful heat
`abs(m_dot)*cp*abs(T_lift)*dt`, its relative term limits mismatch to
`1e-8*abs(T_lift)` K plus `1e-3/(abs(m_dot)*cp*dt)` K from the absolute term.
For a 20 K lift the relative term is about 2e-7 K. At 0.01 K mismatch, the
approximate useful heat error would be 0.05% for the same lift. For 10 kg/s,
cp=4180, dt=900 s and mismatch 0.001 K, the interface error is 37,620 J
(0.01045 kWh). A 10 K lift transfers 104.5 kWh: the mismatch is 0.01%, but the
strict gate at that useful heat scale is only about 3.76 J.

This explains why a looser temperature criterion alone can fail a stricter
subsequent energy gate. It does not show that loosening both will accelerate
the actual nonlinear solver. In C3f, 0.001/0.01 K probes failed existing
interface gates. C3g retained the strict gates and did not measure a coordinated
tolerance sweep. No approximation budget was added by C3g; the C3g.1 opt-in
contract follows. C3g's explicit path already closes exchanges to roundoff in its tested conditions; loosening that check
cannot reduce a TES iteration which is absent.

### Implemented opt-in interface budget (C3g.1)

For budget B=`interface_power_budget_w`, each circuit and member interface gate
adds `dt * B` J to `1e-3 J + 1e-8 * local useful energy scale`. The group sum
adds `number_of_circuits * dt * B`. Routed cumulative checks add
`2 * elapsed_time * B` per store and `4 * elapsed_time * B` at whole-system level
for the four interfaces. Longer intervals do not increase the allowance per
unit elapsed time. The default B=0 preserves strict operation.

Mass, port cp*T consistency, each storage's own water inventory/loss, ground
and boiler water/fuel invariants remain strict. No correction heat is injected.
Report signed and cumulative absolute error separately per interface, with gross
useful charge plus discharge as throughput, and inspect low-throughput cases.
The network solver's approximate station-law acceptance independently gains
`dt * network_power_tolerance_w`; primary enthalpy and physical operating limits
remain strict. Units and schema conversion are defined in
[architecture](architecture.md#routed-numerical-requirements-and-comparison-tools).

## 4. Effective numerical parameters through C3h.2

| Parameter | Reported current value / semantics | What it can affect |
| --- | --- | --- |
| Communication maximum | 75, 300, 900 s profiles; explicit maximum overrides | Held boundary/control resolution and number of intervals |
| Outer temperature residual | 1e-10 K default, group `temperature_tolerance_k` override | Iterative interval closure; also stationary closure where used |
| Outer production solver | 40 convergence checks, 1e-4 K finite difference, six damping factors | Actual residual evaluations, candidate reuse and failure recovery |
| `hybr` alternative | `xtol=1e-10`, independent residual acceptance | Iterate termination, not a physical temperature-error certificate |
| Inner network balance | 1e-6 W | Relevant return/heat closure when iterative |
| Solar Brent flow search | 1e-13 kg/s reported at C3f | Flow localization, not direct temperature or energy accuracy |
| PathSim native LTE | abs/rel 1e-8/1e-8 for modular runtime | Native local error only, not the external TES error |
| PathSim native loops | 1e-10, up to 200 iterations reported at C3f | Only relevant native algebraic loops |
| Independent energy gates | 1e-3 J + 1e-8 * local energy scale | Actual balance and interface acceptance |
| TES internal steps | Actual stability/capability-dependent substeps | Internal numerical stability and withdrawal means |
| Recorder | Every accepted interval, actual time and dt | Reporting and memory cost, not solver accuracy |

The C2d 0.001 K header acceptance was local to that prototype, not the full
Solar-70 outer residual. A post-solve acceptance test is not a solver early-exit
criterion. Before investigating a parameter, verify it is actually read by the
active path and that a stricter downstream check does not nullify its effect.
Do not treat PathSim's native iteration count as the adapter's own Newton count.
A native LTE tolerance cannot refine external integration that supplies no LTE
estimate. Tightening it without relevant adaptive work has little purpose.

C3g.1 tested outer 1e-4/1e-2 K, network 0.1/10 W and solar flow
1e-5/1e-3 kg/s, with strict references and explicit interface budgets where
needed. LTE and native-loop tolerances were not varied because neither controls
the measured external D/E work. Results and negative findings are interpreted
in [section 9](#9-current-evidence-and-regression-gates-through-c3h2); these are
application experiments, not generic defaults.

## 5. Using the numerical profiles

For the current `plant-1` schema:

```yaml
scenario:
  numerical_profile: screening
  # Other required scenario fields remain unchanged.
```

| Profile | Maximum communication step | Intended starting point |
| --- | ---: | --- |
| `detailed` | 75 s | Finer control and temperature comparison |
| `engineering` | 300 s | Intermediate long-term and service assessment |
| `screening` | 900 s | Fast energy and design studies, after validation |

Remove an existing `max_dt_s` to use the selected default, or set it explicitly
(e.g. 600) to override. These profiles currently differ **only in maximum
communication step**, not model fidelity, control policy, solver tolerance or
interface budget. A resolved saved scenario includes both the profile name and
effective maximum. Changing only its profile name does not override its
explicitly resolved `max_dt_s`.

The requested maximum need not equal actual step size. Hourly forcing and input
events and native controller schedules may shorten a step. In the routed
assembly, commands are derived from accepted interval-start observations and
held; there is no separate fixed controller clock. Internal TES water substeps
occur inside one advance without repeating the full plant solve. Ground
stability is separate; an unsafe configured step must be rejected. Hourly
irradiation/demand retain their interval energy and the original calendar
position. Larger steps do not justify inaccurate forcing interpolation.

The current `compare-profiles` command compares two profiles for a supplied
modular scenario and initial state, without needing a legacy annual archive:

```bash
uv run --locked --extra tes-1d python scripts/benchmark_modular_seasons.py \
  compare-profiles --modular-scenario YOUR_SCENARIO.yaml --duration-s 86400 \
  --reference-profile engineering --candidate-profile screening \
  --output /tmp/profile-comparison
```

It writes ordinary result exports, normalized configurations and
`profile_comparison.json` (energy differences, starts, accepted dt/control
intervals, internal substeps, withdrawal mismatches and interface errors).
The selected profiles replace the YAML maximum for this comparison; other
explicit group overrides stay in force. The tool is not an automatic tolerance
optimizer or guarantee of compatibility with every layout. Check supported
channels and capability constraints. See the [actual usage guide](performance.md#numerical-profiles-and-short-accuracy-comparisons).

## 6. Reusable accuracy-study procedure

1. Define the engineering question, important output metrics and acceptance
   limits before looking at speed. Select the physical model and control policy.
2. Select project-specific independent windows that exercise relevant operations
   (not necessarily seasons): high loads, charge/discharge, low flows, transitions,
   near-full/empty stores, source startup and relevant constraints.
3. Prepare identical forcing, calendar, geometry, model parameters, controller
   configuration and initial states for each reference/candidate pair. Preserve
   water and soil profiles separately, and controller/boiler state when available.
   Document common reset if missing. A physical restart is not a full checkpoint.
4. Begin with a short matched reference; vary step OR tolerances for attribution.
   Test a useful combination only after the individual effects are understood.
   Compare model changes in a separate study, preserving equivalent inventory
   when changing representation. Avoid exhaustive matrices.
5. Check every mandatory physical gate. Compare relevant energies, endpoint
   temperatures/inventories at common times, actual intervals, event counts,
   operating modes, unmet load, temperatures near limits and fallback behavior.
   Integrate native interval energy on comparable windows. Do not interpolate
   discrete switches into fractional starts or compare interval means as endpoints.
6. Measure unprofiled integration time separately from setup/export/plotting;
   record repeated runs when needed to distinguish small gains from noise.
   Profile separately and count actual work, including failed attempts. Select
   the cheapest acceptable candidate for that application, not the largest step
   universally. Refine or investigate if the decision changes materially.
7. Persist the settings, results, scope and limitations. Reuse the same windows
   for end-to-end regression after major changes. A full year is needed only for
   relevant annual/state-drift questions or final acceptance, not each iteration.

Independent windows with supplied checkpoints are not a concatenated seasonal
time series. Do not sum their inventory changes as if they were one physical year,
annualize their solar heat or assume that a near-full PTES and unusual weather
are adequately represented. Runtime extrapolation is only a scale estimate;
annual memory/export costs and changing active sets may change it.

### Implemented independent benchmark YAML (C3g.2)

The separate version-1 benchmark uses the existing validated scenario loader,
runner and comparison functions. A public executable benchmark is
[examples/modular_plant/benchmark.yaml](../examples/modular_plant/benchmark.yaml):

```bash
uv run --locked --extra tes-1d enersyslab compare-numerics \
  examples/modular_plant/benchmark.yaml --output /tmp/comparison.json
```

```yaml
benchmark_version: '1'
scenario: scenario.yaml
windows:
  load_transition:
    start_s: 0
    duration_s: 60
reference:
  profile: detailed
  max_dt_s: 5
candidates:
  shorter_steps:
    max_dt_s: 2.5
criteria:
- section: history:solar
  channel: upper_temperature_k
  absolute: 0.1
```

Scenario paths resolve relative to the benchmark. Named windows supply source
calendar offsets, durations and optional owner initial states or physical
restart files; each is a fresh initial-value problem. Candidates inherit
reference settings and change only profile/maximum or allowed explicit numerical
overrides. Override paths use canonical SI, including for schema 0.2 scenarios.
Physical configuration, controls, coupling strategy and source data cannot vary.
There is no automatic search or ranking. See [performance](performance.md#general-numerical-benchmark-yaml-c3g2)
for override syntax, repetition/timing scope and initialization limitations.

Continuous endpoint temperatures use linear interpolation on the union of native
times within common coverage, without extrapolation. Interval means use exact
overlap durations of `(time-dt, time]`. Routing flags are held by interval;
boiler endpoint modes are held forwards. Discrete channels are never linearly
interpolated. Counts come from native observations and energies from native
summaries, inventories and boiler books. Unknown semantics and missing native
initial values remain unavailable. Interpolation cannot recover unrecorded peaks
or exact subinterval event times. `compare_time_grids` accepts explicit semantics;
existing Python callers retain the exact-common-time/equal-dt default.

Criteria select `summary`, `observations` or `history:<assembly-id>` and a channel.
All configured absolute and relative bounds must pass; history uses maximum
absolute deviation. Relative error is null near zero (default floor 1e-9 SI);
missing metrics cannot pass. Without criteria status is `not_assessed`.
Runtime failure produces a nonzero CLI exit; application rejection is reported
separately. Mandatory physical gates remain independent of these criteria.

JSON retains resolved settings/states, configuration/input/implementation hashes,
code identity, native metrics, work availability and failures. Only extensive
energies and measured durations are summed across independent windows; no annual
trajectory is inferred. Raw traces and private inputs remain local.

## 7. Evidence ledger: performance and validity

The following values capture the decisions, not a current guarantee. More
precise C3d–C3g handover values are retained in the compact
[JSON evidence](evidence/solar70_c3d_c3g_summary.json). Original reports remain
canonical for their own fixtures; C3d–C3g evidence here is transcribed from task
handovers and available current documentation, not a fresh benchmark. During
consolidation, 105 selected rounded timing, energy and boiler-start values matched
existing native archives. The JSON records archive hashes, recovered input/config
hashes and committed dependency locks. Installed versions at execution remain
unverified; other transcribed values are not thereby certified.

### Original investigations and migration

- Dec 9: stratified buffer and variable flow increased the coupled dimension;
  January day 1.225 s, July 5.567 s unprofiled, 1152/7008 outer residuals and
  2304/14016 store advances. July exclusive profile: solar 27.6%, TES advances
  20.8%, copies 20.5%. The mixed buffer alternative was faster but changed the
  physical/control behavior. See [Dec 9](performance_2026-12-09.md).
- C2d: 100 m3 weekly explicit-single versus iterative result had 0.0124%
  delivery-energy difference and 0.00822 K max final profile difference;
  large-store day was even closer. The comparison also changes the TES internal
  method. It does not prove accuracy for every stratified buffer/ground model.
  See [C2d](modular_coupling_c2d.md).
- C3d: matched full 365-day 75 s comparison with stratified buffer, 420480
  accepted intervals each. Legacy/modular simulation 1048/7884 s, export 111/93 s,
  residual evaluations 1291556/4550635, private advances 2583112/9101270,
  fallback counts 988/2152. Runtime ratio 7.52: residual work ratio 3.52 times
  total-time-per-residual quotient ratio 2.14 (not exclusive cost attribution).
  Useful solar −0.48%, network delivery −0.05%, pellet heat +0.71%; starts
  78 versus 106. PTES/soil end profile maximum differences 0.142/0.151 K.
  A selected two-hour threshold comparison gave 1/6 starts at 75 s and 1/11
  at 37.5 s, with temporary temperature differences up to 10.45 K (buffer) and
  15.37 K (network supply). Energy agreement alone did not justify full release.
- C3f restored the specialized solver, eliminated redundant post-convergence
  advances and routing work, and added mixed-buffer/explicit PTES options. The
  same-physics comparison must be kept separate from simplifying the buffer.

### C3f: day timings and actual work at 75 s

Single unprofiled measurements, simulation only, 1152 intervals each day.

| Variant | Winter s | Summer s | Residuals W/S | TES advances W/S |
| --- | ---: | ---: | --- | --- |
| A legacy stratified iterative | 1.28 | 5.21 | 1152 / 6949 | 2304 / 13898 |
| B modular stratified iterative | 1.87 | 5.08 | 1152 / 4539 | 2304 / 9078 |
| C legacy mixed iterative | 0.80 | 2.57 | 1152 / 5010 | 1152 / 5010 |
| D modular mixed iterative | 1.39 | 2.90 | 1152 / 3213 | 1152 / 3213 |
| E modular mixed explicit | 1.58 | 2.38 | 2304 / 4365 | 1152 / 1152 |

E's residual count is stationary work without TES advancement; compare operation
semantics as well as counts. B before C3f: 10.66/13.70 s, 11520/13181 residuals,
23040/26362 advances. Optimized days/weeks had no reported solver-driven branch
shutdowns. C/D/E four-week totals were 34.22/53.25/52.74 s, with matching energy
and temperature results to the reported precision. E removed repeated external
advances but was not universally faster than D and remained 54% slower than C
in these windows. Candidate/acceptance/recording and stationary closure then
accounted for much of the remaining cost. Prefer measured end-to-end behavior
over claims based only on one operation's acceleration.

### C3g: four independent seven-day windows, variant E

Windows start Jan 1, Apr 10, Jul 1, Oct 1. Matching seasonal water/soil/boiler
states were taken from the legacy reference archive; unavailable controller
state reset consistently. The initial states are not successive output states
of a single four-week run. C3f 75 s references were reused after configuration
checks. All accepted steps equaled the maximum and each PTES advance used one
internal step. No solver-driven branch shutdowns were reported.

| Communication step | 75 s | 300 s | 900 s |
| --- | ---: | ---: | ---: |
| Total integration time, s | 52.744 | 13.748 | 4.665 |
| Accepted intervals / PTES advances | 32256 | 8064 | 2688 |
| Full routing evaluations | 75997 | 19000 | 6329 |
| Useful solar heat, MWh | 45.3957 | 45.3765 | 45.3255 |
| Network delivery, MWh | 83.1061 | 83.1067 | 83.1076 |
| Unmet heat, MWh | 4.5174 | 4.5168 | 4.5159 |
| Pellet heat, MWh | 25.8462 | 25.8447 | 25.8412 |
| Max PTES temperature deviation, K | reference | 0.0413 | 0.0505 |
| Max buffer temperature deviation, K | reference | 0.1218 | 0.4698 |
| Boiler starts | 6 | 6 | 6 |

900 s gave about 11.31x speedup and −0.155% solar heat. Full routing evaluations
per interval were approximately 2.356/2.356/2.354: nearly all speedup is fewer
intervals, not fewer solver iterations per interval. No tolerance was relaxed.
The 900 s signed interface error was about −0.015 J, cumulative absolute net
error 0.025 J; per-circuit accumulated absolute error about 0.024 J. These are
separate diagnostic ledgers, not values to combine. All strict gates passed.
The highest weekly error fraction of useful storage throughput was 1.43e-13.
No store exceeded the configured 90 °C routing cap in these cases. On the winter
day, the small unmet-heat amount changed by −1.42 kWh (−6.73%); a 600 s boiler
start can be internally integrated correctly but only shown as a 900 s interval
mean. Short service/cycling questions need finer inspection.

Historically, C3g supported 900 s as an energy-study starting point for this
**particular** mixed-buffer explicit configuration and those windows. The C3g.2
combined comparison supersedes the routine-use recommendation: prefer engineering
with strict tolerances; reserve screening for coarse screening (section 9). A 365/28 extrapolation gives roughly 11.5/3.0/1.0 min pure
integration at 75/300/900 s, excluding setup/export. No C3f/C3g full annual run
was performed. Other layouts, layer counts, flows, constraints and initial
states require fresh short checks; the latest 900 s profile is not an annual
or universal accuracy certification.

## 8. Performance discipline and durable knowledge

Measure counts as well as time: accepted/rejected intervals, native solver
iterations, per-group residual and Jacobian evaluations, actual TES copies,
advances and substeps, stationary/routing solves, solar/pipe calls, active-set
retries and record/export work. Keep their definitions in the output. Use
exclusive timing categories for attribution; summing nested inclusive times
double-counts work. Do not compare profiled runtime to unprofiled baseline.
Prevent full history copies inside attempts; retain only necessary private state,
current diagnostic metadata and accepted samples. Audit cloning and cache
invalidation rather than removing isolation to save time.

After substantial runtime changes, run a short full-plant reference benchmark
under matched physics. Retain the previous baseline and compare outputs and
work counts; do not rely only on synthetic component speedups. Keep the
investigation summary and provenance, not a new prose report for every ordinary
implementation. The long-term deliverable is reusable method plus executable
comparison, not a growing collection of project-specific constants.

## 9. Current evidence and regression gates (through C3h.2)

### Tolerance sensitivity (C3g.1)

[Native tolerance measurements](numerical_tolerance_measurements.json) retain
source/lock/configuration/input hashes, dependency versions, initialization,
three unprofiled repetitions, work and accuracy for independent winter/summer
75 s days. D uses iterative PTES; E uses explicit PTES with the same analytical
mixed buffer. The strict reference is numerical, not physical truth.

Winter requires no outer Newton update; relaxing temperature convergence saves
no work. Network bisections fall from 218 to 84/36 at 0.1/10 W, but timings
overlap noise; summer needs no bisection and gains nothing. Both summer strategies
fail interface acceptance at 1e-4/1e-2 K without a matching budget. With 10/1000 W,
D's Newton updates fall from 527 to 144/0 and residuals from 3213 to 2063/1485.
Median summer integration falls from 2.920 to 2.172/1.738 s (D) and from 2.385
to 1.986/1.798 s (E). E retains one external advance per interval.

The moderate/coarse pair's largest storage-layer deviations are 5.74e-6/9.67e-4 K;
cumulative absolute interface errors are 0.004387/0.861092 kWh, respectively
0.00005219%/0.010245% of gross useful throughput. These observations justify
assessing a budget, not assigning a universal allowance. Solar Brent relaxation
is a negative result: fewer root iterations lead to more feasibility searches;
D summer's 90,244 total evaluations rise to 224,661/183,847. Keep 1e-13 kg/s.
See [the usage guide and complete findings](performance.md#tolerance-sensitivity-and-reusable-comparisons-c3g1)
for inventory errors, header residuals and the combined network probe.

### Combined communication-step and tolerance comparison (C3g.2)

[Native combined measurements](numerical_comparison_measurements.json) use the
[project benchmark](../projects/schloss_tempelhof/benchmarks/solar70.yaml), four
independent seasonal weeks, matched initial inventories and unchanged strict
network/solar tolerances. One unprofiled repetition per case makes small timing
gains indicative. All runtime gates pass; no application criteria were imposed,
so assessments remain `not_assessed`.

Step size dominates: strict engineering (300 s) takes 13.507 s versus 53.750 s
at detailed (75 s), about 3.98x faster, with maximum PTES/buffer differences of
0.0413/0.1218 K. Adding 1e-4 K / 10 W reduces engineering residual evaluations
another 7.9% and Newton updates 67.1%, but integration only another measured
4.8%; cumulative absolute circuit error grows from roundoff to 80.149 kJ.
Strict screening (900 s) takes 4.424 s, but spring buffer discharge differs by
0.5984% and buffer temperature by up to 0.4698 K. Its apparent mode-transition
counts can miss startup modes. Six native boiler starts persist in every case;
time below setpoint changes from 69.0 to 69.5 h at screening resolution.
The coarse screening pair removes Newton updates but adds 11.0596 MJ absolute
interface error for about 5.7% further measured runtime reduction. Signed sums
can cancel and must not replace the absolute measure.

Prefer **engineering with strict tolerances** for regular Solar-70 variant E
energy studies. Moderate settings are an explicitly assessed project option.
Use detailed and refinement for control/temperature questions; use screening
only for coarse screening after checking relevant outputs. Generic profiles and
strict defaults are unchanged. This supersedes the older C3g routine screening
recommendation, without invalidating its scoped measurements. A physical or
grey-box initial-guess predictor remains a possible future extension.

### Performance and result-tool regressions (C3h.1 / C3h.2)

Deterministic synthetic tests constrain calls, residuals, copies, advances,
substeps and retained-candidate reuse without machine-dependent timing assertions.
A separate [performance reference](performance_reference.json) and
[three-case YAML](../projects/schloss_tempelhof/benchmarks/performance.yaml)
measure initialization, integration, export and total time three times each.
Work and physical reproducibility are assessed independently of hardware.
Timing above +10% is a warning; above +20% is a potential regression. Confirmation
requires every current sample above the reference median by the limit and a
matching host/platform/Python/dependency environment. Exit 1 means failed work,
physics or confirmed timing regression; exit 2 means unavailable local inputs;
exit 0 can include warnings or unconfirmed potential regressions.
Reference replacement is deliberate, uses a new file, and requires review of
accuracy, environment and the previous implementation; do not raise limits just
to pass. Exact bounds, commands and phase scope remain in
[performance](performance.md#stored-performance-regressions-c3h1).

Saved-result regression tests validate the animation/replay, both plot backends,
portable export and physical restart through YAML/CLI runs, plus generated-run
browser assertions. Cases include both buffer models, 75/300/900 s, nonaligned
forcing, irregular accepted times and seasonal display coverage. Discrete
commands and modes retain their own edges; replay powers are conservative bin
means and may smooth peaks. Physical restart restores compatible water/soil
state, with fresh controller/boiler/clock/energy state; it is no full checkpoint.
See [replay tests and commands](replay.md#regression-checks-for-modular-result-tools)
and [plotting](plotting.md). These tool checks certify result handling within
their scope, not physical accuracy against site measurements or C3h.3 release.

### C3h.3 application criteria and qualified annual acceptance

The Solar-70 benchmark now declares 2% limits for major energy differences,
0.5 K for storage mean-temperature trajectories, and an absolute 1 MWh bound
for unmet heat in each independent weekly window. Equal zero energy channels
meet relative criteria; nonzero error against a zero reference still fails a
relative-only criterion. Runtime conservation criteria remain unchanged.

The annual application protocol was fixed before execution in
[compact acceptance evidence](evidence/solar70_c3h3_acceptance.json):
engineering against detailed uses 1% energy / 0.1 K, screening against engineering
2% / 0.5 K. Energy comparisons use a 1 MWh annual and 0.1 MWh monthly absolute
floor; unmet heat also has an independent 1 MWh absolute bound. Cumulative
absolute artificial interface energy must stay below 0.5% of storage circuit
throughput. Actual model validity, control limits and supply quality require
independent assessment, not inference from agreement alone.

Four independent seasonal days support the project-specific 300 s screening
candidate at 1e-2 K / 1000 W against strict 300 s integration: maximum mixed-buffer
mean difference 0.000923 K and PTES mean difference 0.0000323 K. These are local
checks, not a year-long accuracy claim. The first annual screening attempt was
stopped for calendar-event overhead;
its evidence remains historical. After C3h.3a, all three years complete and their
runtime gates pass. Screening versus strict 300 s passes the selected 2% energy,
absolute unmet and 0.5 K requirements (maximum buffer difference 0.113 K).

Strict 300 s versus 75 s passes all selected annual/monthly 1% energy and absolute
unmet criteria: useful solar differs by -0.0352%, delivered heat by -0.00539%,
and unmet heat by +0.0672 MWh. PTES layer differences stay below 0.0414 K.
The mixed buffer reaches 0.374 K difference and **fails** the predeclared 0.1 K
requirement. This criterion is retained unchanged. A four-hour window with shared
water/soil and boiler mode/start remainder reproduces 0.334 K at 300/75 s, while
75/37.5 s differs by 0.056 K. Routing hysteresis starts fresh in each local case;
this isolates step sensitivity rather than replaying full controller history.
The window has the same number of boiler starts, with running-time differences
of -225 s (300 versus 75 s) and +75 s (37.5 versus 75 s).

300 s remains the regular entry for the validated annual-energy purpose.
The historical `modular_solar_70_detailed.yaml` supplied the matched C3 75 s
reference; that redundant scenario is now retained in Git history. Current
entries are indexed in the [project README](../projects/schloss_tempelhof/README.md).
Local supply-power and switching trajectories require finer
assessment: maximum instantaneous delivered-power difference is about 101 kW
and supply-deficit difference 14.6 K, despite time-weighted differences of
31.9 W and 0.00477 K. Annual agreement is not a transient-control certificate.
Generic screening remains 900 s and all solver defaults are unchanged.


### Input-event invariance (C3h.3a)

The native indexed input schedule changes event administration only. Public
synthetic tests enforce bounded event-object counts with increasing configured
horizons, exact input epochs, correct hourly energy attribution, offsets,
irregular/coincident changes, transactional rejection and deterministic reset.
A forced localization test disables native event estimates only on test instances;
production retains anticipation and adaptive step control. The finite-list
completion callback avoids a stale native estimate after the final input change.

The independent Solar-70 first-day probes retain exact accepted-history hashes,
work counts, physical summaries and strict balance/interface gates across
1/7/30/365-day graphs and against individual schedules. These are invariance
checks, not a new tolerance study or annual accuracy acceptance. New timing
references are separate from the unchanged C3h.1 reference. Commands, measured
values and limits are in [performance](performance.md#native-input-event-scaling-c3h3a).
