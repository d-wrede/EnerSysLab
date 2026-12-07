# Implement bundled recording transfers and bulk output publication

Status: Implemented, 2026-12-07. See the [production transfer report](performance.md#production-recording-transfers)
and [timing evidence](performance_transfer_production_measurements.json).
The original implementation plan below is retained for review.

Implement both transfer optimizations together in one reviewable change. Reduce
Python overhead while preserving physical calculations, solver decisions,
transactional state handling and the existing result format.

## Evidence and expected benefit

The [optimization analysis](performance_optimization.md) measured 38.6% lower
one-day execution time and 42.6% lower seven-day execution time when both
optimizations were combined. All exported CSVs were identical. These results
apply to the previous single-storage winter configuration. They are a benchmark
reference, not a performance guarantee for the current direct-buffer plant.

## Scope

1. Replace individual storage-to-recorder connections with a supported
   multi-channel PathSim connection in `try_simulation.build_try_simulation`
   and `routing_simulation.build_routing_simulation`.
2. Replace the scalar output assignment loop in `TwoCircuitStorage.update`
   with the supported register bulk-update API.
3. Handle the additional buffer/routing outputs in `RoutedStorage.update`
   efficiently while retaining the base and subclass channel boundaries.
4. Add targeted regressions, repeat unprofiled measurements and update the
   performance documentation.

Keep model equations, coupling intervals, tolerances, solver stages, events,
controller behavior, private trial copies and accepted-step recording unchanged.
Do not introduce observation caching, model-copy optimizations, new output
selection, third-party patches or profiling optimizations in this task.

## Implementation plan

### 1. Capture reproducible baselines

At drafting time, the concurrently changing worktree has four failing tests:
`test_weather_and_routing_profile_equivalence[True]`,
`test_yaml_pellet_fallback_balances_reset_and_rollback` and
`test_two_saved_variants_compare_with_identical_synthetic_forcing` use five
initial layers against a ten-layer plant;
`test_charge_below_network_temperature` has a collector outlet expectation
mismatch. Ruff formatting also reports `solar_routing.py`. Resolve these as
separate baseline work, or use an isolated known-passing revision with frozen
inputs. Do not mix those model/configuration changes into this optimization.

- Inspect current repository instructions, architecture and pinned PathSim APIs.
- Freeze separate effective configurations for the single-storage comparison
  and the current direct-solar/buffer/PTES assembly. Record source/data hashes,
  revision, dirty status, initial state and output channel configuration.
- Save unprofiled reference runs for one and seven simulated days where local
  inputs permit. Use unchanged inputs for subsequent comparisons.
- Keep private inputs and physical traces outside version control. Use small
  synthetic fixtures for all correctness regressions.

### 2. Bundle recording connections

- Use PathSim's public multi-channel `Connection` and port-reference APIs.
  Preserve exact source/target index order and channel count.
- Retain the existing telemetry connections in the single-storage runtime and
  all additional buffer/routing channels in the routed runtime.
- Preserve the complete directed graph semantics. Do not remove update calls,
  RK stages or scheduling callbacks to obtain a speedup.
- Cover both the mixed and stratified branches of the weather builder. Avoid
  changing unrelated constant-input graph wiring unless required for correctness.

### 3. Publish outputs in bulk

- Use `Register.update_from_array` for the base adapter's output prefix.
- Account for the routed subclass: its register is longer than the base output
  vector. A base update must preserve the routing suffix and existing capacity.
- Use supported APIs for the routing suffix. Check whether a supported slice
  assignment is efficient; inspect its resizing behavior in PathSim 0.32.1
  before choosing it. A full assembled vector is an alternative if it preserves
  the current publication order and avoids redundant writes.
- Preserve initial sampling, committed-versus-candidate selection and register
  contents across reset, trial construction, rejection and successful commit.
- Do not use direct access to private register storage as a shortcut.

### 4. Verify numerical and transactional equivalence

Use saved small reference traces or explicit legacy publication/connection
variants in tests to compare before and after behavior. Cover:

| Case | Required checks |
| --- | --- |
| Mixed weather storage | Channel order, telemetry, native times and dt, unchanged energy results |
| Stratified storage with ground | All water/soil channels, values and inventories |
| Direct supply with buffer and PTES | Base output prefix, routing suffix, both store states and separated energies |
| Solar-active operation | Actual charging, controller switching and hourly forcing boundaries |
| Forced rejection | Accepted/rejected attempt decisions, committed water/soil/buffer state, rollback fingerprints and absence of rejected observations |
| Reset and repeated run | Identical time axes, outputs, counters and final state |
| Initial and terminal sampling | No missing channels, register truncation, duplicate physical rows or endpoint shifts |

Require exact equality of native times, dt, state/channel arrays and generated
CSV bytes for identical runs in the same environment. Existing conservation,
physical-validation and interface tolerances must continue to pass. Do not relax
equality assertions or numerical tolerances to accommodate a transfer change.

### 5. Measure the combined implementation

- Run at least three interleaved unprofiled baseline/optimized pairs per
  configuration and duration. Keep construction, execution and export timings
  separate. Do not run competing benchmarks or the test suite concurrently.
- Compare medians and ranges; record environment and provenance. Repeat when
  noise prevents a useful comparison. Add no machine-dependent timing assertions
  to correctness tests.
- Measure the combined production implementation directly. The existing
  experimental script prototypes changes on the baseline and must not silently
  reapply an optimization to an already optimized implementation. Adapt it or
  compare isolated baseline and optimized revisions with the same input snapshot.
- Aim to reproduce a substantial reduction on the single-storage reference;
  use the previous roughly 39–43% as a comparison point, not a hard threshold.
  Establish the benefit independently for the current direct-buffer assembly.
- Reprofile after measuring unprofiled execution to identify the new bottleneck.
  Report regressions or inconclusive results explicitly.

## Acceptance criteria

- Both optimizations are present in the production runtime, including correct
  handling of the routed subclass's extended output register.
- All equivalence and forced-rejection checks pass; output channels, numerical
  behavior and transactional semantics remain unchanged.
- Baseline/optimized measurements are reproducible for both relevant plant
  configurations, with identical forcing and starting conditions.
- `README.md` and `docs/performance.md` describe the resulting behavior and
  measurements. Update `docs/architecture.md` for the changed integration
  implementation; no domain or result contract change is expected.
- The change is delivered with focused tests, timing evidence and one coherent
  PR/commit description. Unrelated worktree changes remain separate.

Run the repository checks before handoff:

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
```

Also exercise the changed weather runtimes through their YAML entry points,
using the required `tes-1d` extra for stratified/routed examples. Explicitly run
the optional-adapter regressions with that extra if the default environment
skips them. Include the relevant entry points, durations and results in handoff.

## Implementation handoff

Review description: reduce repeated Python recorder transfers and scalar output
writes with PathSim's ordered multi-channel connection and public register bulk
APIs. Preserve the routed output suffix and existing publication order. Exact
legacy/production regressions cover mixed/stratified/soil/routing/pipe graphs,
solar control, real rejection, committed-state fingerprints, reset and CSV bytes.
No domain, controller, physical model or result contract changed in this task.

Three interleaved pairs per duration/configuration measured 36.1% / 35.8% less
single-store execution time and 38.7% / 39.4% less routed execution time for
one/seven days. Both frozen YAML entry points also passed seven-day profiled
runs with identical CSVs. The current operational routed YAML passed a one-day
CLI run. Private configurations and traces remain outside version control.
See `performance.md` for reproduction, provenance, ranges and remaining costs.
