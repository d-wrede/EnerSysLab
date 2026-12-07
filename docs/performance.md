# Simulation performance diagnostics

Use any validated scenario through the normal YAML entry point:

```bash
uv run --locked enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml \
  --duration 30m --profile --output results/loop-profile
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/tempelhof_solar_70.yaml \
  --duration 7d --profile --output results/tempelhof-week
uv run --locked --extra tes-1d --extra profiling enersyslab simulate \
  projects/schloss_tempelhof/scenarios/tempelhof_solar_70.yaml \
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
  projects/schloss_tempelhof/scenarios/tempelhof_solar_70.yaml \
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
medians, with identical native CSVs. The production runtime remains unchanged;
the report lists the additional regressions required before adopting them.
