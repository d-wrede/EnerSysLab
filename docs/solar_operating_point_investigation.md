# Reusable solar operation and local control — Task D

This investigation adds an isolated, receiver-independent prototype in
[`solar_operating_point.py`](../src/enersyslab/solar_operating_point.py).
Production routing and TES coupling remain unchanged. The validated findings
below apply to the synthetic fixtures; the integration proposals are not new
production configuration or runtime capabilities.

## Existing evidence and responsibility boundaries

Reviewed: [architecture](architecture.md), the
[production performance investigation](performance_2026-12-09.md),
[Task 1 quick wins](performance_quickwins.md),
[thermal junctions](thermal_junctions.md), and
[TES coupling investigation](tes_coupling_investigation.md), together with
`models`, `solar`, `solar_routing`, `pipes`, `junctions`, controller configuration
and the solar regression tests. The initial working tree was clean at
`284e6f9`; the separate branch is `investigate/solar-operating-point`.
Subsequently appearing C1 files are separate work and are not dependencies.
No existing investigation matrix or annual Tempelhof simulation was repeated.

| Responsibility | Existing implementation / prototype boundary |
| --- | --- |
| Collector physics | `models.collector_outlet`, wrapped by `NativeCollector`; existing linear and analytical quadratic heating models, including IAM. No receiver choice. |
| Pipes | Existing `ThermalPipe.evaluate`; optional return pipe before the collector and supply pipe after it. Signed losses, no inventory or pressure solve. |
| Mixing and splitting | Existing `ThermalJunction`; prescribed compatible-medium flows. The operating-point calculation needs one already mixed return, not branch names. |
| Local control | `LocalSolarController`: permission, delivery setpoint, startup/shutdown temperature reserves and permissible pump-flow bounds. |
| Supervisor | Receiver choice, priorities, requested/acceptable power, available return and permissions. An executable fixed-priority example demonstrates this boundary. |
| Numerical methods | SciPy `brentq`, `bisect` and `minimize_scalar`, applied to frozen physical inputs. No routing predicate in a generic root solver. |
| Coupling and scheduling | Existing integration layer / PathSim. No domain scheduler, TES algorithm or alternative component registry. |

The quadratic collector outlet equation was already analytical; this task does
not replace it with an iterative temperature solver. Pipe attenuation introduces
an exponential dependence on reciprocal mass flow. Task 1's Brent improvement
and the limited whole-simulation benefit of bisection early termination remain
the production performance reference. Solver accuracy also affects the outer
coupling; scalar speed alone is insufficient evidence for migration.

## Implemented contracts

All prototype quantities are SI. Immutable dataclasses separate:

- `NativeCollector`: a defensive immutable snapshot of the existing validated
  parameter mapping. The caller validates through existing `SolarParameters`
  or `QuadraticSolarParameters` at the configuration boundary. This wrapper
  neither imports configuration machinery nor changes its validation rules.
- `CollectorModel`: prescribed-flow `evaluate(irradiance, inlet_k, ambient_k,
  mass_flow, cp) -> (outlet_k, useful_power_w)`. Implementations must be pure,
  deterministic, heating-only, finite and consistent with `m*cp*(Tout-Tin)`;
  responses violating that contract are rejected.
- `SolarCircuit`: collector and optional existing pipe models, no plant IDs.
- `OperatingInputs`: irradiance, ambient, available return, required delivered
  temperature, positive minimum/maximum flow, collector outlet limit and cp.
  The irradiance object can retain the existing `PlaneIrradiance` beam/IAM data.
- `SolverOptions`: flow tolerances, a feasible-side temperature reserve,
  search resolution and iteration budget; separate from physical parameters.
- `OperatingPoint`: selected flow, collector inlet/outlet and delivered
  temperatures, actual collector/delivered power, separate signed pipe losses,
  curtailed potential power, feasibility, active limit and diagnostics.
- `LocalControllerConfig`, `ControllerState`, `SolarDecision`: immutable
  configuration, committed hysteresis memory, and a candidate action/state.

A stopped/infeasible result has zero transported power and flow, with absent
stream temperatures (`None`), rather than fabricating a stagnation temperature.
Actual and potential collector heat remain distinct. The maximum collector
outlet temperature causes ideal source curtailment: it is not an unaccounted
heat sink. If the collector inlet already exceeds that maximum, the prototype
rejects the point instead of inventing active collector cooling. Positive
collector power and positive delivery power are both required; pipe-only
ambient heat harvesting is deliberately not a solar operating mode.

`feasible` means the returned point passes strict temperature admission,
positive useful heat, outlet limit and flow bounds. It does not certify
exhaustive global search. `root_converged` describes SciPy's scalar termination,
not physical feasibility or temperature-residual equality at a discontinuity.
Diagnostics count actual collector and pipe calls, root iterations and fallback
attempts; a per-solve cache removes repeated physical evaluations at identical
flows. Optimizer work is included in model counts, separate from root iterations.
`feasible_regions` counts resolved sampled regions, not a proof of their total
number; the upper-bound fast path reports one discovered region without scanning.

## Analytical special cases and balances

Write `m` for mass flow, `c` for constant cp, `Tr` for the supplied return,
`Ti` for collector inlet, `To` for collector outlet, `Td` for delivered
supply and `U=L*k` for pipe conductance. Each pipe obeys

```text
Tpipe,out = Ta,pipe + (Tpipe,in - Ta,pipe) * exp(-U/(m*c))
Qpipe,loss = m*c*(Tpipe,in - Tpipe,out)
Qcollector = m*c*(To-Ti)
Qdelivered = m*c*(Td-Tr)
Qcollector - Qreturn,loss - Qsupply,loss = Qdelivered
```

Loss is signed; surroundings may heat a colder return. The tests independently
check each enthalpy relationship and the total balance. Pipes with zero length
or loss coefficient are analytically lossless; either pipe may also be absent.

Without losses, `Ti=Tr` and `Td=To`. The legacy inlet-based linear collector
has flow-independent available heat

```text
Q = A * max(0, eta*G - a1*(Tr-Ta))
m_target = Q / (c*(Trequired-Tr))
```

For the native mean-fluid quadratic collector, prescribe `To=Trequired` and
substitute the known arithmetic mean into its already analytical heating law:

```text
delta_target = (Tr+Trequired)/2 - Ta
Q_target = A * max(0, eta0*G - a1*delta_target - a2*delta_target^2)
m_target = Q_target / (c*(Trequired-Tr))
```

These are exact flow inversions, not low-loss approximations. The implemented
fast path requires positive required lift, nonnegative inlet-to-ambient lift,
no pipe loss, a native model and a requirement below the outlet cap. The
quadratic expression also applies to the `a2=0` special case. Beam IAM can be
included using the native effective irradiance, but this prototype deliberately
retains native evaluation plus bounded numerical search when `iam_b0` is set,
avoiding another IAM implementation. Subambient quadratic branches also retain
search because the native zero-yield bypass can be discontinuous.

First try maximum flow. If it is feasible, the objective is already achieved.
Otherwise calculate `m_target`, admit it only inside the permitted interval,
and verify the actual native model. A single `nextafter` toward the minimum
flow handles roundoff; failed admission remains infeasible. These closed-form
branches use no temperature reserve and no scalar solver. Native zero irradiance
returns off after the initial physical evaluation.

Another analytical branch explains low-flow non-monotonicity. Where the source
is clipped at `Tmax`, with `Ta,pipe < Trequired < Tmax`, the supply pipe requires

```text
m >= U / (c * log((Tmax-Ta,pipe)/(Trequired-Ta,pipe)))
```

This is a *minimum* flow for sufficiently hot delivery, whereas the collector
usually imposes an upper feasible flow. It is not a complete operating-point
solution: the clipping assumption and return-pipe/collector balance must also
hold. This branch is derived here, not registered as another solver fast path.

## Bounded numerical search and limitations

When no analytical fast path applies, combine 65 logarithmic and 65 uniform
flow nodes, sharing endpoints. Evaluate the physical circuit, refine detected
local temperature maxima with SciPy's bounded scalar minimizer, and identify
all sampled feasible regions. Select the rightmost feasible sample and the
next higher infeasible sample. Solve only the delivered-temperature residual
on that bracket with Brent. Default settings are:

| Setting | Default | Meaning |
| --- | ---: | --- |
| Absolute flow tolerance | `1e-13 kg/s` | Root localization, compatible with the existing piped Brent path. |
| Relative flow tolerance | `1e-12` | Scale-dependent localization, above SciPy's numerical minimum. |
| Temperature reserve | `1e-10 K` | Solve slightly above admission to retain feasible-side rounding. |
| Root/peak iteration budget | 100 | Bounded numerical work per SciPy invocation. |
| Nodes per grid | 65 | Explicit resolution, not a physical tolerance. |

Check every returned candidate against all physical criteria, regardless of
root convergence. On a failed/physically rejected Brent result, try SciPy
bisection on the same frozen temperature residual. If neither supplies a
feasible converged candidate, return the previously checked highest feasible
sample, explicitly labeled `sampled_feasible_fallback`. A positive residual
at a jump is not misreported as temperature equality. No custom generic
root-finding algorithm was introduced. A discontinuity caused by another
physical constraint may have no temperature sign bracket; the checked sample
fallback is then intentionally conservative, not an exact boundary solution.

These absolute/relative tolerances control flow, not circuit energy error.
There is no universal conversion from a flow tolerance to watts near a steep
pipe curve or switch. Retain the independent temperature admission and existing
outer conservation gates. The suggested defaults preserve production-scale
scalar accuracy in the synthetic tests; they are not permission to relax the
`1e-10 K` outer coupling default or the production energy tolerances.

**Search limitation:** finite sampling plus local minimization cannot guarantee
detection of arbitrary narrow/discontinuous hidden islands. No global
monotonicity or continuity is assumed or certified. `no_resolved_feasible_flow`
means none was found at this resolution; it is not a mathematical infeasibility
proof. Increase resolution and compare results for unfamiliar model branches;
production integration needs a model-specific feasible-interval guarantee or a
reviewed resolution/error policy. Detected maxima help narrow smooth peaks but
do not establish global optimality. Multiple sampled islands are supported;
the rightmost is selected deterministically.

## Validated physical and numerical findings

The regression matrix compares the existing production piped calculation
against the prototype for linear/quadratic collectors, three irradiance levels,
three ambient/return combinations (including subambient inlet), and three pipe
length/conductance combinations. Additional tests cover absent/single pipes,
collector area scales 0.1/1/10, IAM, positive and negative pipe losses, minimum
and fixed maximum flow, maximum-temperature curtailment, exact startup/shutdown
thresholds, infeasibility, changed receiver setpoints and permission, immutable
configuration snapshots, reset, discarded trials and repeated identical trials.
Library-failure and iteration-exhaustion tests exercise both fallback paths.

Where production returns a feasible point, comparisons require flow agreement
within `2e-8 kg/s` and delivery power within `0.005 W`; these are regression
comparison tolerances, not revised operating limits. Admission itself is strict.
Collector and pipe energy identities are independently checked to `1e-8 W`
absolute tolerance plus `1e-12` relative tolerance. Analytical tests substitute
the selected flow back into the existing physical model.

A real native-physics counterexample uses 100 m², eta0=0.8,
a1=3 W/(m² K), a2=0.01 W/(m² K²), G=800 W/m², ambient=293 K,
return=313 K, two 200 m pipes at 2 W/(m K), pipe ambient=293 K,
allowed flow 0.01–2 kg/s, collector limit=373 K and requirement=333 K.
Delivered temperatures at the endpoints are approximately 293.006 K and
317.647 K; both fail. Around 0.2 kg/s delivery reaches 337.458 K.
The prototype selects approximately **0.322611 kg/s**, delivering
**26.9703 kW** at 333 K. Both historical and Task 1 production calculations
return off because their endpoint test misses this interior region. This is a
potential correctness improvement, not a root-accuracy regression. Production
behavior is intentionally unchanged.

Two separated feasible islands are also tested with a manufactured heating
curve: peaks centered at 0.4 and 1.5 kg/s, both 40 K, with squared curvature
1000 K/(kg/s)². The selected highest feasible flow is 1.6 kg/s for a 30 K lift.
This verifies search policy, **not** the existence of multiple islands in the
native collector/pipe model. No general physical multiple-island claim is made.
A separate manufactured discontinuity verifies that converged root localization
can have a substantial positive temperature residual while still being feasible.

## Transactional local control and supervisory separation

`decide(circuit, observation, committed_state, permitted=...)` returns a
`SolarDecision` without mutating any supplied value. Add the configured startup
reserve (default 2 K) to the external delivery requirement when stopped; add
the shutdown reserve (default 0 K) when running. The solver enforces the pump
bounds in either case. Off permission produces an off candidate immediately.
Thus hysteresis never admits supply below the external minimum temperature.
There are no dwell timers, pump inertia, warmup inventory or wall clock.

```python
trial = controller.decide(circuit, observation, committed_state)
# Algebraic iteration or rejected interval: drop trial; state is unchanged.
# Accepted interval: caller atomically accepts physical and controller state.
committed_state = trial.next_state
# Reset/replay:
committed_state = ControllerState(running=False)
```

Acceptance is deliberately caller-owned. A decision is valid for exactly the
observation, setpoints and committed state from which it was computed. The
future adapter must associate those with the accepted physical trial and reject
stale decisions; this prototype does not implement a transaction manager.

The current `route_piped_field` combines several responsibilities: computing the
native collector point is local control; return mixing is hydraulics; receiver
temperature/capacity tests are receiver feasibility; direct-first/storage
fallback and curtailment are supervisory allocation; its branch-fraction search
and `route_combined_field`'s common-return reevaluation are numerical closure
of a topology-specific assembly. The branch admission predicate can jump, so
those searches must not be blindly replaced with a continuous temperature root.
The unpiped two-field active-area split and the piped shared-field split are
different physical assemblies, not interchangeable local controller policies.

The executable [receiver example](../examples/solar_controller/reference.py)
uses a small `ReceiverRequest` record containing name, available return,
required supply, requested and maximum acceptable power, allowed flow bounds
and permission. The supervisor tries requests in declared priority order;
it checks actual delivered capacity before accepting a candidate. The local
controller never sees receiver names or priority. A candidate that exceeds the
first receiver's capacity is discarded and the second can be selected using
the same committed state. This is a conservative fixed-priority demonstration,
not a power-tracking controller or dispatch optimizer. A power cap is not
silently enforced by dumping excess heat.

For multiple simultaneous receivers, the proposed supervisor/assembly contract
is a tuple of these receiver requirements plus a candidate allocation of
prescribed compatible-medium branch flows. Compose the existing
`ThermalJunction` for their actual mixed return, then supply that single return
and the common delivered-temperature requirement to local control. The
assembly independently verifies each receiver's power and admission constraint.
For incompatible media use existing exchanger semantics instead of fluid
mixing. Capacity over an interval is an energy/state constraint and must be
checked transactionally with the receiver. This extension is proposed, not
implemented as a universal routing system.

## Reproducible performance and coupled example

[`benchmark_solar_operating_point.py`](../scripts/benchmark_solar_operating_point.py)
records all repetitions, source/lock hashes, platform and Python/SciPy versions
in [portable measurements](solar_operating_point_measurements.json).
Historical production is the exact `piped_operating_point` extracted from
`091cb97`; Task 1's optimized implementation is already the current production
function at the start of this task, so those two labels are intentionally one
reference. Both historical and optimized functions are loaded into private
namespaces without changing production modules. No production hot path was
refactored for the benchmark.

Each case runs five repetitions of 200 calls in one warmed process. Timings
exclude imports, setup, JSON export and instrumentation. Separate single calls
count collector/pipe calls and root iterations (including historical bisection
loop entries); work counts do not measure wall time. This is a microbenchmark,
not five independent process runs or an annual speed prediction. Background
load and interpreter specialization affect small timings. For the unpiped
cases an additional comparison uses the actual production
`field_operating_point`, which already has its own linear analytical fast path;
the zero-length piped reference alone would overstate the new advantage.

| Case | Historical piped (µs) | Task 1 piped (µs) | Task 1 native unpiped (µs) | Reusable (µs) |
| --- | ---: | ---: | ---: | ---: |
| Piped root | 96.41 | 52.34 | — | 1298.13 |
| Interior recovery | 7.19 | 5.81 | — | 1262.65 |
| Dark | 5.63 | 3.98 | — | 5.22 |
| Maximum flow | 4.65 | 3.20 | — | 6.21 |
| No pipes, quadratic | 94.32 | 49.14 | 39.01 | 8.39 |
| No pipes, linear | 76.06 | 41.82 | 2.61 | 7.57 |

Work for the ordinary piped root is 43 collector/86 pipe calls and 40
bisections in historical production, 16/34 calls and 11 Brent iterations in
Task 1, and 165/330 calls and five Brent iterations in the reusable search.
The extra model work is interval discovery and peak refinement, not root
iterations. The interior-recovery case takes 162/324 calls and four root
iterations; references use only 2/4 calls because they incorrectly return off.
No measured candidate violates temperature, flow or positive-power admission;
no fallback is needed in these normal benchmark cases. Fallbacks are exercised
separately by the automated forced-failure and iteration-budget tests.

The prototype therefore is **not a piped-production performance replacement**:
its general interval search is materially slower. The quadratic lossless
inversion reduces work to two collector evaluations and zero pipe/root calls;
the legacy linear calculation needs three collector evaluations, including
its native power lookup. Actual existing unpiped linear production already has
a very cheap analytical solution and is faster than the structured prototype.
Reporting only comparisons against the zero-length piped reference would hide
that fact. Fast upper-bound and dark cases avoid interval discovery, but object
construction, checks and structured diagnostics have measurable overhead.

The [coupled interval example](../examples/solar_controller/coupled_interval.py)
closes a single synthetic 60 s charging interval around a lossless 2 m³ mixed
tank using SciPy Brent. With held power the mean tank return is exactly
`(Tinitial+Tfinal)/2`; this is explicitly an **interval mean**, not an endpoint
observation. Collector and both pipes use the common physical return for that
trial. The inventory, independently calculated stream exchange and commanded
power integral are checked separately without a balancing correction.

All three methods give the same final temperature, approximately
313.521770625 K. Historical production takes four outer residual calls;
Task 1 and the reusable method each take five. Closure is within `6e-14 K`,
interface-energy residual is zero, and inventory residual is below `2e-7 J`.
This illustrates that local solver changes can alter outer work even when
states and conservation agree. It is not a TES benchmark, a production active-set
validation or a claim that one method improves general coupled convergence.

Recommended methods: retain the existing production path; use the exact
lossless native inversion where its assumptions hold; use Brent on a validated
continuous frozen temperature bracket and SciPy bisection/checked-sample
fallback when necessary. Resolve feasible intervals explicitly before claiming
the highest flow. A faster native-piped path requires a reviewed model-specific
shape/interval analysis; replacing this search with an endpoint-only assumption
would reintroduce the demonstrated missed region. Do not select outer coupling
tolerances based only on these microbenchmarks.

## Proposed configuration and future adapter (not implemented)

Reuse existing model registration and validated component parameters for
`simple_collector`, `quadratic_collector`, `stationary_thermal_pipe` and pump
flow bounds. A builder can construct `NativeCollector` from an already
validated parameter mapping and `SolarCircuit` from existing component IDs.
Keep design/topology in plant YAML, local hysteresis in controls, receiver
requirements/permissions in supervisor outputs, exogenous weather and initial
state in scenario data, and scalar numerical settings separate from controls.
The following controls fragment is illustrative future syntax and is **not
accepted by the current production schema**:

```yaml
schema_version: '0.2'
local_solar:                          # proposed controls section
  collector: field                    # existing plant component ID
  pump: field_pump
  supply_pipe: field_supply
  return_pipe: field_return
  startup_reserve_k: 2.0
  shutdown_reserve_k: 0.0
# Flow bounds remain pump design/operating limits in the existing plant.
# Runtime supervisor input, not a local collector's permanent receiver:
receiver_requirement:
  required_supply_temperature_deg_c: 70
  available_return_temperature_deg_c: 40
  requested_heat_power_kw: 50
  maximum_acceptable_power_kw: 60
  permitted: true
# Independent numerical configuration:
solar_operating_point_solver:
  flow_absolute_tolerance_kg_per_s: 1.0e-13
  flow_relative_tolerance: 1.0e-12
  temperature_reserve_k: 1.0e-10
  scan_points: 65
```

Use the existing versioned-contract unit conversion once at the boundary,
retaining K and W in domain inputs. Receiver IDs are supervisor metadata;
physical connections keep registered component/port IDs and medium validation.
No new connection/registry framework is necessary. A supervisor's requested
power is not a physical supply guarantee. Enforcing a lower power cap needs
explicit source curtailment or a revised physical flow decision followed by
full revalidation, rather than silently truncating delivered heat.

A future thin PathSim adapter should:

1. Translate validated configuration and explicitly typed signals to these
   immutable domain inputs. Record whether a return signal is instantaneous or
   the interval-mean exchange boundary; include timestamp/validity metadata in
   integration records, not inferred thermal state.
2. Evaluate memoryless collector/pipe operation during algebraic trials, using
   the committed controller state throughout the trial. A future sampled event
   computes a candidate controller command; the adapter owns its observation
   epoch and prevents stale decisions from being committed.
3. Accept physical state, controller candidate and energy integrals atomically
   through PathSim's accepted-step/event lifecycle. On rejection restore the
   previous state; on reset initialize `ControllerState` explicitly. Do not add
   a second event scheduler, dummy ODE or mutable state inside `solve`.
4. Delegate prescribed branch flow mixing to `ThermalJunction` and retain
   dedicated exchanger semantics for different media. Close the actual assembly
   and interval exchanges using its established coupling contract. Publish
   accepted actual time/dt, validity of stopped temperatures, actual flow,
   delivered heat and diagnostic work separately from integrated energy.

This proposal is independent of unfinished C1 block/graph decisions.

## Migration and remaining work

A staged migration from `solar_routing.py` should first add an optional local
calculation adapter behind the existing assembly, preserving all named public
channels and supervisor priorities. Validate ordinary branches against the
current reference and explicitly review the interior-feasibility correction
and heating-only overtemperature behavior. Next extract receiver requirements
and return mixing from assembly decisions, composing the existing junctions
only where the same physical fluid mixes. Retain topology-specific branch
closure outside the local solver. Only then connect a validated modular builder
and controller acceptance lifecycle. Keep the existing routing default until
configuration-driven runtime and seasonal/active-set regressions justify a
production change.

Open work includes native-piped interval guarantees and faster interval
discovery, physical validation of subambient/discontinuous branches, a reviewed
receiver power-curtailment interface, plant-medium compatibility at the builder,
and full event/rejection integration with future modular PathSim execution.
The prototype has no source thermal inertia, pump dynamics, pressure network,
transport delay, complete dispatch optimizer or real-time quality/staleness
policy. These limitations are architectural extensions, not silently modeled
capabilities.

## Reproduction and verification

Run from the repository root with the locked environment:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run --locked python \
  examples/solar_controller/reference.py
UV_CACHE_DIR=/tmp/uv-cache uv run --locked python \
  examples/solar_controller/coupled_interval.py
UV_CACHE_DIR=/tmp/uv-cache uv run --locked python \
  scripts/benchmark_solar_operating_point.py \
  --output results/solar-operating-point-repeat.json --repeats 5 --calls 200
UV_CACHE_DIR=/tmp/uv-cache uv run --locked pytest \
  tests/test_solar_operating_point.py
UV_CACHE_DIR=/tmp/uv-cache uv run --locked ruff check .
UV_CACHE_DIR=/tmp/uv-cache uv run --locked ruff format --check .
UV_CACHE_DIR=/tmp/uv-cache MPLCONFIGDIR=/tmp/enersyslab-mpl uv run --locked pytest
UV_CACHE_DIR=/tmp/uv-cache uv run --locked enersyslab validate \
  examples/thermal_loop/scenarios/synthetic.yaml
UV_CACHE_DIR=/tmp/uv-cache MPLCONFIGDIR=/tmp/enersyslab-mpl uv run --locked \
  enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml \
  --output /tmp/enersyslab-solar-task-d-loop
```

Only synthetic inputs are used. No dependencies or lockfile were changed.

Final verification in the shared working tree: **98 new solar tests pass**;
`uv run --locked pytest` reports **988 passed**, including the independently
added C1 tests. Three warnings are the existing plot-downsampling warnings.
Both `ruff check .` and `ruff format --check .` pass (135 Python files at the
final formatting check), and `git diff --check` passes. The synthetic thermal
loop validates and runs through its YAML entry point with all balance checks
passing. Both solar examples execute successfully. All benchmark source and
lock hashes match the final measured files; all 20 measurement rows report
zero feasibility violations. Temporary Ruff failures while separate C1 files
were being edited were resolved in that work; no C1 files were changed here.
