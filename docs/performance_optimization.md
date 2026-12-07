# Optimization priorities after profiling

The transfer optimizations have since been implemented. See the
[production measurements and equivalence evidence](performance.md#production-recording-transfers).
The experiment and recommendations below describe the historical prototype;
`scripts/benchmark_transfers.py` now compares explicit legacy transfers against
production for both single-store and routed weather runtimes.

## Evidence and scope

The first profiling run is documented in [performance.md](performance.md).
This follow-up on 2026-12-07 examines the pinned implementation and tests two
specific data-transfer changes in isolated runtime instances. Production runtime
and third-party source files were not changed. The diagnostics implementation
is committed as `40fc4c3`. The experiment loaded the then-current single-storage
scenario before the working scenario was concurrently changed to direct solar
supply with an additional buffer. The measurements describe the loaded
single-storage configuration, not the current direct-buffer YAML. Local ground
telemetry and replay changes also remained in the worktree.

The main finding is that repeated publication and transfer of observations cost
more than the external thermal state advancement in this winter scenario.
The 148-channel storage publishes outputs 42,507 times in a seven-day run:
approximately 6.29 million scalar output writes. The graph has 151 connections,
including 148 separate storage-to-recorder connections. The external thermal
model advances only 8,064 times, once per accepted 75-second interval.

The exclusive lightweight timings from the earlier seven-day run were:

| Cost area | Measured seconds | Interpretation |
| --- | ---: | --- |
| Storage `update` | 3.87 | Publication, derived observations and scalar output writes |
| PathSim `_update`, excluding instrumented children | 2.16 | Graph traversal and connection transfer, plus uninstrumented engine work |
| External TES advancement | 1.25 | Physical state copy and external thermal/soil calculations |
| Private model `deepcopy` | 1.11 | Isolating solver caches and model state for one residual evaluation |
| Export | 1.60 | Entire export phase; includes child serialization and validation |

Integration in that run took 10.69 seconds. The export row is a separate phase;
its inclusive cost must not be added again to its child CSV writer timings.
These profiled costs locate hotspots but are affected by instrumentation.
The following experiments therefore measure unprofiled execution directly.

## Controlled transfer experiments

Four variants were compared without profiling, using the same configuration:

- **Baseline:** current adapter and graph.
- **Bulk publication:** replace only the adapter's scalar register assignment
  loop with PathSim's public `outputs.update_from_array(values)`.
- **Bundled connections:** replace 148 individual storage-to-recorder
  connections with one multi-channel `Connection`, preserving order and all
  channel values. The graph then has four connections in total.
- **Both:** combine the two changes.

Every variant constructs a fresh runtime. The experiment changes only that
instance's publication method or constructs a graph through the existing public
PathSim API. Model arithmetic, solver type, tolerances, steps, controllers,
events, initial conditions, output channels and CSV representation are retained.
The publication-method prototype derives from the current adapter source and
checks its expected assignment loop before replacing it; it does not edit the
adapter or PathSim files. This is an analysis tool, not a production patch.

Three interleaved repetitions per variant were run for one day. For seven days,
three baseline/combined pairs were run. The seven-day experiment does not
separately estimate each individual change. Measurements include runtime reset
but exclude construction, equality checking and export. All exports were also
performed and their physical acceptance gates checked.

| Window | Variant | Median execution (s) | Reduction versus same-session baseline |
| --- | --- | ---: | ---: |
| 1 day | Baseline | 2.044 | — |
| 1 day | Bulk publication | 1.664 | 18.6% |
| 1 day | Bundled connections | 1.533 | 25.0% |
| 1 day | Both | 1.255 | 38.6% |
| 7 days | Baseline | 14.316 | — |
| 7 days | Both | 8.216 | 42.6% |

The seven-day medians correspond to approximately 1.74 times the simulation
throughput. Individual baseline executions ranged from 13.59 to 15.79 seconds;
combined executions ranged from 8.08 to 12.04 seconds. Paired reductions ranged
from about 24% to 43%, indicating substantial host timing variation. Do not
compare absolute times directly with the earlier profiling session, whose host
load differed. The ranges here do not overlap; the speed advantage is larger
than the observed noise, but its exact percentage is not a production guarantee.
Whole CLI speedup will be smaller because loading and export remain.

Native state values, time stamps, accepted dt and component observations were
bit-identical across all runs. Post-hoc SHA-256 comparison confirmed that every
exported CSV, including pump switching traces, was identical across variants
and repetitions for each window. One day still accepted 1,152 steps and seven
days 8,064. All physical/energy acceptance gates passed. These winter windows
had no rejected steps and no admitted solar heat; this does not establish
summer or rejected-trial equivalence.

[Timing evidence](performance_transfer_measurements.json) contains individual
runs and medians without physical site data. Local exports are under
`/tmp/enersyslab-transfer-experiments`. To reproduce the experiment:

```bash
uv run --locked --extra tes-1d python scripts/benchmark_transfers.py \
  /tmp/enersyslab-performance/7d-5-lightweight \
  --output /tmp/transfer-experiment --repeats 3
```

Passing a profiled run directory reconstructs its effective YAML configuration
under the experiment output directory, using the original weather/demand paths.
Those input files must still be available and unchanged. Alternatively supply
a compatible single-storage scenario YAML. The present operational
`tempelhof_solar_70.yaml` has meanwhile been changed to direct-buffer routing
and is intentionally rejected by this particular experiment. The saved
single-storage snapshot is also available locally at
`/tmp/enersyslab-transfer-config/scenario.yaml`.

The script supports the single-storage stratified weather runtime; it is not a
generic optimization for arbitrary graphs. By default it runs one and seven
days. `--days 1 --repeats 1` is a short functional check. It compares all CSVs,
checks in-memory trace fingerprints and fails if physical acceptance fails.

## Recommended implementation order

### 1. Bundle recording connections

This is the strongest first task by benefit relative to implementation effort.
The declaration in `try_simulation.build_try_simulation` currently creates one
connection per recorded storage channel. PathSim 0.32.1 already supports
multi-channel port references and transfers. Use that supported API to retain
all native observations while reducing Python graph traversal.

The one-day isolated experiment reduced execution by 25%. A production change
must test channel order, mixed and stratified graphs, complete soil profiles,
hourly/controller events, reset and forced step rejection. Apply the same
pattern to the routed graph only after its separate regression checks. Do not
remove graph updates or change RK stages. No third-party patch is necessary.

### 2. Publish the output register in one operation

`TwoCircuitStorage.update` currently loops through 148 scalar assignments.
`Register.__setitem__` performs Python type/shape/index checks for each value;
`Register.update_from_array` already provides a supported contiguous update.
The isolated one-day result was an 18.6% reduction. Combining it with bundled
connections reduced execution by 38.6–42.6% in the measured medians; individual
savings are not additive because the two changes affect overlapping overhead.

Check register size and unchanged channel values after reset, accepted commit,
rejection and graph initialization. The routed adapter extends publication,
so its additional outputs require separate coverage. This is lower numerical
risk than changing the physical solve because it preserves all computed values.

### 3. Cache derived observations after the transfer changes

The remaining publication path repeatedly builds lists/arrays, converts K/°C,
computes weighted average temperature, inventory and soil observations. These
are often identical across RK stages of a held interval. The sampled initial
run attributed about 1.17 seconds to ground observations and 0.81 seconds to
`numpy.average` within 26.38 seconds of sampled execution. Sampling distorts
absolute times; these are leads for another unprofiled experiment.

First reprofile the bundled/bulk implementation to measure the remaining cost.
Then consider a cached publication vector for the committed or candidate state
and invariant geometry weights. Cache validity must include cumulative
energies, candidate/committed selection, held ambient and interval inputs.
Explicitly invalidate on reset, new trial, rollback and commit. Caching by time
alone is unsafe because different trial states can share a timestamp. Preserve
floating-point reduction order if byte-equivalent output is required.

### 4. Replace conservative deep copying only with an explicit copy contract

The adapter copies the full external model once per residual evaluation and
copies physical state before advancement. That protects committed state and
mutable model caches during failed attempts. A shallow copy would be unsafe.

The pinned external solver precomputes arrays such as `_V_nodes`, `_C_nodes`
and `_K_cond_iface`, which are candidates for shared read-only design data.
It also owns `_port_weight_cache`, `_fluid_cache`, `_K_cond_cache`, `_soc_cache`
and `_mass_balance_warned`; these require an explicit mutation/lifetime audit.
A clone must preserve internal aliases, including the loss model referenced
through configuration and through the solver, while isolating mutable trial
state. Physical water/soil state copying must remain independent.

A useful next investigation is to audit these boundaries, then define and
verify an external model clone/checkpoint operation. This can reduce copying
and allocations, particularly when solar operation requires more residual
iterations. The earlier week spent 1.11 seconds on model copying (about 10% of
integration); halving this specific cost would save about 5% of that integration,
not halve total runtime. The relative share will rise after transfer work is
reduced. Require rejection fingerprints, independent replay and cache-isolation
tests before replacing `deepcopy`.

### 5. Optimize export and short-run setup according to workload

Seven-day export cost about 1.60 seconds in the earlier instrumented run, with
CSV writing dominant. Keep native times and all requested channels. Benchmark
column preparation and numeric serialization before selecting a replacement;
NumPy text writers are not automatically faster, and numeric formatting changes
can break compatibility. For annual runs, record both export duration and
memory. Optional output-channel selection would be a separate contract change.

Weather and demand are each parsed during validation and again during runtime
construction. A validated immutable prepared-input bundle could remove the
second parse. Its earlier combined cost was only about 0.28 seconds for a week,
but it matters for many short design-study runs. Content hashes and source-file
changes must remain detectable; a global path-only cache would be unsafe.

### 6. Reduce profiling overhead separately

Lightweight profiling itself currently adds about 10–14% wall time. One avoidable
allocation is `self.operations.setdefault(key, Timing())` in `Timings.stop`:
Python creates a fresh `Timing` even when the key already exists. The initial
week collected 390,432 instrumented operation invocations, so this creates many
short-lived objects. Resolve or create each aggregate once when installing a
wrapper, or allocate only after a failed dictionary lookup. Preserve recursive
scopes, deterministic-clock tests and exception unwinding.

This improves diagnostic runs, not ordinary unprofiled simulation. Measure it
separately; it cannot substitute for reducing the actual transfer bottleneck.
Per-call frame-list allocation and unnecessary wrappers around no-op lifecycle
methods are further candidates, subject to preserving reported metrics.

## Work that is not justified by these measurements

- Reducing rejected steps: none occurred in these windows. A rejection problem
  may exist elsewhere, but these data do not show one.
- Loosening solver tolerances or extending the coupling interval: these change
  accuracy and cannot be justified as implementation optimizations.
- Replacing the thermal solver or adding JIT compilation first: external
  advancement was about 12% of the earlier integration. Even eliminating that
  entire category cannot recover the measured transfer overhead.
- Parallelizing tiny per-layer operations: overhead and transactional complexity
  may exceed the benefit. Independent scenario processes are a different task.

Promote the two transfer changes first, verify forced-rejection and solar-active
cases with synthetic fixtures, then repeat unprofiled comparisons and reprofile.
Cache/copy/kernel work should follow the new measurements rather than the old
ranking. No production optimization is applied by this analysis commit.
