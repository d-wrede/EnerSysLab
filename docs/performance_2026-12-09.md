# Solar70 performance and control investigation — 2026-12-09

> Historical investigation/checkpoint; its original scope and measurements remain.
> See [current architecture](architecture.md) and [accuracy guidance](numerical_accuracy.md)
> for subsequent integration and numerical decisions.


The current working configuration takes approximately twice as long as the
configuration at `21d3ca3` in the first winter week. Running the **old
configuration on current code** recovers almost all of the old performance.
The main additional cost is the coupled stratified buffer and its interaction
with solar admission and network flow selection. The original bulk recording
optimization is still present.

During solar operation, repeated physical evaluations inside the algebraic
coupling dominate. Neither the pellet cascade's command calculation nor
PathSim step rejection is the main bottleneck in the measured windows.

## Scope, evidence and interpretation

- Working source: `31a7f3d`, including the pre-existing uncommitted stratified
  buffer and related changes. Production plant, controls, inputs, initial
  states and solver settings were not edited by this investigation.
- Host: Intel i7-11800H, Linux WSL2, Python 3.13.18, PathSim 0.32.1,
  TES-1D 2.1.0, NumPy 2.5.5, Pyinstrument 5.1.4.
- Three alternating repetitions per short-run comparison, each in a fresh
  process. Unprofiled wall times determine performance comparisons. One
  separate cProfile run per alternative supplies exact function counts.
  Two additional runs use nested wall-clock scopes for attribution.
- The January CLI comparison uses the operational annual input files and a
  duration override. April and July experiments use offline excerpts of the
  same prepared weather, solar and demand files, rebased to time zero. Prepared
  solar geometry and irradiance are retained, never recalculated for January.
  An extra weather hour preserves interpolation at the final edge; the first
  half-hour follows the provider's outer-edge constant-temperature convention.
- Excerpts start from the configured PTES/soil/buffer temperatures and cold
  boilers. They are **independent initial-value experiments**, not physical
  April/July checkpoints after a simulated winter. A separate warm-PTES test
  starts all water layers at 75 °C. These are abstract non-leap TRY dates.
- Native CSV hashes match across repetitions and profiling modes for each
  unchanged configuration. All completed runs pass their export balance gates.
  Alternative configurations deliberately produce different physical results.
- [Portable measurement evidence](performance_2026-12-09_measurements.json)
  contains timings, counters, aggregate comparisons and source hashes.
  Local effective YAML, prepared excerpts, native results, pstats and profiles
  are under `results/profiling_2026-12-09/`, excluded from version control.

Timing scope matters: the benchmark CLI clock starts after common Python
imports. It includes configuration loading, graph construction, execution,
export and, where requested, diagnostic rendering. It does not measure shell,
`uv` or interpreter startup. The excerpt benchmark separates loading,
construction, simulation and export; its shorter input files reduce loading
cost relative to the operational annual files.

## Has performance regressed since the optimization commit?

The historical source and its tracked Solar70 YAML were extracted directly
from `21d3ca3` into `/tmp/enersyslab-profile-21d3ca3`. The same installed
dependencies and local prepared input files were used throughout. The old
installation has two simple collector fields, a mixed buffer, an ideal load
and a simple boiler. It differs from the common-field configuration used in
the older frozen report in [performance.md](performance.md).

| Source and configuration | Days | Simulation median (s) | Range (s) | Export median (s) |
| --- | ---: | ---: | ---: | ---: |
| `21d3ca3` source, its tracked YAML | 1 | 0.644 | 0.638–0.648 | 0.196 |
| Current source, same historical YAML | 1 | 0.665 | 0.663–0.683 | 0.210 |
| `21d3ca3` source, its tracked YAML | 7 | 4.674 | 4.669–4.792 | 1.395 |
| Current source, same historical YAML | 7 | 4.759 | 4.710–4.901 | 1.382 |
| Current source and working Solar70 YAML | 1 | 1.225 | see JSON | 0.291 |
| Current source and working Solar70 YAML | 7 | 9.565 | see JSON | 2.060 |

The same-configuration simulation difference is approximately +3.1% for one
day and +1.8% for seven days, with overlapping seven-day ranges. The current
working configuration is approximately 2.05 times the historical seven-day
execution time. This supports a cost increase from additional model/control
work, rather than a loss of the original recorder optimization. It does not
assign a causal runtime increment to every intermediate commit.

Historical and current-code historical CSVs have different portable units.
After reading both through the current SI reader, all common columns agree
within `rtol=1e-12, atol=1e-6` in the one-/seven-day comparison. They must not be
compared as raw bytes across those result format versions.

## Current execution, profiling overhead and export

| Window | Repetitions | Simulation (s) | Export (s) | Measured CLI wall (s) |
| --- | ---: | ---: | ---: | ---: |
| January 1, ordinary CLI | 3 | 1.225 | 0.291 | 1.857 |
| January 1–7, ordinary CLI | 3 | 9.565 | 2.060 | 11.985 |
| January 1–7, lightweight diagnostics | 3 | 10.512 | 2.123 | 12.985 |
| January 1–7, Pyinstrument plus diagnostics | 1 | 21.160 | 2.126 | 30.237 |
| April 10 excerpt, current model | 3 | 1.232 | 0.293 | separate phases in JSON |
| July 1 excerpt, current model | 3 | 5.567 | 0.304 | separate phases in JSON |
| July 1–7 excerpt, evolving states | 1 | 27.725 | 2.100 | separate phases in JSON |

The ordinary seven-day run spends about 17% of its measured CLI time in
export. Lightweight profiling adds about 8.3% to CLI wall time and 9.9% to
simulation time. Pyinstrument plus instrumentation more than doubles measured
simulation time. cProfile also substantially changes Python call costs: the
July day takes 16.136 s under cProfile versus 5.567 s unprofiled. Use its call
counts and stacks, not its seconds as production estimates.

There are 240 recorded scope channels, compared with 213 when only the buffer
is reverted to mixed operation. The original multi-channel recorder connection
is retained. January and July detailed day runs accept 1,152 steps of 75 s,
reject none and report zero PathSim implicit iterations. January week accepts
8,064 steps, with zero rejections. PathSim's implicit-iteration counter does
**not** count the adapter's own Newton residual evaluations.

## Where execution time goes

Nested scopes separate both stores' copying and advancement, route calculation,
solar operating-point searches and publication. The following **exclusive**
categories are disjoint. They refer to measured diagnostic runs of 1.308 s
in January and 5.860 s in July, not overhead-corrected unprofiled timings.

| Work | January day (s / share) | July day (s / share) |
| --- | ---: | ---: |
| Solar operating-point searches including pipes and collector | 0.046 / 3.5% | 1.616 / 27.6% |
| External advancement of both stores, including loss/soil physics | 0.194 / 14.8% | 1.217 / 20.8% |
| Private trial-model deep copies, both stores | 0.201 / 15.4% | 1.199 / 20.5% |
| Output publication and derived trial values | 0.494 / 37.8% | 0.521 / 8.9% |
| Remaining routing, network balance and controller work | 0.169 / 12.9% | 0.659 / 11.3% |
| Coupling residual and step bookkeeping | 0.081 / 6.2% | 0.511 / 8.7% |
| Other scopes and unattributed wrapper/runtime work | 0.123 / 9.4% | 0.136 / 2.3% |

In July the combined external advancement splits into 0.746 s PTES and
0.471 s buffer; copying splits into 0.663 s PTES and 0.536 s buffer. The
buffer's influence is larger than its direct model cost because each global
residual reevaluates **both** stores and the entire boundary calculation.

The multiplication of work is visible in exact cProfile counts:

| July configuration | Accepted intervals | Joint residual evaluations | External model advances/copies |
| --- | ---: | ---: | ---: |
| Current stratified buffer and variable network flow | 1,152 | 7,008 | 14,016 each |
| Mixed buffer, same remaining settings | 1,152 | 1,152 | 1,152 each |
| Stratified buffer, fixed active network flow | 1,152 | 1,152 | 2,304 each |

The current four-outlet Newton solve builds a finite-difference Jacobian by
evaluating all outlets separately, then evaluates damped corrections and the
converged residual. There are 6.08 joint residual evaluations per accepted
interval on average in July, versus one in January. Each evaluation creates
private trial models and calls the routed boundary again.

For the July day this produces 7,516 `route_heat` calls, 23,453
`piped_operating_point` calls, 554,039 evaluations inside that operating-point
function, 562,683 collector solves and 1,108,078 pipe evaluations. The scalar
network return solve usually closes quickly in this particular window:
7,516 routing evaluations for 7,008 joint residuals. The solar searches and
outer store coupling are more important here than repeated network bisection.

The pure pellet cascade command consumes only 0.006 s in the detailed July
run; boiler interval physics adds 0.051 s. In January these are 0.002 s and
0.013 s. They are evaluated repeatedly during candidate calculations, but
remain minor costs. The July boilers are off because residual duty is below
their stable operating thresholds. Active network flow stays near its lower
bound, about 0.5–0.65 kg/s in the July week.

## Parameter choices and control behavior

These are isolated alternatives to the same July day, each with three
unprofiled repetitions. The reference demand is 0.917 MWh. Conservation checks
pass for every alternative; conservation does not imply identical trajectories
or adequate control time resolution.

| Alternative | Simulation median (s) | Change | Unmet heat (kWh) | PTES solar charging (MWh) |
| --- | ---: | ---: | ---: | ---: |
| Current: stratified buffer, variable flows, 75 s | 5.567 | reference | 97.08 | 7.258 |
| Mixed 15 m³ buffer, same total UA and initial temperature | 0.987 | −82.3% | 119.11 | 7.672 |
| Fixed active network flow of 8 kg/s | 1.390 | −75.0% | approximately 0 | 7.382 |
| Fixed solar flow limits of 15 kg/s | 3.289 | −40.9% | 130.22 | 6.773 |
| Coupling interval 150 s | 2.785 | −50.0% | 96.97 | 7.253 |
| Coupling interval 300 s | 1.413 | −74.6% | 96.57 | 7.253 |
| Wider pellet hysteresis | 5.533 | −0.6% | 97.08 | 7.258 |
| PTES initialized uniformly at 75 °C | 5.498 | −1.2% | approximately 0 | 4.686 |

**Buffer fidelity.** The mixed buffer avoids the joint four-outlet problem
and uses its analytical constant-power evolution. It is also about 32% faster
in January. However, the July reference switches direct solar supply and
buffer discharge on/off 22 times each, while the mixed-buffer alternative
switches them 238 times each. These counts are changes between accepted
intervals with power greater than `1e-5 W`, excluding the initial placeholder;
they are not physical relay starts or guaranteed continuous-time cycles.
The faster model therefore represents substantially different storage/control
behavior. Changing to mixed solely to recover runtime is a modeling decision.

**Network pump modulation.** Fixing the active flow at 8 kg/s bypasses the
60-iteration flow search, but that direct saving explains only a small part
of the July speedup. It changes the thermal operating point enough that the
joint storage residual closes on its first evaluation. In January this
alternative increases pellet heat from 2.990 to 6.379 MWh and starts both
boilers instead of only the lead. It eliminates PTES discharge in that test.
The model has no hydraulic pump curve or electrical pump consumption, so this
comparison cannot establish an energy-optimal real pump setting.

**Solar flow limits.** With equal minimum/maximum limits the flow-admission
search is largely bypassed. Admission and yield change: unmet heat rises by
33.14 kWh and PTES charging falls by 0.486 MWh. Buffer-charge transitions rise
from 2 to 88. This is a different control policy, not an equivalent numerical
optimization.

**Coupling interval.** A separate 37.5 s refinement takes 10.999 s, yields
97.18 kWh unmet heat and 7.260 MWh PTES charging. Against that reference, the
maximum layer-temperature differences over shared accepted endpoints are:

| Interval | Buffer maximum difference (K) | PTES maximum difference (K) | Direct/buffer-discharge transitions |
| --- | ---: | ---: | ---: |
| 37.5 s | reference | reference | 42 |
| 75 s | 0.0651 | 0.000385 | 22 |
| 150 s | 0.1554 | 0.001604 | 14 |
| 300 s | 0.2671 | 0.002520 | 8 |

Endpoint comparison uses the fine trajectory at the coarser native times;
these grids coincide exactly. Aggregate energy and PTES temperatures are
comparatively insensitive on this day, but switching counts depend strongly
on the interval. Larger steps are candidates for coarse energy studies after
more seasonal/threshold checks; they do not establish resolved controller
cycling. The 37.5 s run is a refinement reference, not an exact solution.

The external TES adapter returns no LTE error estimate to PathSim. Loosening
PathSim's absolute/relative tolerances cannot be expected to accelerate these
already unrejected fixed-interval runs. Changing the coupling interval directly
changes held controller observations and the physical exchange approximation.

**Pellet hysteresis.** The tested wider thresholds are 20 kW restart,
30 kW stage-on and 40 kW stage-off, versus 5/10/20 kW. January results are
unchanged; July has no boiler starts, so its hysteresis is inactive. On April
10, both alternatives have one lead start, but the wider hysteresis delays
admission: unmet heat increases from 13.96 to 102.61 kWh and time below the
supply setpoint from 0.167 to 1.167 h. Execution is 1.285 versus 1.232 s.
These windows provide no evidence that wider pellet hysteresis improves speed.
They do not assess long-run anti-cycling benefits under other demand patterns.

## Optimization priorities with unchanged intended physics

1. **Reduce repeated global residual work.** This is the largest structural
   opportunity in solar-active operation. Investigate active-outlet reduction,
   Jacobian sparsity/analytic sensitivities and reuse of a valid Jacobian or
   initial guess. Avoid advancing the entire PTES and buffer for every
   perturbation when only one dependency changed. Current July copying plus
   advancement alone costs 2.416 s, about 41% of diagnostic execution; cutting
   those evaluations also avoids boundary/solar work. No speedup is established
   until a prototype passes solar admission, discharge-limit, rejected-trial,
   reset and energy/trajectory regressions.
2. **Improve bounded solar solves.** There are fixed 40-iteration flow searches
   and 45-iteration direct/storage split searches nested under repeated routing
   evaluations. Investigate safeguarded interpolation/secant solves, analytic
   collector relations and convergence criteria tied to required temperature,
   power and enthalpy accuracy. Avoid repeatedly constructing immutable pipe
   objects. The measured enclosing operating-point cost is 1.616 s, 27.6% of
   July execution; halving this category alone would save at most about 14%.
   Keep startup margins, maximum-temperature admission and energy gates intact.
3. **Introduce an audited trial-clone contract.** Full `deepcopy` of both
   external models costs 1.199 s in July. Share only proven immutable geometry
   and design arrays; isolate mutable external caches, water/soil state and
   aliases between configuration and loss models. Halving copying alone would
   save at most about 10% of this diagnostic execution. A shallow copy is not
   an acceptable replacement for transactional rollback.
4. **Finish bulk publication for the new buffer suffix.** The original bulk
   PTES publication and bundled recorder connection remain. The new stratified
   buffer suffix adds a scalar loop over 27 channels at every graph update:
   156,222 scalar reads plus writes on the July day. A worker-only prototype
   replaces this loop with public `to_array()` and slice assignment, preserving
   the original prefix update. January takes 1.196 versus 1.241 s (−3.6%);
   July takes 5.508 versus 5.682 s (−3.1%). The paired ranges do not overlap,
   and native CSVs match the reference exactly. Promote only
   with explicit reset and forced-rejection coverage for this new suffix.
5. **Memoize the pure network operating-flow calculation.** A bounded
   worker-only cache includes the immutable station parameters, setpoint,
   cp, demand and both flow limits. In January it reduces 1,152 flow solves to
   19 misses and 1,133 hits. Simulation falls from 1.217 to 1.169 s, about 4%,
   with byte-identical native CSVs. July reduces 7,008 calls to four misses,
   but its measured 5.561 to 5.460 s difference has overlapping ranges and
   does not establish a robust overall speedup. The cold-season benefit is
   modest and lower-risk than changing pump settings.
6. **Address export/memory for long studies.** The July week writes about
   39.9 MB of CSVs. At 75 s there are 420,480 accepted intervals per 365-day
   year; 240 float64 channels alone represent about 0.807 GB, before scope
   object overhead, `read()` materialization and unit-conversion arrays.
   Investigate chunked native recording/export and an optional binary result
   format while retaining actual accepted times, all required channels,
   portable units and metadata. No process-wide peak memory was measured.

The prototype optimizations are confined to benchmark worker processes.
No production numerical optimization or permanent parameter change was made.
The production change fixes a profiling crash: two stratified stores previously
produced the diagnostic identity `shared`, followed by an invalid lookup of
that name as a plant component. The fallback now reports the adapter class and
is covered by a synthetic plain/profile CSV-equivalence regression.

## Reproduction

```bash
uv run --locked python scripts/benchmark_simulation.py \
  tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --output results/profile-repeat --repeats 3

uv run --locked python scripts/benchmark_routing_costs.py \
  tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --output results/july-repeat --start-day 181 --days 1 --repeats 3 \
  --variants current mixed-buffer fixed-network fixed-solar dt150 dt300 \
  wide-hysteresis warm-ptes

uv run --locked python scripts/benchmark_routing_costs.py \
  tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --output results/winter-prototypes --start-day 0 --days 1 --repeats 3 \
  --variants current cached-flow bulk-buffer

uv run --locked python scripts/benchmark_routing_costs.py \
  results/july-repeat/current/scenario.yaml --worker --detailed \
  --output results/july-detailed-repeat
```

Install the existing `tes-1d` and `profiling` extras if absent. Outputs must be
new directories. Raw worker files retain effective configuration, dependency
versions, source and CSV hashes. `window.json` records original input hashes,
source day offset and initialization policy. Run comparisons serially and
avoid concurrent tests or other heavy jobs.

No complete annual run was measured. Multiplying one winter or summer day by
365 is not an annual prediction: the measured July week is already noticeably
cheaper than seven repetitions of its first day. Late-season stratification,
admission thresholds, long-run controller cycling and export memory remain
relevant follow-up conditions for validating a chosen optimization.

Validation after the experiments: `uv run --locked ruff check .` and
`uv run --locked ruff format --check .` pass; `uv run --locked pytest` reports
764 passed. The synthetic thermal-loop YAML validates successfully. The suite
emits three expected plotting downsampling warnings. The full suite ran after
all benchmarks. A 3.1 s diagnostic regression overlapped the tail of the first
winter CLI batch; parameter alternatives, historical comparisons and prototype
measurements ran serially without concurrent tests.
