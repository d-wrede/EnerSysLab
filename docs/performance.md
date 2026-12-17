# Simulation performance diagnostics

For the maintained interpretation of numerical evidence, error budgets and
application recommendations, see [numerical accuracy](numerical_accuracy.md).
[Architecture](architecture.md) indexes current contracts and historical reports.

The [2026-12-09 Solar70 investigation](performance_2026-12-09.md) compares
`21d3ca3` with the current working configuration, profiles solar-active
coupling and measures control/parameter alternatives and isolated prototypes.

Use any validated scenario through the normal YAML entry point:

```bash
uv run --locked enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml \
  --duration 30m --profile --output results/loop-profile
uv run --locked --extra tes-1d enersyslab simulate \
  tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --duration 7d --profile --output results/tempelhof-week
uv run --locked --extra tes-1d --extra profiling enersyslab simulate \
  tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --duration 7d --profile --profiler pyinstrument \
  --output results/tempelhof-week-stacks
```

`--duration` accepts positive decimal seconds or `s`, `m`, `h`, `d` suffixes
(e.g. `12h`, `7d`, `30d`). The existing `--duration-s` remains supported;
the two options are mutually exclusive. Overrides can shorten the configured
duration and change the actual integrator endpoint. They never rewrite YAML.
Use a separate output directory for each comparison. As with ordinary exports,
`--output` is the run directory itself; the CLI does not invent a run name.

The manifest saves the effective SI scenario and applied duration override,
target duration and restart reference. Profiled manifests additionally save
`performance_run`, including effective configuration/hash, profiling mode,
Python/dependency versions, platform/processor and git revision/dirty status.
The diagnostics summary repeats that metadata. Source data remain local.

No start-date option is provided. Weather uses seconds since January 1 in an
abstract 365-day year, and restart temperatures start a new calendar at zero.
An offset would also need consistent demand/radiation indices, hourly events,
solar geometry, initialization and calendar reporting. A temperature restart
is not a calendar/solver checkpoint.

## Files and interpretation

Lightweight profiling writes these files under `<output>/diagnostics/`:

- `performance_summary.json`: phases, effective configuration, reproducibility,
  measured wall times, throughput, target-runtime estimate and limitations.
- `component_timings.csv`: all operations, instance/model identifiers, counts,
  inclusive/exclusive seconds, mean/max inclusive seconds and both percentages.
- `solver_statistics.json`: actual accepted/rejected attempts, rejection ratio,
  accepted dt min/mean/max, PathSim evaluations and implicit iterations,
  rejected-attempt inclusive wall time, evaluation/lifecycle call counts and
  unsupported metrics. Lifecycle sampling includes the initial no-op sample;
  a snapshot hook count is not a count of physical state copies.

Pyinstrument additionally writes `profile.html`, `profile.json`, `profile.txt`.
The HTML allows exploring third-party frames. JSON retains sampled stacks.
Install the optional `profiling` extra only when needed. `--profiler` requires
`--profile`; a missing dependency gives an actionable error before simulation.
Statistical stack samples estimate where time is spent; they are distinct from
the instrumented wall-clock measurements and exact invocation counts.

`perf_counter_ns()` scopes aggregate online. Memory scales with distinct
operation identities and nesting depth, not step count. Existing native result
recording still grows with accepted steps, and the optional statistical
profiler retains its own session. No per-step timing samples, console output
or disk writes are added by lightweight instrumentation.

Inclusive time contains nested calls. Exclusive time subtracts measured child
scopes, including recursively nested scopes of the same identity. Sum exclusive
costs when comparing operations; summing inclusive costs double counts work.
Percentages use total measured wall time. Phase-exclusive residuals and time
outside phases are explicitly unattributed. Wrapper overhead remains in parent
exclusive time; these measurements are not overhead-corrected CPU times.
The console ranks the five most expensive instance operations by exclusive cost.

Native graph blocks carry their configured instance/model identity. Reduced
weather circuits expose unique physical/controller role calls at their shared
integration boundary. Runtime bookkeeping blocks use stable graph-order IDs
(`block:N`). Shared roles and the direct-buffer assembly are reported as shared
adapter work rather than falsely allocating costs to individual components.
The TES adapter separately exposes private model copying, external advancement,
coupling residual evaluations, state publication, buffer, commit (`sample`) and
rollback (`revert`). Core physics and controller APIs contain no timing logic.

PathSim 0.32.1 already returns run statistics and per-attempt acceptance,
evaluation and implicit-iteration counters. The diagnostics observe these exact
results. Accepted dt is the actual advance in PathSim time. All rejection types
are combined: the pinned result does not identify LTE versus event localization.
No rejected physical samples are saved. The external TES solver has no PathSim
LTE estimate. Its internal substeps and Newton iterations are not inferred from
residual-evaluation counts; those counters are explicitly unsupported.

Instrumentation patches only the selected runtime instances and centralized
integration/provider function references, restoring them on exit, including
errors. It is intended for the synchronous CLI, not simultaneous profiled runs
in multiple threads. No library source is modified. With profiling disabled,
no wrappers or timing clocks are installed and Pyinstrument is not imported.

## Runtime extrapolation

The summary reports configured target duration, actual simulated duration,
initialization, integration and export wall times, and simulated seconds per
execution wall second. The target estimate is:

```
fixed initialization/setup + execution * target / simulated + short export
```

Initialization includes loading, validation, graph construction and profiler
setup; `other_wall_s` records fixed metadata/setup costs outside those phases. The short export is a baseline, not a prediction of
annual export growth. Result generation and physical/calendar validation are
included in export; detailed diagnostics rendering and console output are
excluded from the diagnostic wall time. The benchmark below also measures full
CLI time, including those outputs. Seasons, adaptive integration, changing
states and nonlinear export costs can invalidate extrapolation. No seasonal
runs are launched automatically. A winter week is not a representative annual
solar-operation benchmark.

## Reproducing comparisons and external profilers

```bash
uv run --locked --extra tes-1d --extra profiling python \
  scripts/benchmark_simulation.py \
  tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --output /tmp/enersyslab-performance --repeats 3
```

This runs one and seven days, alternating three baseline/lightweight pairs and
one Pyinstrument run per duration. Every run uses a fresh process and output
directory. Package imports shared by all modes precede the benchmark clock;
loading, construction, execution, export and profiling/report generation are
included. `comparison.json` contains individual measurements and medians.
Every native CSV must have an identical SHA-256 across modes. There are no
machine-dependent timing assertions in correctness tests.

Additional profilers need no runtime changes:

```bash
uv run --locked --extra tes-1d python -m cProfile -o /tmp/run.pstats \
  -m enersyslab simulate SCENARIO --duration 1d --output /tmp/cprofile-run
uv run --locked python -m pstats /tmp/run.pstats
uv tool run --from scalene scalene --html --outfile /tmp/scalene.html \
  src/enersyslab/__main__.py simulate SCENARIO --duration 1d --output /tmp/scalene-run
uv tool run --from py-spy py-spy record -o /tmp/flame.svg -- \
  .venv/bin/python -m enersyslab simulate SCENARIO --duration 1d \
  --output /tmp/spy-run
```

For external tools, first sync the target environment with any model extras
(`uv sync --locked --extra tes-1d`). Scalene and py-spy are developer tools,
not application dependencies; py-spy attachment permissions depend on the host.

## Initial Tempelhof investigation — 2026-12-07

The configured `tempelhof_solar_70.yaml` and its available local prepared inputs
were run for January 1–2 and January 1–8, without changing equations, solver
settings, plant configuration or initial states. These are winter windows;
no additional seasonal runs were performed. The source worktree already had
local scenario/ground/replay changes. Base revision was
`ca32b325cd0331aaf09ac6af32fc989d6b01c0c2`, dirty, on an Intel i7-11800H,
Linux WSL2 x86_64, Python 3.13.18, PathSim 0.32.1, TES-1D 2.1.0,
NumPy 2.5.5 and Pyinstrument 5.1.4. The effective seven-day configuration hash
was `fbc97985637e576f84014d0fca1e4a076bc398de9fbe7c66ed30d06d75cce182`.
Timing-only [measurement evidence](performance_measurements.json) is included;
raw site inputs, physical traces and interactive profiles remain local under
`/tmp/enersyslab-performance`. Run manifests there retain configuration and
source hashes. These numbers characterize this working configuration and host.

Medians of three alternating plain/lightweight runs; one sampled run per window:

| Duration | Mode | Full CLI wall (s) | Execution (s) | Export (s) | Wall overhead |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 day | Plain | 1.727 | 1.266 | 0.207 | baseline |
| 1 day | Lightweight | 1.907 | 1.421 | 0.211 | +10.4% |
| 1 day | Pyinstrument + lightweight | 6.237 | 4.264 | 0.269 | +261.2% |
| 7 days | Plain | 11.395 | 9.635 | 1.519 | baseline |
| 7 days | Lightweight | 12.971 | 10.904 | 1.602 | +13.8% |
| 7 days | Pyinstrument + lightweight | 35.151 | 26.385 | 1.699 | +208.5% |

One-day plain wall range was 1.716–1.787 s versus lightweight 1.886–1.911 s;
seven-day ranges were 11.188–11.537 s versus 12.677–13.090 s. The ranges do not
overlap. Execution-only overhead was +12.3% and +13.2%. **The <5% lightweight
overhead target is not met on this scenario.** Fine-grained short Python calls,
block lifecycle wrappers and attribution cost measurable time. The implementation
retains correct aggregation and transactional behavior rather than removing
those observations. Profiling cost should be considered when interpreting
absolute times; sampled runs particularly inflate short Python operations.
Detailed HTML/JSON/text generation adds approximately 6.4 s after the seven-day
sampled session, explaining the gap between its 28.7 s session and 35.2 s CLI.
These are instrumentation measurements, not optimization speedup claims.

Across every mode and repetition, all native CSVs were byte-identical and all
energy/physical acceptance gates passed. One day accepted 1,152 steps; seven
days accepted 8,064; all dt were exactly 75 s, with zero rejections and zero
PathSim implicit iterations. Seven days used 42,504 PathSim evaluations and
8,064 external residual evaluations. There was one residual evaluation per
accepted interval in this window; this is not evidence that nonlinear coupling
is always cheap. State publication ran 42,507 times, while the adapter's `step`
hook ran 32,256 times and reused an existing candidate within an attempt.

The five significant cost areas and prioritized follow-up tasks are below.
Exclusive lightweight numbers use the final seven-day run (10.69 s integration,
1.60 s export); sampled stacks corroborate the call sites. Costs below are
separate except where explicitly described as a sampled subset.

1. **Storage output publication (3.87 s exclusive, 36% of integration).**
   `TwoCircuitStorage.update` repeatedly builds observations, computes weighted
   averages/inventories and writes every output channel. The sampled stack
   assigns 5.79 s of 26.38 s integration to `Register.__setitem__` under this
   operation, plus 1.17 s to ground observations and 0.81 s to `numpy.average`.
   First investigate caching a publication vector keyed by committed/candidate
   state identity and interval energies, and reusing invariant volume weights.
   Halving this measured operation would save at most about 18% of integration.
   Risk: stale trial/committed outputs at RK stages, event boundaries or rollback;
   require byte-equivalent traces and forced-rejection tests before adopting it.
2. **PathSim graph propagation (2.16 s exclusive in `_update`, 20%).**
   There are about 5.27 updates per accepted interval, required by the current
   stage/event lifecycle. Inspect repeated register propagation and evaluation
   of unchanged adapter outputs before proposing a reduced publication path.
   Do not skip RK stages or scheduling callbacks. A 25% reduction in this
   exclusive work would save about 5% of integration; achievable savings are
   unverified and would need pinned-PathSim lifecycle regressions.
3. **Recording/export pipeline (1.60 s export, about 13% of full CLI wall).**
   Python CSV writing accounts for 1.21 s in the sampled seven-day export.
   Full ground profiles and observations increase channel and allocation counts;
   accepted recording itself is smaller. Investigate batched column preparation
   and CSV serialization without changing native times, channels or precision.
   Halving export saves at most about 6% of this full run; annual costs may be
   larger. Risk: channel ordering, exact numeric serialization and memory spikes.
4. **External TES advancement (1.25 s exclusive, 12% of integration).**
   Sampled stacks identify external `_step_single`, loss calculation and soil
   flux/advance arrays. Investigate temporary-array reuse and invariant geometry
   calculations through the adapter or an upstream change. Halving this category
   would save at most 6% of integration. Risk: aliasing across trial states and
   changed floating-point order; retain independent conservation/refinement
   checks. No external source was modified in this task.
5. **Private trial model deep copies (1.11 s, 10% of integration).**
   Each of 8,064 residual evaluations conservatively deep-copies model internals.
   Investigate an explicit copy/checkpoint contract separating immutable design
   arrays from mutable caches and loss state. Halving copying would save at most
   5% of integration. Risk is high: accidental shared mutable caches can silently
   break rollback. Keep the current copying until rejection fingerprints and
   replay prove a replacement safe.

Lower priorities: weather and demand files are each parsed twice (validation and
construction); demand preparation consumed 0.14 s and weather 0.14 s combined in
the last week run. A validated immutable prepared-input bundle could remove
repeated parsing without weakening validation, mainly benefiting short studies.
Circuit boundary calculations cost 0.33 s exclusive; per-stage repeated searches,
parameter conversion and allocations warrant inspection after larger costs.
There is no measured rejected-step overhead to optimize in these windows.
No solver tolerance, integration semantic or model optimization was changed.

Correctness coverage includes deterministic nested/recursive clocks, exception
unwinding, duration validation, effective metadata, optional dependency handling,
serialization, native/mixed-weather/routed numerical equivalence, real adaptive
rejections, accepted dt and external rollback fingerprints. Timing thresholds
are deliberately absent from tests. Peak memory is not reported: the subsystem
makes no portable process-wide peak-memory claim.

A [follow-up optimization analysis](performance_optimization.md) measures isolated
bulk-publication and multi-channel connection prototypes. Together they reduced
unprofiled execution by approximately 39–43% in the measured one-/seven-day
medians, with identical native CSVs. The original report describes the prototype; the production implementation
and its acceptance evidence are documented below.

## Production recording transfers

The weather builders now transfer all storage recorder channels through one
ordered multi-channel PathSim connection. Single-store pump telemetry keeps
its three existing connections. `TwoCircuitStorage` publishes the base output
prefix with `Register.update_from_array`; `RoutedStorage` publishes the energy
and observation suffixes with two public slice assignments, in their original
order. In PathSim 0.32.1 both APIs retain capacity and untouched values; slicing
calls `resize`, which allocates only when growing. No private register access,
caching, physical calculation, integration stage or sampling change is involved.
The constant-input runtime is unchanged.

### Production comparison — 2026-12-07

[Timing and provenance evidence](performance_transfer_production_measurements.json)
contains three interleaved scalar-baseline/production pairs for each of two
configurations and each duration. Production runs use the implemented runtime
directly. The baseline restores the old scalar publication loops and individual
recorder connections on fresh instances; guarded source replacements retain
all physical calculations and state selection verbatim. It does not reapply
an optimization to production. Construction, reference setup, execution/reset
and export have separate clocks. Construction timings refer to the shared
production builder; baseline graph reconstruction is reported separately as
`reference_setup_s`, not charged to execution or presented as original scalar
construction performance. Correctness comparisons and hashing are untimed.
No test suite or other benchmark from this task ran during these measurements.

| Configuration | Days | Baseline execution, median [range] s | Production execution, median [range] s | Reduction |
| --- | ---: | ---: | ---: | ---: |
| Single-store reference | 1 | 0.972 [0.965–0.973] | 0.621 [0.614–0.643] | 36.1% |
| Single-store reference | 7 | 6.911 [6.773–7.027] | 4.440 [4.360–4.543] | 35.8% |
| Current buffer/PTES with common collector and pipes | 1 | 1.133 [1.133–1.154] | 0.695 [0.681–0.703] | 38.7% |
| Current buffer/PTES with common collector and pipes | 7 | 7.941 [7.846–8.246] | 4.811 [4.782–4.844] | 39.4% |

| Configuration | Days | Construction median, baseline/production s | Export median, baseline/production s |
| --- | ---: | ---: | ---: |
| Single-store | 1 | 0.086 / 0.088 | 0.181 / 0.183 |
| Single-store | 7 | 0.105 / 0.115 | 1.310 / 1.309 |
| Buffer/PTES | 1 | 0.089 / 0.088 | 0.187 / 0.187 |
| Buffer/PTES | 7 | 0.088 / 0.089 | 1.287 / 1.285 |

The single-store gain is substantial but below the earlier experimental
39–43%; that percentage is not reproduced in this session. Absolute host times
also differ from the earlier session. The execution ranges do not overlap;
construction and export have no demonstrated benefit. These are winter windows,
with 1,152/8,064 accepted 75-second intervals and no rejected attempts or admitted
solar heat. They do not predict annual/solar-active speedups. Every native time,
dt, state/channel array, observation and exported CSV was exactly identical
within each configuration and duration; all energy/physical export gates passed.
Single-store recording has 150 scope channels (148 storage plus telemetry)
and 151 → 4 connections. The routed assembly has 184 channels and 184 → 1
connections, including its buffer, routing and pipe outputs.

The frozen source snapshot was based on `b3a61a5`, dirty, and includes the
concurrently developed common collector/pipe configuration. Source, lockfile,
configuration and forcing hashes, initial-state reference and channel names
are retained in local effective configurations/manifests and the timing report.
The single-store snapshot retains the earlier ten-water-layer/ten-soil-cell
reference; the routed snapshot uses the current `tempelhof_solar_70` assembly,
with its separate buffer and common collector loop. Inputs and initial states
were held fixed within each comparison. Hardware/software: Intel i7-11800H,
Linux WSL2 x86_64, Python 3.13.18, PathSim 0.32.1, TES-1D 2.1.0 and NumPy 2.5.5.
Only timings, hashes and channel metadata are committed; local site inputs,
effective physical configurations, native traces and profiles stay under
`/tmp/enersyslab-transfer-production`. The measured script snapshot also stays
there; subsequent script additions only enrich provenance metadata.

To repeat with available local inputs (each output directory must be new):

```bash
uv run --locked --extra tes-1d python scripts/benchmark_transfers.py \
  /tmp/enersyslab-transfer-production/single/scenario.yaml \
  --output /tmp/transfer-single-repeat --repeats 3
uv run --locked --extra tes-1d python scripts/benchmark_transfers.py \
  /tmp/enersyslab-transfer-production/routed/scenario.yaml \
  --output /tmp/transfer-routed-repeat --repeats 3
```

The script also accepts a profiled run directory to recover its effective
configuration, or any weather scenario YAML, including the current operational
routed YAML. It fails if sources/inputs change during measurement or any trace,
CSV or balance check fails. For portable reproduction retain the effective
YAML snapshots and their forcing files together; local absolute paths require
relocation. The operational YAML may continue changing independently.

### Equivalence and remaining costs

`tests/test_recording_transfers.py` compares explicit legacy and production
transfers for mixed storage, stratified storage, transient soil, two-field
routing and the common collector with pipes. Synthetic solar-active forcing
exercises actual charging, pump switches and hourly boundaries. Tests compare
native arrays, dt, observations, every solver attempt/result, register values,
external evaluation counters, committed model/state fingerprints and buffer
energies exactly. Real event/adaptive rejection leaves committed state intact
and records no rejected physical row. Both implementations repeat identically
after reset, with complete initial/terminal samples and byte-identical CSVs.
A separate sentinel test checks that base publication preserves the routed
suffix and capacity, and that reset republishes the initial buffer state.
No timing assertion or numerical tolerance was introduced or relaxed.

After the unprofiled comparisons, separate seven-day lightweight profiles
through both frozen YAML entry points also produced byte-identical CSVs.
Exclusive storage publication remains the largest measured runtime operation:
1.700 s single-store and 1.948 s routed, followed by external advancement
(0.830 / 0.843 s) and private trial copying (0.805 / 0.811 s).
Exclusive graph `_update` overhead is 0.308 / 0.213 s; routed boundary work
costs 0.555 s. Single-store export is 1.258 s inclusive; routed CSV serialization
alone is 1.288 s. Profiling perturbs timings, so these locate remaining costs
and are not the speedup measurements. Invocation counts remain 8,064 trial
advances/copies and 42,507 / 40,490 publications for the week. No further
publication caching or model-copy optimization is included.

Validation completed with `uv run --locked ruff check .`,
`uv run --locked ruff format --check .`, and `uv run --locked pytest`
(645 passed). Explicit `--extra tes-1d` execution of the transfer, transactional,
coupled, ground, routing and pipe regressions passed all 88 tests. A separate
isolated snapshot with the original scalar publication bodies and connection
loops restored passed all 639 preexisting tests; the restored publication
bodies also match the captured pre-change source ASTs. This baseline includes
the separately maintained pipe/common-field fixture and configuration fixes,
not model changes introduced by the transfer optimization.

The synthetic thermal-loop YAML validation passed. YAML CLI execution also
passed for three-hour synthetic mixed and soil-coupled weather fixtures,
both frozen seven-day configurations with `--profile`, and
`tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml --duration 1d`
with `--extra tes-1d`. Every run passed its physical/energy gates. The synthetic
fixture YAMLs and CLI outputs are local under
`/tmp/enersyslab-transfer-production/cli-synthetic`, `mixed-cli` and `ground-cli`;
other CLI/profile folders share that parent. Existing plotting-budget warnings
are unrelated to these transfers.


The follow-up [quick-win and solver-tolerance study](performance_quickwins.md)
compares the unchanged routing-cost baseline with production optimizations,
independently tests coupling tolerances and retains all conservation gates.


## Modular runtime

The same `simulate --profile` and optional `--profiler pyinstrument` options work
with modular YAML, including the `simulate-modular` compatibility entry point.
See the [Solar-70 command sequence](../projects/schloss_tempelhof/README.md#modular-solar-70-entry-points).
Files and nesting semantics remain those documented above. `group.step`,
`group.routing`, `group.prepare_sample` and `group.install_sample` measure bounded
execution-group work; shared physical/controller work is not arbitrarily split
among component IDs. `tes.trial`, `tes.copy_trial_model`,
`tes.advance_trial_model` and `tes.prepare_commit` identify each storage owner.
`recording.storage` measures profile observation, and `export.*` measures common
trace/JSON/manifest writes. Saved solver traces additionally expose cumulative
outer coupling evaluations/iterations, copy/advance counts and signed/absolute
interface errors. Native accepted/rejected attempt counts come from PathSim.

Modular total wall time covers construction, simulation and export, excluding
configuration loading and diagnostics generation. Export phase time subtracts
the nested simulation once; its child writer scopes remain included. Effective
configuration, source hashes, dependency versions and Git metadata use the same
reproducibility helper as production profiling. Ordinary CLI runs disable full
per-attempt audit fingerprints with or without profiling; direct library builds
retain them for targeted rejection tests. Fingerprints contain current state and
at most the last accepted row, so growing history is never recopied per attempt.
Accepted result recording and compact attempt decisions grow linearly. Disabled
profiling installs no timers or wrappers and imports no optional profiler.


## Independent seasonal full-plant regression windows

`scripts/benchmark_modular_seasons.py` reuses an existing legacy accepted-step
archive, never executing a year. `prepare` streams water, all soil cells, boiler
modes and remaining startup times at January 1, April 10, July 1 and October 1.
These dates use the existing C3d monthly operation and inventory comparison.
The generated private `windows.json` records source hashes and initialization.
Each run resets unavailable routing hysteresis identically and zeros energy
books; it is an independent window, not a continuous stitched physical series.
The old runtime's benchmark adapter restores boiler states after native reset
and queries full original providers with the saved source offset. This also
preserves temperature interpolation across the preceding hour. Prepared solar
values and their original calendar geometry are never recalculated.

```bash
uv sync --locked --extra tes-1d --extra profiling
uv run --locked python scripts/benchmark_modular_seasons.py prepare \
  --archive /tmp/c3d/legacy-annual --output /tmp/solar70-seasons
uv run --locked python scripts/benchmark_modular_seasons.py run \
  --output /tmp/solar70-seasons --season summer --variant E --days 1
```

A/B select legacy/modular stratified iterative storage; C/D select legacy/modular
mixed-buffer iterative storage; E selects modular mixed-buffer explicit PTES.
All use unchanged physical/control parameters and maximum communication step
75 s. A mixed buffer starts with the same volume-weighted inventory, rather than
an arbitrary uniform temperature. Use `--days 7` for each of the four independent
weeks, after a one-day winter/summer matrix. No energies are annualized. After the runs, use `summarize --output
/tmp/solar70-seasons` with the same script to aggregate actual window totals and
compare energy, boiler starts and temperature trajectories; comparisons flag
whether physical models are equal.
`--temperature-tolerance-k` probes a modular acceptance tolerance without relaxing
physical energy gates. There is deliberately no full-year duration option.

Run variants serially in fresh processes on an otherwise idle machine. Repeat
plain runs separately from `--profile`: the latter uses existing nested exclusive
wall-clock scopes for PathSim, TES copies/advances/preparation, routing, solar
operating points, network return closure, cascade, recording and export. Parent
exclusive scopes retain outer-solver/validation overhead and Python dispatch;
they are not fabricated pure component costs. No timing threshold belongs in
pytest. Measurements, common native CSV exports and modular YAML entry points
are written below `--output`; private inputs and benchmark results are not
committed. Accepted intervals, residual work, TES versus analytic advances,
substeps, active-set recoveries, energy totals, boiler counters, layer endpoints
and all existing physical balance gates accompany timings. The modular generated
`scenario.yaml` can also be executed with `enersyslab simulate`.

For a before/after comparison, retain a source snapshot and invoke the same
script with `PYTHONPATH=/path/to/baseline/src` and `--modular-scenario` pointing to
that baseline's unchanged YAML. Keep the same `windows.json` and dependency lock.
Compare equal physics (A/B, C/D, D/E) separately from the mixed-versus-stratified
modeling choice. Portable CSVs preserve native interval means and actual times;
compare temperature trajectories on a common time grid if PathSim rejects trials.

## Numerical profiles and short accuracy comparisons

Modular `plant-1` YAML supports a scenario-level numerical profile:

```yaml
scenario:
  numerical_profile: engineering
  # Other scenario fields, states and sources remain as configured.
```

Remove an existing `max_dt_s` to use the profile's default. Individual overrides
remain explicit, for example `numerical_profile: screening` with `max_dt_s: 600`.
The other supported selections are `numerical_profile: detailed` and
`numerical_profile: screening`. Names are lowercase and unknown names are errors.
The manifest and modular result save effective settings, including overrides.
Profiles change no physical model, plant parameter, controller, coupling strategy
or input data. They currently differ only in maximum communication step; all
strict energy, mass, state and fuel gates remain enabled. Existing execution-group
solver/tolerance settings remain independent explicit overrides. Profiles do not
implicitly replace a stratified buffer with a mixed one.

| Profile | Maximum step | Intended use | Resolution limits |
| --- | ---: | --- | --- |
| detailed | 75 s | Temperature/control details and comparison reference | Still held controls and inputs; no external LTE estimate |
| engineering | 300 s | Routine long-term energy analysis | Delays control responses by up to one communication interval |
| screening | 900 s | Variant/dimensioning screening; energy analysis after comparison | Startup intervals and short switching/temperature excursions are poorly resolved |

These steps were checked on the existing four independent Solar-70 seasonal
weeks with the C3f mixed analytic buffer, explicit PTES, production Newton solver,
transient ground and unchanged controls/physics. At 900 s, positive seasonal
storage charge/discharge totals differed by at most 0.60%, usable solar heat by
at most 0.30%, and pellet/fuel totals by less than 0.03% from the 75 s reference.
PTES/buffer trajectory differences reached 0.051/0.470 K; starts were unchanged.
At 300 s the corresponding temperature differences were 0.042/0.122 K and
storage-flow differences stayed below 0.16%. These are short reference-case
observations, not general model-accuracy guarantees. Changed designs, layer
counts, controller thresholds or initial states need a new comparison.

The winter day illustrates why absolute errors matter: at 900 s unmet heat
changed by about -1.42 kWh, or -6.73% of the small reference shortage, while
requested heat was unchanged. Do not apply a blanket relative-percent gate to
near-zero flows. The configured 600 s boiler startup is integrated exactly
inside a held 900 s interval, but the reported interval-mean supply deficit
lasts for that entire interval. This limits interpretation of time-below-setpoint
and instantaneous startup temperatures. Use engineering or detailed when those
quantities, brief excursions or precise intervention times determine a decision.
No accepted storage temperature exceeded the 90 °C routing cap in these cases;
this is distinct from a desired supply-temperature deficit.

In the measured routed cases the accepted steps equalled the configured maximum,
with one internal PTES step per interval. Thus cost fell approximately with
interval count (about 4x at 300 s and 11x at 900 s). The 1e-10 K outer residual
and strict interface gates did not prevent that saving. PathSim's fixed 1e-8 LTE
tolerances do not control external TES integration or held-control temporal
error. Relaxing them does not make these intervals longer. The existing inner network
return solve retains its 1e-6 W balance criterion; the production outer solver
retains 40 convergence checks, 1e-4 K differences and bounded damping. C3f
temperature probes at 0.001/0.01 K failed independent member energy gates, so
these profiles do not adopt them. Internal water CFL
substeps, ground positivity, event boundaries and separately sampled controllers
in other layouts can limit a requested maximum. Configuration rejects an unsafe
ground interval; it does not silently clip it.

The interface gate uses net member heat or each circuit's useful transported
heat, not large absolute enthalpy or inventory. For net heat corresponding to a
20 K lift, its relative term permits roughly 2e-7 K of withdrawal mismatch,
plus `1e-3 / (mass_flow * cp * dt)` K. Port cp*T checks independently validate
reported enthalpy against actual means. Constructive conservation usually makes
these residuals roundoff-sized. The explicit strategy still rejects inconsistent
withdrawal means; use `strategy: iterative` for such a configuration. No
approximation budgets or global tolerance relaxation were needed or added by
the C3g step study; the subsequent C3g.1 opt-in contract is described below.

For a new routed installation, compare two profiles on its own YAML and initial
state, with no legacy archive or physical-model conversion:

```bash
uv run --locked --extra tes-1d python scripts/benchmark_modular_seasons.py \
  compare-profiles --modular-scenario YOUR_SCENARIO.yaml --duration-s 86400 \
  --reference-profile engineering --candidate-profile screening \
  --output /tmp/profile-comparison
```

Choose a short representative source window and suitable water/soil initial
state in YAML. This runs exactly two profiles, serially in one process, with
unchanged physics and strategy. The selected profiles replace the YAML maximum
for this pair; other explicit solver/group overrides remain in force. It writes
existing trace/manifest/balance exports,
normalized configurations and `profile_comparison.json`: absolute/relative energy
differences, starts, accepted dt/control intervals, internal substeps, withdrawal
mismatches and signed/absolute interface errors. Timings exclude imports and
export; in-process cache warm-up can affect a short pair. Inspect absolute heat
errors and temperatures in the saved traces alongside relative KPI differences.
Compare the next finer profile when close to operating thresholds, when small
unmet heat matters, or when storage substeps/solver branch retries increase.
The tool reports evidence; it does not select or certify a profile.

The existing seasonal workflow remains available with its matched legacy/modular
physics and hashed forcing. `run --variant E --max-dt-s 300` or `900` changes only
the communication maximum; `--numerical-profile engineering` or `screening` also
exercises YAML profile resolution. Use separate output folders for different
physical parameterizations. `summarize` compares each step with the same variant's
75 s run and aggregates four independent weeks per step. Profiled and tolerance
probe runs are excluded. There is no annual run or automatic sensitivity matrix.

### Tolerance sensitivity and reusable comparisons (C3g.1)

The compact [tolerance measurements](numerical_tolerance_measurements.json)
retain the reference commit, numerical source hashes, dependency versions and
lock hash, normalized configuration and prepared-input identities, initialization,
effective settings, three unprofiled timings per successful case, work, checks and
accuracy differences. They compare independent winter and summer days for D
(analytical mixed buffer, iterative PTES) and E (same physics, explicit PTES),
always at 75 s. Raw trajectories and generated YAML remain outside the repository.
The strict numerical reference is a comparator, not physical truth. No profile
default changes follow from this study.

The effective criteria have different meanings:

| Criterion | Work controlled | Independent constraint / interpretation |
| --- | --- | --- |
| Outer 1e-10 K | Production reduced Newton convergence; direct initialization/substitution can already satisfy it | Member and individual circuit exchanges must also pass; temperature convergence alone does not bound transported energy |
| Network 1e-6 W | Return-temperature bisection, including the minimum-lift valve branch | Approximate station constitutive law needs matching numerical acceptance; actual primary enthalpy, source/demand split and water/fuel conservation remain strict |
| Solar Brent 1e-13 kg/s | Flow root evaluations only when maximum flow fails delivery temperature and minimum flow is feasible | Physical temperature admission remains strict; a rounded infeasible root triggers the original bounded feasibility search |
| External interface 1e-3 J + 1e-8 times useful exchange scale | Acceptance, not Newton iterations | Optional explicit power budget applies only to approximated external exchanges and their accumulated system discrepancy |
| PathSim LTE 1e-8 / 1e-8 | Native adaptive states and rejection, where present | D/E external intervals provide no LTE estimate; these windows have no rejected intervals and zero native algebraic-loop iterations |
| Native algebraic loops 1e-10 | PathSim fixed-point convergence | No such loop is active in these D/E graphs; the outer Newton counts are separate |

In winter the strict outer solve needs no Newton correction. Relaxing its
criterion therefore saves no work. The network bisection count falls from 218
to 84 at 0.1 W and to 36 at 10 W, while calls remain 2284 and residual evaluations
fall from 2510 to 2376 and 2328. This deterministic reduction does not establish a
useful whole-run speedup: timings overlap repetition noise. In summer the network
closes at its first evaluation, so changing that tolerance saves nothing.
Keeping 1e-6 W is reasonable; 0.1 W is a valid optional requirement for a new
measured case where bisection actually dominates. There is no general reason
to adopt 10 W.

Both summer strategies reject 1e-4/1e-2 K without an interface budget. These are
acceptance failures after numerical convergence, not Newton convergence failures.
With explicitly selected budgets of 10/1000 W per circuit and member, both levels
complete. For D the strict/moderate/coarse Newton-update counts are 527/144/0,
and residual evaluations are 3213/2063/1485; all have 1152 solver calls. E still
solves stationary headers but advances external models once per interval, so its
TES saving is smaller. Measured summer medians (three repetitions) are:

| Strategy | Strict | 1e-4 K + 10 W budget | 1e-2 K + 1000 W budget |
| --- | ---: | ---: | ---: |
| D | 2.920 s | 2.172 s | 1.738 s |
| E | 2.385 s | 1.986 s | 1.798 s |

For moderate/coarse settings, the largest component heat-energy deviations are
0.000991/0.076530 kWh, and maximum storage-layer differences are
5.74e-6/9.67e-4 K. PTES final inventory changes by -0.003465/+0.418903 kWh.
The cumulative absolute interface errors are 0.004387/0.861092 kWh, or
0.00005219%/0.010245% of gross useful storage throughput; corresponding signed
fractions are -0.00005214%/+0.005798%. These stay below the P1 orientation
of 0.5%; the storage temperatures stay well below its 0.1 K lower target bound.
The largest difference across all temperature channels, including headers, is
9.70e-5/9.96e-3 K. See the JSON for inventory changes, achieved residuals,
supply deficits and routing-cap exceedance separately.
No observed switching-frequency difference or routing-cap violation justifies
loosening a physical operating limit.

An optional 1e-4 K criterion with an explicitly assessed power budget is the
conservative performance candidate for these summer configurations. The tested
1e-2 K level can be considered for screening only after a fresh application
comparison. Neither 10 nor 1000 W is a universal interface allowance: transported
error depends on flow, cp, simultaneous charge/discharge and the actual residual.
The chosen allowance must independently pass at each member and circuit; a
signed total cannot hide cancellation. The sole combined candidate adds the
0.1 W network requirement to the moderate temperature/budget pair; it supplies
no additional summer work saving.

Relaxing solar Brent to 1e-5 or 1e-3 kg/s reduces root iterations but increases
feasibility fallbacks and total operating-point evaluations. For example D's
summer 90244 evaluations become 224661/183847, with 3551/2733 fallback searches;
Newton work also increases. Thus retain 1e-13 kg/s for this algorithm. Relaxing
admission temperatures or physical collector/storage bounds to avoid these
fallbacks would change the physical/control requirement and is not a numerical
optimization. LTE and native-loop tolerances were not varied because neither
controls the measured D/E work.

`enersyslab.numerical_comparison` provides `override_settings`, `run_comparison`,
`configuration_identity`, `work_counters`, `compare_channels` and
`compare_histories`. The existing `compare-profiles` helper now uses this runner
and retains its established energy-difference view. The runner accepts a validated
`plant-1` configuration, arbitrary named candidate overrides and a repeat count;
there are no installation identities, dates or default seasonal windows in it.
It also handles heterogeneous solar/storage/heat-supply plants. Missing work or
observations are explicit null/unavailable values. Available timestamped solar
channels and routed/supply interval rows are compared using their actual times.

```python
from pathlib import Path
from enersyslab.modular_config import load_modular
from enersyslab.numerical_comparison import run_comparison

config = load_modular(Path("YOUR_SCENARIO.yaml"), duration_s=86400)
report = run_comparison(
    config,
    {
        "network_candidate": {
            ("scenario", "routed_numerics", "network_power_tolerance_w"): 0.1,
        }
    },
    repetitions=3,
    output=Path("/tmp/tolerance_comparison.json"),
)
```

Overrides address existing dictionary keys/list indices, apply to a new snapshot
and undergo full validation. The caller supplies source offsets and initial
states in YAML and chooses the numerical study scope. The first unmeasured
reference warms immutable caches; each timed repetition constructs a fresh runtime.
Transactional audit snapshots are disabled (`capture_audits=False`); production
work counters remain enabled. Timing includes simulation and result checks, excluding construction, source
loading, hashing, exports and channel comparison. Solver work includes discarded
trials and recovered failures; accepted energy books do not. Counters distinguish
solver calls, convergence checks, actual Newton updates, Jacobians, residuals,
model copies/advances, inner bisections, Brent iterations, root-function evaluations
and all solar operating-point evaluations. Inner counter entries absent from the
sparse diagnostic dictionary mean that operation did not execute; unavailable
solver families are null. A failed reference/candidate retains its error and
partial work without fabricating endpoint quantities.

Channel comparison returns signed, absolute and relative differences, using null
relative error at reference magnitudes <=1e-9 SI by default (configurable in
`compare_channels`). Prefer absolute errors for small energy channels regardless
of that floor. History comparison uses exact common endpoints **and equal dt**;
it never interpolates interval means or discrete modes. A different accepted grid
is explicitly incomplete, while common final energy channels remain comparable.
This is the original C3g.1 exact-grid policy for existing Python callers.
The C3g.2 YAML entry point below adds channel-specific different-grid comparison,
application criteria and combined step/tolerance studies. Neither path adds
automatic tuning or a new solver architecture.

### General numerical benchmark YAML (C3g.2)

`enersyslab compare-numerics BENCHMARK.yaml --output comparison.json` runs a
bounded list of explicit numerical candidates against one reference per window.
Existing Python `run_comparison` and seasonal script commands remain available.
The benchmark document is separate from the plant and scenario. For a small,
public, executable example with different component identities, run:

```sh
uv run --locked --extra tes-1d enersyslab compare-numerics \
  examples/modular_plant/benchmark.yaml --output /tmp/comparison.json
```

A complete minimal benchmark is:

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

The YAML entry point supports `plant-1` scenarios, including heterogeneous
solar, supply and routed assemblies. Paths resolve relative to the benchmark. `start_s` shifts each prepared source's
existing calendar offset, including solar geometry already prepared offline;
synthetic schedules are cropped and shifted from that same scenario time.
Each window starts a fresh runtime. Windows may supply `initial_state` (complete
SI payload per overridden owner) or `initial_state_from` (existing temperature
restart format). Omitted owners retain the scenario state. Restart temperatures
do not restore controllers, boiler history or every dynamic state. The persisted
resolved initial states, initialization note and limitations disclose this
simplification; do not describe these windows as a continuous trajectory.

`reference` and each named candidate accept `profile`, `max_dt_s` and explicit
`overrides: [{path: [...], value: ...}]`. Profile changes resolve their maximum
before an explicit maximum wins. Candidates inherit reference settings before
their overrides. Allowed override paths are `scenario.routed_numerics.<field>`
and `plant.execution_groups.<index>.temperature_tolerance_k` or
`.nonlinear_solver`. These paths use canonical SI after scenario validation,
regardless of the source scenario's unit schema. For example:

```yaml
profile: engineering
overrides:
- path: [plant, execution_groups, -1, temperature_tolerance_k]
  value: 1.0e-4
- path: [scenario, routed_numerics, interface_power_budget_w]
  value: 10
```

Physical parameters, controls, solver strategy, source data and duration cannot
be changed by a candidate. There is no Cartesian product or automatic ranking.
`repetitions` defaults to one. Each reference runs exactly once per repetition;
there is no additional warmup in the YAML runner. Simulation timing excludes
construction, input loading, comparison and persistence. Runs are serial with
process caches retained, so small timing differences require repeat measurements.
Failures retain messages and available work; later cases continue. The CLI exits
nonzero for runtime failures. Application rejection is a separate reported status.

Continuous published endpoint temperatures are linearly interpolated on the
union of native times within their common range, without extrapolation. This
cannot detect extrema or event timing hidden inside a communication interval;
native routed initial states are included, and other channels report their
actual compared range. Interval means use their
actual `(time-dt, time]` validity and exact overlap durations. Routing flags are
held on their accepted interval, boiler endpoint modes forwards. Neither is
linearly interpolated. State transition counts come from native observations.
Unknown channels and cumulative channels lacking native initial values are
explicitly unavailable in histories. Energy comparisons always use native run
summaries, storage inventories and boiler books; plot curves are never integrated.
The Python `compare_time_grids` API also accepts explicit channel semantics.
The older exact-interval history policy remains the default for existing callers.

Criteria select a flattened `channel` and a `section`: `summary`, `observations`
or `history:<assembly-id>`. Available summary/observation channels are printed in
the JSON differences; history criteria use the maximum absolute difference.
All configured absolute and relative bounds must pass. Relative values are null
when the reference magnitude is at most 1e-9 in the channel's SI unit; use an
absolute criterion near zero. Missing channels cannot pass. Without criteria a
candidate is `not_assessed`. A reference is a numerical comparator, never physical
truth; runtime invariants and mandatory gates still apply independently.
P1's engineering accuracy goals are orientation for selecting application
criteria, not universal acceptance limits.

Choose operating windows spanning charging, depletion, control thresholds,
startup, high demand and standstill as relevant to the installation. Include
representative initial inventories and soil conditions. Transfer conclusions only
to the tested physics, controls, data, initialization and numerical settings.
The compact JSON persists the benchmark, effective settings, hashes of prepared
inputs/configuration/implementation, code commit, native metrics and per-window
status. Only extensive energy totals and measured durations are summed; inspect
individual windows before using those sums. They are no annual yield forecast.
Do not commit raw traces or generated simulation directories.

The Solar-70 example is
`projects/schloss_tempelhof/benchmarks/solar70.yaml`. It uses the four existing
C3f/C3g independent weeks, with inventory-equivalent analytical mixed buffer and
explicit PTES coupling (variant E), and requires the locally prepared project
inputs. It keeps network and solar Brent tolerances unchanged. Generic profile
defaults remain strict. Compact combined evidence is stored beside the existing
numerical measurements in `docs/numerical_comparison_measurements.json`.

A possible future extension is a physical or grey-box predictor for iterative
TES coupling. It could provide initial guesses while the original model retains
physical candidate checks and all conservation gates. No predictor, learned model
or new solver is implemented here.

The committed combined measurement ran serially on implementation commit
`f7844b6`, one unprofiled repetition per case, with identical initial inventories
and unchanged 1e-6 W network / 1e-13 kg/s solar tolerances. The four independent
weeks produced the following totals (not a seasonal trajectory):

| Case: maximum / temperature criterion / interface budget | Simulation s | Speedup | Accepted intervals = solver calls | Residual evaluations | Newton updates | TES advances / substeps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reference: 75 s / 1e-10 K / 0 W | 53.750 | 1.00 | 32256 | 76017 | 2988 | 32256 |
| Engineering strict: 300 s / 1e-10 K / 0 W | 13.507 | 3.98 | 8064 | 19005 | 748 | 8064 |
| Engineering moderate: 300 s / 1e-4 K / 10 W | 12.856 | 4.18 | 8064 | 17499 | 246 | 8064 |
| Screening strict: 900 s / 1e-10 K / 0 W | 4.424 | 12.15 | 2688 | 6331 | 249 | 2688 |
| Screening coarse: 900 s / 1e-2 K / 1000 W | 4.172 | 12.88 | 2688 | 5529 | 0 | 2688 |

Every TES advance used one native internal substep; the analytical buffer had one
advance per interval and no internal substeps. Newton Jacobian evaluations equal
the listed updates. All cases had zero rejected intervals, active-set retries
and convergence failures. Actual steps were the listed maxima throughout these
hour-aligned windows. Unavailable algorithms remain null in the full result.
Maximum reached temperature residuals were 9.96e-11 K for the reference,
9.89e-11 / 9.84e-5 K for engineering strict/moderate and
9.23e-11 / 9.70e-3 K for screening strict/coarse.

The largest interpolated water-temperature differences (PTES / buffer) were
0.0413 / 0.1218 K for both engineering cases and 0.0505 / 0.4698 K for both
screening cases. Native routed initial observations are included; this catches
early transients omitted by comparison starting at the first accepted endpoint.
All initial inventories were identical. Maximum absolute final PTES inventory
changes against the reference were 12.53 / 12.54 kWh for engineering and
45.76 / 44.67 kWh for screening. The corresponding buffer maxima were
0.216 and 0.746 kWh.

Measured cumulative absolute circuit interface errors summed to 0.0250 J in the
reference, 0.0239 J / 80.149 kJ in engineering and 0.0244 J / 11.0596 MJ in
screening. Signed sums were -80.149 kJ for engineering moderate and +1.7602 MJ
for screening coarse: cancellation must not substitute for the absolute measure.
The approximate errors were measured at the larger intervals, not extrapolated.
Internal storage/ground/boiler invariants and all mandatory runtime gates passed.

Useful-energy deviations are dominated by communication resolution. In the
spring window buffer discharge differed by +0.1566% at 300 s and +0.5984% at
900 s; PTES charge differed by -0.1220% and -0.4480%. These individual results
must not be hidden behind the four-week energy sums. Aggregated fuel differed
by -0.00548% / -0.01817% at 300 / 900 s. Unmet heat was 4517.381 kWh in the
reference, 4516.768 kWh at 300 s and 4515.866 kWh at 900 s; these signed changes
are numerical deviations, not demonstrated physical improvements. All cases had
six boiler starts, while endpoint mode transition counts were lower at 900 s
because intermediate starting modes can be missed. Recorded time below setpoint
was 69.0 h for reference/engineering and 69.5 h for screening.

For Solar-70 variant E, prefer the existing **engineering profile with strict
criteria** for routine energy studies. The project-specific 1e-4 K / 10 W pair
is a defensible opt-in: it reduces residual evaluations another 7.9% and Newton
updates 67.1%, with about 4.8% additional measured runtime reduction over engineering
strict and negligible added trajectory deviation in these windows. With one
repetition per case, small timing gains are indicative. Keep the network and
solar criteria unchanged. Use detailed and further refinement for tighter
buffer-temperature or control-event studies. Screening is suitable for coarse
screening only: the spring buffer-energy difference exceeds the 0.5% P1
orientation and recorded event resolution deteriorates. The coarse 1e-2 K /
1000 W pair removes Newton updates but adds 11 MJ of artificial interface error
for only about 5.7% further measured runtime reduction; it is not the routine
recommendation. Generic profile defaults remain unchanged.

No application criteria were imposed on this matrix, so its candidate assessment
status is `not_assessed` despite passed mandatory gates. The synthetic example
with `tes`, `lead` and `follower` identities demonstrates configured assessment
and passed its selected 0.1 K criterion. The permanent JSON keeps full native
run summaries, per-window energy/inventory deviations, settings, work and
provenance. For compactness it groups water-temperature maxima by storage owner,
deduplicates unavailable-channel schemas/settings, and reduces final soil-cell
comparisons to ranges and maximum deviation. The CLI output JSON retains every
comparison channel. Neither output contains raw accepted-step traces. Routed
mass-residual maxima and exact subinterval event timestamps are unavailable;
native per-trial mass and invariant checks remain mandatory.

These examples require the optional TES-1D dependency. From a fresh environment:

```sh
uv run --locked --extra tes-1d enersyslab compare-numerics \
  projects/schloss_tempelhof/benchmarks/solar70.yaml \
  --output /tmp/solar70-comparison.json
```

### Stored performance regressions (C3h.1)

The ordinary suite already covers explicit once-per-interval TES advancement,
independent conservation gates, reset, rollback and atomic acceptance. The short
synthetic cases in `tests/test_modular_performance.py` now exercise winter-like
and solar-active conditions with both explicit and iterative production coupling.
For N accepted intervals they require N solver calls, N PTES advances/copies/native
substeps, 2N combined store advances, at most 3N residuals, 2N convergence checks,
3N routing evaluations, 4N network evaluations and 100N solar calls/evaluations.
These already-converged fixtures require zero Newton updates/Jacobians, failures
and active-set retries. A retained-candidate test forbids another external trial
through repeated `step` and acceptance. Existing native rejection tests still
check unchanged complete physical fingerprints. No unit test imposes a wall-time
limit. Assessment tests additionally exercise thresholds, environment mismatch,
missing inputs/work, failed balances, changed results and reference protection.

Run the separate three-case performance check from the repository root:

```sh
uv run --locked --extra tes-1d enersyslab compare-numerics \
  projects/schloss_tempelhof/benchmarks/performance.yaml \
  --performance-reference docs/performance_reference.json \
  --output /tmp/performance-check.json
```

This selects one day from each existing winter/summer Solar-70 window at detailed
75 s and one day from summer at engineering 300 s, all strict. It uses variant E's
analytical mixed buffer, explicit PTES, unchanged network/solar criteria, existing
prepared inputs and seasonal initial states. These remain independent initial
problems with fresh boiler/controller state and energy books, not a trajectory.
The earlier week measurements have only one repetition per case and no phase
breakdown, so this check establishes three new unprofiled measurements per day.
There is no extra warmup; immutable process caches remain populated between runs.

The initial versioned reference in `docs/performance_reference.json` was recorded
from clean implementation commit `79ac7d2` (based on `cff7c80`), with unchanged
simulation/model code. Hardware: Intel Core i7-11800H, x86-64, Linux under WSL2;
Python 3.13.18, PathSim 0.32.1, NumPy 2.5.5, SciPy 1.18.1 and TES-1D 2.1.0.
All times below are wall seconds; the JSON retains full precision and all phases'
individual measurements.

| Case | Integration samples | Initialization median | Integration median | Export median | Total median |
| --- | --- | ---: | ---: | ---: | ---: |
| winter-detailed | 1.710 / 1.815 / 1.779 | 0.320 | 1.779 | 0.286 | 2.398 |
| summer-detailed | 2.669 / 2.573 / 2.582 | 0.315 | 2.582 | 0.259 | 3.133 |
| summer-engineering | 0.654 / 0.655 / 0.691 | 0.305 | 0.655 | 0.068 | 1.057 |

Accepted intervals/solver calls/PTES advances/copies/native substeps are
1152 / 1152 / 288 across these cases; combined PTES/buffer advances are twice
those counts. Residual evaluations are 2304 / 4365 / 1092, Newton updates and
Jacobians 0 / 527 / 132. Inner network evaluations are 2510 / 4365 / 1092,
solar operating-point evaluations 20080 / 90244 / 22615. Each case's work is
identical across its three repetitions. All balances pass; rejected attempts,
convergence failures and active-set retries are zero. The first independent
check returned `ok` for all three cases (+9.7%, -3.9%, -2.6% integration), with
unchanged physical results and work. A separate missing-input check returned
`unavailable` for all cases and exit 2.

The existing numerical runner builds a fresh runtime per repetition, disables
transactional audit snapshots and retains normal production work counters.
Initialization includes graph construction and prepared-input loading; integration
includes `run()` and its mandatory result/balance gates. Export separately measures
the native archive plus normalized configuration; temporary archives are removed.
Total includes those phases and small work-counter collection overhead. YAML
parsing/validation, source hashing, Python startup/imports, report comparison and
report persistence are outside that measured total. Optional exports in the Python
comparison runner now execute per repetition, rather than only after the last run.
Each phase retains its individual measurements; integration retains its median.
The console reports all phase medians; phase medians need not sum to total median.

Output identifies every case, integration change, status, result/work assessment,
phase medians and each changed work channel. JSON retains full assessments without
accepted-step traces. Physical comparisons use native energy, inventory, water/soil,
boiler and routed observation summaries, never integration of plot curves. A
scalar passes with absolute deviation <= 1e-3 in its SI unit or relative deviation
<= 1e-8; near zero, only the absolute bound applies. Configuration and input content
must match exactly, and runtime conservation gates must still pass independently.
These reproducibility bounds compare the *same* numerical configuration; they
are not application accuracy targets for a coarser profile.

Each repetition is checked; reported work changes use the maximum per channel.
Generic work counts may increase up to `max(reference * 1.10, reference + 2)`.
Failure, retry and fallback counters may not increase, accepted counts must match,
and rejected attempts may not increase. Missing numeric work cannot pass. Outer
residuals, convergence checks, actual Newton updates, Jacobians, solver calls,
TES copies/advances/internal substeps, routing and inner network/solar counters
are assessed separately from physical outputs and independently of hardware.
Residual magnitudes and residuals-per-call are reported, not treated as work
counts. Unsupported solver families remain null. Small synthetic tests enforce
the stronger structural identities above, so a redundant TES advance cannot hide
behind a generic percentage allowance.

Integration median changes <= +10% are `ok`, > +10% through +20% are `warning`,
and > +20% are `potential_regression`. Configure these orientations with
`--warning-fraction 0.10 --regression-fraction 0.20`. A timing regression is
confirmed as `regression` only if all three current measurements exceed the
reference median by the regression limit, configuration matches, and host/CPU,
platform, Python and relevant dependency versions match. The host identifier is
hashed. Different environments print `LIMITED`; their time differences cannot
produce a confirmed timing failure. Work/result failures remain failures there.
Exit 1 signals failed physics/work or a confirmed timing regression, exit 2
identifies unavailable local inputs, and exit 0 includes warnings and unconfirmed
potential regressions. All statuses remain visible in console and JSON.

Shared-host load, CPU power management, cache state and the reference distribution
can still affect timing. Rerun suspicious results under comparable conditions;
prefer a direct comparison with the recorded implementation commit on the same
machine before attributing a slowdown to code. These limits are initial guidance,
not hardware-independent guarantees or an automated performance service. Missing
local Tempelhof inputs explicitly mark the affected cases `unavailable`; synthetic
checks require no private inputs. The optional TES-1D extra is required for storage
benchmarks. No private measurements or raw prepared input files are committed.

To deliberately establish a new reference, choose a **new file**, for example:

```sh
uv run --locked --extra tes-1d enersyslab compare-numerics \
  projects/schloss_tempelhof/benchmarks/performance.yaml \
  --record-performance-reference docs/performance_reference_NEXT.json \
  --output /tmp/performance-reference-recording.json
```

Recording refuses an existing reference and writes no reference if any case
fails or is unavailable. Comparison never updates it, and output cannot point to
the reference itself. First explain the intended code/configuration/environment
change, review accuracy and balances, and confirm any regression against the old
implementation. Record from a reviewed commit with stable hardware and no other
benchmark processes. Review the new JSON (commit, source hashes/dirty state,
content-addressed effective configuration, initial states, dependency/platform
identity, individual times, work and physical summaries), document the reason in
the commit, then deliberately switch the documented reference path. Do not raise
limits or replace a reference merely to make a regression pass.

## Bounded release acceptance and horizon probes (C3h.3)

Use the optional POSIX worker for persistent progress during a bounded run:

```bash
timeout -k 5s 660s uv run --locked --extra tes-1d python \
  scripts/accept_modular_release.py \
  tests/fixtures/tempelhof_legacy/scenarios/modular_solar_70_engineering.yaml \
  --output /tmp/solar70-release --integration-limit-s 540
```

The initial C3h.3 attempt was blocked by event scaling; C3h.3a fixes its cause.
The resumed three-year acceptance and the historical abort are recorded in
[compact evidence](evidence/solar70_c3h3_acceptance.json). The engineering entry
is recommended for the validated annual-energy purpose, with the local
temperature/control limitations stated in the project guide. Large traces remain
local. No timing reference or generic numerical default was changed.

The daily performance suite passes because it builds daily graphs. To reproduce
the annual graph's event cost without another full year, add
`--probe-duration-s 86400`, choose a fresh output directory, and bound integration
to 10 s and the outer process to 20 s. The graph still has the annual horizon;
only its first day is integrated. Compare with a separately prepared one-day
scenario, using the same initial state and numerics. The profiled C3h.3 probes
were 0.857/10.583 s for daily/annual graph construction horizons, with identical
energies. Profiling inflates these times; see evidence for unprofiled timing.
PathSim remains the owner of all simulation events.

`progress.jsonl` is readable before completion and contains phase clocks, native
simulation/accepted times, actual accepted dt bounds, accepted/rejected counts,
existing residual/Newton/TES/substep/fallback counters, and the last committed
operating state. Counter samples may include a trial in progress. Missing
`acceptance.json` means incomplete, even when some portable files exist. A killed
run is not a physical restart checkpoint. A deliberate 0.15 s integration alarm
verified persisted diagnostics before the first annual attempt.

## Native input-event scaling (C3h.3a)

The C3h.3 cause was `RoutedCoordinator.__init__`: it registered one single-shot
`Schedule` per source hour/input change. PathSim 0.32.1 repeatedly scans registered
block events for buffering, detection and estimation. Even inactive objects stay
in that list. A daily performance graph concealed the cost of 8,759 objects in
an annual graph. The original C3h.3 evidence above is unchanged.

The correction uses one native `ScheduleList` containing the sorted unique union
of known epochs. Its next-time lookup indexes the resolved-time history; it does
not scan all future timestamps. This also handles irregular input grids without
a separate scheduler. Heat-supply inputs and off-grid solar-control changes use
the same factory. Existing periodic controller and legacy weather `Schedule`
objects were already bounded and remain unchanged. No provider, physical model,
solver defaults, installed library or rollback contract changes.

Inspection of the pinned installed `Schedule`, `ScheduleList`, `Event` and native
simulation loop found one completion detail: an exhausted list estimates its last
resolved time until its next `detect`. With an adaptive ODE this introduces tiny
accepted steps. The list callback therefore calls the public `off()` immediately
after final resolution. Native `reset()` clears its history and reactivates it.
The factory contains no scheduling cursor or time advancement. Empty input lists
register no event. Tests exercise exhaustion as well as future pending events.

### Measured full-graph prefixes

[Compact measurements](evidence/event_scheduling_c3h3a.json) retain three serial
unprofiled repetitions before and after the correction on the same host/dependencies.
Every graph was built for the stated horizon **before** limiting execution to
86,400 s. Construction/input loading, integration including mandatory balance
gates, and export were separately timed. No tests or other benchmarks ran during
these measurements. Inputs, initial states, analytic mixed buffer, explicit PTES
coupling, 300 s communication maximum and strict solver settings match within
comparisons. The additional coarse case uses the prior screening tolerances
(0.01 K / 1000 W), still at 300 s. No complete year was integrated.

| Configured graph | Objects before → after | Stored epochs after | Integration before → after, median s |
| --- | ---: | ---: | ---: |
| 1 day, strict | 23 → 1 | 23 | 0.563 → 0.522 |
| 7 days, strict | 167 → 1 | 167 | 0.649 → 0.534 |
| 30 days, strict | 719 → 1 | 719 | 0.759 → 0.503 |
| 365 days, strict | 8,759 → 1 | 8,759 | 3.154 → 0.494 |
| 1 day, coarse | 23 → 1 | 23 | 0.521 → 0.507 |
| 365 days, coarse | 8,759 → 1 | 8,759 | 3.357 → 0.514 |

Strict annual/day ratio changes from 5.60 to 0.946; coarse ratio from 6.44 to
1.013. All corrected horizon differences are below 10%. Initialization medians
are 0.33–0.42 s after correction; source loading and stored timestamp memory
may still scale with input size. No process-wide peak-memory claim is made.
Each probe accepted 288 intervals and rejected none. Exact accepted-history
SHA-256 (including native times, dt, states and interval energies), all numerical
work counters, physical outputs and strict balance/interface gates match before
and after and across horizons. The public rejection/localization fixtures cover
the lifecycle that these winter probes do not exercise.

A winter-only linear extrapolation is about **180 s integration per year**
(365 × 0.494 s). This removes the old horizon multiplier; it is not an annual
runtime guarantee. Seasonal nonlinear/solar work, long-run states, native recording
and export growth were unmeasured at the C3h.3a checkpoint. The resumed
C3h.3 annual measurements below now cover these three configurations.
The available site inputs cover one year and providers reject missing coverage;
no multi-year site probe or automatic annual repetition was introduced.

### Permanent regression and reference policy

Run the original stored performance check as before. Run the added horizon check:

```bash
uv run --locked --extra tes-1d enersyslab compare-numerics \
  projects/schloss_tempelhof/benchmarks/horizon_performance.yaml \
  --performance-reference docs/horizon_performance_reference.json \
  --output /tmp/horizon-performance-check.json
```

This reuses the C3h.1 reference format, environment/missing-input handling,
unprofiled repetition policy, physics/work assessment, warning (>10%) and
repeated-regression (>20%) thresholds. `graph_duration_s` builds the complete
configuration first; `duration_s` (default one day) then limits execution only.
Both durations, object counts, stored timestamps and exact history hashes are
recorded. `horizon_reference` additionally compares equal prefixes on the current
host, allowing only configured duration to differ; all other physical/input
configuration must match. Every repetition must have identical native histories
and work and bounded event objects, independently of timing comparability with
the stored host. These paired assessments participate in exit status. Invalid
pairs fail before execution. No annual integration is part of the regression.

The additional reference is deliberate and separate; `performance_reference.json`
was not overwritten. Its first recording identifies base commit `6ea409c` plus
the dirty correction through exact source hashes. The compact evidence preserves
the before/after comparison. Updates must choose a new reference file with
`--record-performance-reference`, following the existing policy above.

`tests/test_event_scheduling.py` is the hardware-independent structural guard:
synthetic forcing, growing graphs, hourly/nondivisor steps, offset and irregular
input epochs, coincident changes, old/new interval attribution, native completion,
real LTE/event rejection, committed-state invariance and deterministic reset.
It also compares the other corrected builders against individual schedules.
The release worker's existing progress/alarms are retained and its identity now
adds the event inventory alongside its existing graph/prefix durations.

Validation: full TES-1D suite **1,395 passed, 1 skipped** (optional Pyinstrument),
Ruff and format checks passed; synthetic YAML validation, engineering CLI day
export and the annual-graph/one-day release worker all passed. The independent
horizon check returned `ok` for all six stored cases and all four horizon pairs.
The original C3h.1 check passed physics/work and exit 0 with +11.5/+15.2/+15.4%
timing warnings against its historical reference. A serial same-interpreter check
of unchanged `6ea409c` sources gave +16.4/+19.0/+15.4%; corrected execution was
4.2%/3.2% faster and effectively equal respectively. These measurements do not
support a code slowdown; the historical-reference warnings remain visible.
Exact times and validation metadata are in the compact evidence above.


The release worker also accepts `--export-limit-s` (default 90 s). Fix this
phase budget and the outer process timeout before starting a run; a larger
accepted-step archive may justify a different export budget. C3h.3's resumed
75 s stage used an explicitly declared 240 s export limit based on the measured
300 s export, without changing its integration limit during execution.


### Resumed C3h.3 annual evidence

All three sequential integrations and exports finish within budgets fixed before
the respective run. Integration/initialization/export/total seconds are
259.03/0.95/35.30/296.08 (screening), 284.75/0.79/41.77/328.31 (engineering),
and 1199.72/0.92/193.39/1397.25 (detailed). Integration expected/max budgets were
270/540 s for both 300 s stages and 1140/2280 s for 75 s. Whole-process limits
were 660/660/2580 s. The detailed 240 s export budget was selected beforehand
from the measured 300 s export; memory reached about 14 GiB and 210 MiB swap.
Full accepted histories are memory-intensive; no streaming redesign is included.

Stored daily timing classifications varied between invocations, including timing
regressions, while physical results/work checks passed. A direct contemporary
base/fix comparison gave +26% winter and -6% summer; the profiled winter was
15% faster with fewer calls after the fix. Repeated future-horizon ratios pass,
and actual annual work/timing stays bounded. These observations support the
technical annual decision while retaining machine-dependent timing warnings;
they do not convert the dated references into new thresholds.

Screening/engineering/detailed residual counts were 223428/268993/1075809,
Newton updates 1274/15855/63387, TES advances 210240/210240/840960, and internal
substeps 105120/105120/420480. Recovered active-set failures were 15/15/52, with
no rejected native intervals. See native machine evidence for complete counters.

The actual engineering year confirms nine plots (7.61 s, 120 s limit), replay
(42.03 s, 120 s limit), portable exports and physical restart compatibility.
Raw results are local under `/tmp/c3h3-final/`; no large traces are tracked.
The historical 17.5/131.4 minute stratified-buffer years are not a matched-model
comparison with these mixed-buffer years; retained C3f evidence remains the
architecture comparison. No additional historical annual run was performed.

## Shared result processing (P3)

`benchmark_result_processing.py` measures a single case in a fresh process.
Run cases **serially**, with the same Python environment, input files, numerical
profile and duration. It separates native integration including recording,
post-run native preparation, portable export and plot preparation/rendering.
Process Peak RSS includes imports; phase clocks exclude those imports. Peak RSS
uses Linux/POSIX `getrusage`; `ru_nswap` is a swap-out count, not MiB, and swap MiB
is explicitly unavailable. No physical tolerance, accepted-step recording,
forcing or controller setting is changed for these measurements.

```bash
uv run --locked --extra tes-1d python scripts/benchmark_result_processing.py \
  --scenario projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml \
  --duration-s 604800 --export-profile full --output scratch/p3-full
# Repeat in separate fresh processes/directories with:
# --export-profile selected --component buffer
# --export-profile summary
# --export-profile summary --plots

uv run --locked python scripts/benchmark_result_processing.py \
  --archive results/solar_70_c5/reference/year-1 \
  --component buffer --group storage_temperatures --output scratch/p3-saved-plots
```

The runtime and archive cases share P1 selection/P2 reduction. No new archive
format or renderer framework is introduced. Protected archives are read only.
The script also records exported channel sample counts and a SHA-256 over native
accepted records, independently of profile. A baseline can be measured by
extracting the source tree of `b3c9c02` under ignored scratch and setting
`PYTHONPATH` to that tree while using the same interpreter and script (full/archive
cases only). Use ordinary exports for the after cases; do not time the profiler.

Recording for reduced profiles spools rows; final report construction still
allocates compact full native columns/arrays. The first prototype repeatedly
unpickled all rows for each report channel; one journal transposition eliminated
that repeated work. Full keeps its existing resident history/raw interval JSON.
Further constant-memory thermal/calendar processing would need a separate,
measured increment with explicit period/state-statistic merge contracts. Native
arrays, temporary journal size, retained reduced display curves and accepted-step
index/time lists still scale with duration; no unbounded-year memory guarantee
is asserted. Native energy ledgers and duration-weighted operation counters remain
accepted exchanges, never plot samples.

Saved plotting reads projected columns one component at a time and reuses stored
native diagnostic reports. Older archives needing diagnostic reconstruction retain
an eager compatibility path; explicit native channel or storage-temperature-group
selection avoids it. Narrow noncumulative windows use 16,384-row blocks while
preserving neighbours, full-channel extrema and grid validation. Cumulative rate/
coverage preparation keeps its complete selected native component. These are
remaining, measured-scope resource limits rather than claims of general streaming.

Compact final measurements and validation are recorded in
[evidence](evidence/result_processing_p3.json). No new annual simulation was needed.
The pre-existing local results inventory was 7.638 GiB against 5 GiB; P3 created
no runs there, overwrote/deleted no protected archives, and removes its disposable
scratch configurations and benchmark/plot outputs after extracting compact evidence.

The stored C3h.1 check remains deliberately unchanged. On this host the P3 check
reported +31.0%, +29.2%, +53.7% `simulation_s` for winter-detailed,
summer-detailed and summer-engineering, all with passing results/work/configuration
checks, but timing exit 1. The contemporary unchanged `b3c9c02` control gave
+19.5%, +26.8%, +23.6%; it also retained timing warnings/regressions. Relative to
that control, P3 total medians were +4.3%, -2.5%, +17.3% respectively. These
short-case timing differences are material and unresolved; do not describe the
stored regression gate as passed or raise its limits.

The stored `simulation_s` phase includes `run()` preparation. P3 moves native
export mapping and ordinary calendar reporting into that phase so all consumers
share one preparation. An additional three interleaved before/after engineering
summer probes separated the native engine from preparation: median engine time
0.754 -> 0.870 s (after range 0.775–1.049 s), preparation 0.011 -> 0.031 s,
and total run 0.765 -> 0.896 s. Work/physical checks pass; variability and shifted
phase ownership do not establish that all of this difference is caused by P3,
and do not erase it. No general physical-solver optimization was attempted.


### Final serial measurements, 2026-12-17

One matched fresh-process observation per case, without concurrent tests.
These are engineering observations, not timing thresholds or statistical speed
certificates. Day/week have 288/2,016 accepted intervals. Integration includes
recording; preparation includes native mapping/reports and reset overhead.

| Window / case | Integration + recording s | Preparation s | Export s | Plot s | Peak RSS MiB | Results MiB | Plots MiB | Exported channel samples |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| day / before-full | 0.580 | 0.013 | 0.183 | 0.000 | 179.0 | 7.399 | 0.000 | 107508 |
| day / after-full | 0.517 | 0.028 | 0.187 | 0.000 | 181.0 | 7.400 | 0.000 | 107508 |
| day / after-selected | 0.551 | 0.139 | 0.029 | 0.000 | 162.6 | 0.537 | 0.000 | 15606 |
| day / after-summary | 0.552 | 0.127 | 0.011 | 0.000 | 162.7 | 0.339 | 0.000 | 0 |
| day / after-summary-plots | 0.559 | 0.135 | 0.016 | 0.560 | 197.4 | 0.339 | 7.397 | 0 |
| week / before-full | 4.371 | 0.063 | 1.516 | 0.000 | 297.8 | 49.660 | 0.000 | 750324 |
| week / after-full | 3.986 | 0.298 | 1.255 | 0.000 | 307.1 | 49.660 | 0.000 | 750324 |
| week / after-selected | 4.053 | 0.912 | 0.118 | 0.000 | 184.4 | 1.691 | 0.000 | 108918 |
| week / after-summary | 4.645 | 1.044 | 0.013 | 0.000 | 184.4 | 0.345 | 0.000 | 0 |
| week / after-summary-plots | 5.227 | 0.948 | 0.012 | 0.575 | 206.0 | 0.346 | 6.950 | 0 |

The existing annual archive's buffer temperature plot takes **9.473
-> 0.401 s**, **564.9 -> 83.7 MiB**
Peak RSS; total plot output including shared assets/manifest is
5.563 -> 5.040 MiB. Diagram definitions, native extrema
and complete curve reduction provenance match. This narrow native selection
avoids legacy thermal-diagnostic reconstruction; it is not a measurement of
unfiltered annual Debug plots.

For both simulation horizons, native accepted-history hashes match P2 and every
export profile. Parsed energy/calendar/thermal/routing reports and physical
restart files match exactly. Four independent one-day seasonal windows reused
from `benchmark_modular_seasons.py` / the maintained numerical benchmark also
pass with equal Full/Summary histories and reports. The synthetic accepted-step
fixtures cover native rejection, journal I/O failure before installation,
reset, short events/gaps, reduced-source resolution refusal, import boundaries,
missing channels, minimal restart and two-calendar-year report export.

Selectors currently project consumer output and archive input. Reduced profiles
still spool complete committed observations and prepare full native arrays for
reporting; they do not yet omit every unrequested observation channel. Full Peak
RSS remains close to P2, and the extra journal transposition costs preparation
time. Summary reduces file output sharply, while its memory advantage comes
primarily from replacing resident Python row trees. Keep these limits visible
when planning longer or multi-year runs.
