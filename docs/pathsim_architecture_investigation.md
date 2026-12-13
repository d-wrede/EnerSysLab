# C1: Native PathSim lifecycle and conservative coupling proof

Date: 2026-12-13. Source baseline: `284e6f982ed97f87b38e6292796995fcee4f1e9b`.
Branch: `investigate/modular-pathsim`; isolated worktree: `/tmp/enersyslab-c1`.

The numerical foundation is feasible: PathSim owns native state integration,
instantaneous algebraic resolution, scheduling and step acceptance. External
TES-1D communication intervals require a thin transactional coordination block.
An instantaneous loop and an interval-response consistency problem have different
semantics. Native loop convergence also has substantial computational cost in
this fixture. Conservative coarse intervals can still have large temporal error.

**Assessment: conditional GO for one bounded configuration-driven prototype;
NO-GO for production migration or an unrestricted modular runtime.** The next
phase must satisfy the explicit gates below. This investigation changes no
production model registration, controller, YAML schema, routing, reporting,
plotting or replay code. Newton remains the production reference.

## Evidence and scope

Reviewed the architecture, junction implementation/reference and investigation,
TES coupling investigation/measurements, quick-win findings, existing adapters,
and native LTE/event rollback regressions. The initial working tree was clean.
A concurrent solar investigation subsequently changed the shared checkout's
branch. Only C1's newly created files were moved, with verified identical hashes,
to the isolated worktree; the solar work and its architecture additions were
left in the original checkout. This worktree starts from the stated baseline.

The three [executable examples](../examples/pathsim_native/README.md),
[30 lifecycle/coupling tests](../tests/test_pathsim_architecture.py), and
[serial measurement runner](../scripts/investigate_pathsim_architecture.py)
use small synthetic fixtures. The existing extensive TES/junction benchmark
matrix was not repeated. The [measurements](pathsim_architecture_measurements.json)
archive versions, baseline revision, source and lock hashes, all installed
PathSim/TES Python source hashes, three timings per case, accepted times/dt,
trajectories, switches, interface residuals and numerical work.

Verified installation: PathSim 0.32.1, TES-1D 2.1.0 at locked Git revision
`870aaf25273b488cbe8723ef658f590373b6d3d8`, NumPy 2.5.5, SciPy 1.18.1.
Claims below refer to the inspected installed source hashes, not every release
or locally modified installation bearing those version strings.

## Verified PathSim execution lifecycle

Inspected `simulation.py`, `blocks/_block.py`, `blocks/ode.py`,
`events/schedule.py`, graph construction, connection boosting and solver stages.
The executable probes use native RKBS32 and ESDIRK32 and observe decisions
without replacing the scheduler or acceptance logic.

| Operation | Exact relevant semantics at this pin | External-model rule |
| --- | --- | --- |
| `buffer(dt)` | Called before each attempted interval for dynamic blocks with engines. Base implementation buffers engine state/history. Events separately buffer their beginning time/value. | Clear obsolete candidates; freeze interval inputs. Never advance committed physical state. |
| `update(t)` | Evaluates outputs and transfers connections in DAG order; may run many times in native loops, implicit solves, initialization, endpoint/event handling and after rollback. First explicit stages may reuse a still-valid previous evaluation. | Pure instantaneous observations or publication of an already private endpoint candidate. No advancement or commit. |
| `solve(t, dt)` | During each implicit stage, `_solve` repeatedly calls `_update` then each dynamic block's `solve` until its residual meets `tolerance_fpi`; base `Block.solve` returns zero. Native ODE delegates its RHS/Jacobian to the engine. | Not a communication-interval acceptance callback. This prototype inherits the no-op; interval trials are outside this implicit state solve. |
| `step(t, dt)` | Called on each dynamic block at every integration stage, following stage evaluation/implicit solving. Returns success, LTE error and step scale. This is not a once-per-accepted-step hook. | First call evaluates private whole-interval trials from committed state; later stages reuse the private converged candidate. No commit. |
| `sample(t, dt)` | Called for all active blocks after successful stage/error/event checks, before simulation time is incremented. Also called initially before any interval. Sampling that can change outputs invalidates cached evaluation. | Initial sample is a no-op; later accepted samples commit. Recorder explicitly stores initial dt=0. |
| `revert()` | On adaptive LTE/implicit-solve failure or unresolved event crossing, global engine and dynamic blocks revert, then outputs are reevaluated at the old time. Arbitrary custom Python fields are not automatically restored. | Explicitly discard candidates; committed model, numerical caches, controller state and energy integrals must still be unchanged. |

`initial_value` opts a custom block into engine construction and dynamic
buffer/step/revert dispatch. The external block's dummy scalar engine does not
integrate TES state, advance its clock, or provide an external error estimate.
Physical/numerical TES state belongs to TES-1D and private candidate object graphs.

Direct feedthrough is declared by block algebraic path length (`__len__`):
ordinary memoryless blocks return one; ODE/held controller/interval blocks return
zero. Dynamic feedback through a native ODE therefore does not form an algebraic
loop. The two memoryless header circuits do form one, as asserted by tests.

Graph construction identifies loop-closing connections. `_loops` repeatedly
updates the broken-loop graph and uses a separate built-in Anderson connection
booster on each closing connection. Convergence checks connection residuals,
not `update` return values or physical balances. It raises a hard `RuntimeError`
on iteration exhaustion; it is not automatically a smaller-interval retry.
The configured limit is exclusive in the loop's iteration range. The fixture
needs a 1000 limit: a 100 limit failed initialization at approximately 1.6e-6
connection error, above the requested 1e-10 tolerance. Headers seed positive
300 K numerical guesses after reset/graph assembly, which otherwise clears input
registers; initialization is not a reason to admit 0 K into the physical model.

Schedules predict the next known event and adaptive execution approaches
unresolved crossings by rejection/rescaling. Event actions at reached endpoints
precede accepted sampling. Tests hit every 10 s controller tick and every 30 s
mode boundary. Fixed-step execution instead resolves crossed events at an
interpolated event time and can overshoot the requested end time; it does not
establish held-boundary interval alignment. The examples explicitly select
adaptive RKBS32. ESDIRK32 probes verify implicit stage and rejection behavior.

**Why native loops cannot simply own external intervals:** `update(t)` has no
interval length, frozen beginning state, or acceptance decision. Feeding a TES
advance into that callback would also run it during initialization and rollback.
One could build an explicit adapter that injects that missing context and returns
private trials to a native loop; that would itself be an interval coordinator,
not a capability supplied by instantaneous loop detection. Here the smaller
prototype runs an existing SciPy root solver inside `step`. It introduces no
new numerical algorithm or scheduler. Solver success flags alone do not accept
a candidate: temperature and independent energy gates must close.

## Three executable examples

**A — native dynamic feedback.** Existing `MixedWaterTank`, `heated_outlet` and
`solar_pump_command` are composed as independent tank, prescribed-flow pump,
ideal heater, consumer and held controller blocks. A 10 litre tank initially at
333.15 K circulates 0.2 kg/s, receives either 20 kW or zero and supplies 8 kW.
The existing hysteresis function acts as a sampled thermostat every 10 s.
Native ODE states are temperature and integrated stream heat, using identical
RK stages. Scheduled controller transitions are staged and committed in accepted
`sample`; the ending interval retains its old command. A compact elimination of
the zero-capacity circuit gives the same final temperature and switches. Both
RKBS32 and ESDIRK32 are tested against that reference.

**B — native algebraic hydraulics.** Two independent flow commands own c and d;
storage connection flow is the residual q=c-d. Existing `ThermalJunction`
instances mix hot/cold headers. The heater's 12 K lift and the consumer's
return `303.15 + 0.5*(supply-303.15)` depend on their respective inlets, creating
a genuine memoryless loop. The 1 m³ mixed storage's only physical connection
pair reverses with q; native integration owns its temperature, stream/loss heat,
source/load heat and signed/absolute interface residual integrals. Modes change
at 30, 60, 90, 120 and 150 s: discharge, equal opposing flows, idle, charge only,
and simultaneous net charge again. Static tests also cover each mode directly.
Standstill headers publish a finite proxy with validity zero; transported
enthalpy is zero. There is no pressure solve or independently owned storage flow.
An independent compact linear solution checks the same physical equations.

**C — external TES-1D.** The tank is replaced by six-layer TES-1D storage, 1 m³,
2 m high, initially 333.15→303.15 K, upwind, conductivity 0.6 W/(m K), standard
buoyancy, constant properties and zero ambient loss. Coincident top/bottom point
connections are essential. External headers mix once; only net physical ports
enter TES. No gross circuit flows are subsequently mixed again internally.

- `explicit-single` solves instantaneous headers using committed withdrawal
  observations, verifies the explicit configuration and TES-required substep
  count equals one, then performs exactly one external advance per attempt.
  Actual response, per-circuit exchange and net energy are checked afterward.
- `iterative` evaluates complete private interval responses from the identical
  committed model/state for every residual. Existing SciPy `hybr` closes header
  means to 1e-10 K, then independent circuit/port gates accept the candidate.
  The 40/5 kg/s initial circuit pair forces real explicit internal substeps at
  30 s. A separate implicit TES case uses ordinary 3/1 kg/s initial flows.
  Unsupported explicit configurations raise; there is no automatic fallback.

The net-port substep and implicit candidates match the unchanged production
four-port Newton implementation to 1e-10 K in targeted one-interval regressions.
This comparison fixes the same physical conductivity and numerical settings;
TES defaults alone are not equivalent to the production adapter's parameters.
SciPy is used for a small established root API, not as a claim of superiority to
Newton. The prior findings about Anderson, fixed correction counts, distinct
nozzle mappings, substep partitions and controller active sets remain constraints.

## Minimal external-model contract and dependencies

The [contract](../src/enersyslab/experiments/interval_contract.py) is a limited
thermal two-connection prototype, not a universal port framework. Its
[implementation](../src/enersyslab/experiments/external_interval.py) is independent
of PathSim; the [coordinator](../src/enersyslab/experiments/interval_pathsim.py)
knows only contract observations/exchanges and injected assembly evaluations.

| Item | Implemented semantics |
| --- | --- |
| Immutable design | Frozen SI `Design`, separate from runtime state; constructed constant-property point-port fixture and numerical method. |
| Committed physical/numerical state | Complete TES model graph plus state, including caches and collaborators; generation/owner identity; cumulative accepted exchange/loss. |
| `observe()` | Instantaneous upper/lower layer K, no model advance or cache mutation. |
| Held boundary | Signed net mass flow and inlet K, fixed for the full attempted interval; time starts at committed external state. |
| `trial()` | Private deep copy of the complete model/state pair, preserving internal aliases without sharing mutable collaborators; no committed writes. |
| Candidate | Owner/generation, exact endpoint, held boundary/dt, private numerical result, endpoint layer observations and separate interval withdrawal means. |
| Exchange | Stable upper/lower signed mass kg and enthalpy J, plus loss J. Positive enters storage, h=cp*T_K. Zero-flow entries remain zero. TES's Celsius inventory reference cancels in balanced-mass differences. |
| Assembly evaluation | Topology-owned interface temperatures, independently calculated signed component powers and individual actual-port-minus-component power errors. Errors are gated and accumulated separately, even when their sum is zero. |
| Commit/discard | Accepted `sample` transfers candidate ownership; foreign, stale, already consumed or discarded candidates cannot commit. Rejection drops all pending data. Reset invalidates old candidates. |
| Capabilities | Explicit/implicit method, internal substepping and outlet semantics; explicitly no external LTE estimator or automatic strategy selection. Changed unsupported configuration fails closed. |
| Diagnostics | Advances, model/state copies and residual evaluations include failed work; accepted energy integrals, interface histories and external clock exclude it. |

`dt*m_dot*cp*T_mean` is valid here because flow and cp are constant within each
held interval. It is not a general replacement for integrated enthalpy with
variable flow/properties. The exchanged energy is what the external physical
model actually transported; there is no endpoint balance correction.

```mermaid
flowchart TD
  D[Immutable design] --> TES[TES-1D wrapper]
  C[Controllers and exogenous data] --> A[Plant assembly / flow ownership]
  J[Existing ThermalJunction and domain models] --> A
  A --> I[Thin interval coordinator]
  I --> K[Thermal interval contract]
  TES --> K
  I --> P[PathSim stages, events, rejection and acceptance]
  P --> N[Native ODE and memoryless blocks]
```

Arrows indicate code/data dependencies; neither TES nor domain/control functions
import the integration layer. The assembly callback in Example C owns circuit
characteristics and ordering. The TES wrapper contains no component names,
source/load policy, solar routing or knowledge of the complete topology.

```mermaid
sequenceDiagram
  PathSim->>Coordinator: buffer(dt)
  PathSim->>Coordinator: step(stage_time, dt)
  loop existing interval root solver, if selected
    Coordinator->>Assembly: evaluate interface guess
    Coordinator->>TES: private trial from committed state
    TES-->>Coordinator: candidate, means, mass/enthalpy
    Coordinator->>Assembly: check actual exchange against component claims
  end
  Note over Coordinator,TES: committed objects and accepted integrals unchanged
  alt native LTE/event rejection
    PathSim->>Coordinator: revert()
    Coordinator->>TES: discard candidate
  else accepted interval
    PathSim->>Coordinator: sample(endpoint, dt)
    Coordinator->>TES: commit candidate
  end
```

## Conservation and transactional evidence

Native integrals use the same stages as temperature. External integrals use
actual held-interval responses. Internal balance is
`delta_inventory - sum(port_enthalpy) + loss`; the independent net interface
balance compares physical net-port energy to claimed component energy. Individual
circuit discrepancies and their accumulated absolute values remain separate.
Acceptance uses `1e-3 J + 1e-8 * energy_scale`, with separate per-interface scales
per interval and accepted-throughput scale for final accumulated gates. Native
junctions retain their existing mass 1e-12 kg/s and enthalpy 1e-7 W gates.
Neither temperature closure nor internal TES conservation replaces these checks.

Tests verify repeated identical trials; complete committed model/state
fingerprints before/after discard; private model/cache/state ownership;
foreign/stale/discarded commit refusal; reset and identical repeated native traces;
zero external advances during ordinary algebraic updates; native state/energy
rollback; staged controller state unchanged on a real rejection; and simultaneous
rollback of two independent external instances. RKBS32 and ESDIRK32 stage traces
show buffer before trial work, no accepted sample on rejection, and revert then
reevaluation. An external candidate is reused through native implicit stages.
Actual decaying native ODEs force LTE rejection; no rejection result is fabricated.
Existing production event-rejection and transient-ground rollback regressions
remain part of the full suite. Separate failure tests reject unsupported explicit
substeps/implicit methods, nonconvergent native loops, inconsistent interface
power and equal/opposite circuit errors that cancel in the net balance.

## Measurements

Three serial unprofiled runs per variant, same process; medians exclude imports,
construction and JSON export, and include reset, diagnostics and conservation
work. These are tiny fixture costs, not annual-runtime forecasts. Counts below
are from the first repeat. Root evaluation counts are reported as evaluations;
SciPy `hybr` does not expose a directly comparable nonlinear iteration count.

| Fixture | Accepted intervals | Median s | Header/interval evaluations | Native loop iterations | TES advances / copies | Internal balance J |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A modular | 12 | 0.001847 | 79 | 0 | — | 5.7e-09 |
| A compact | 12 | 0.001117 | 79 | 0 | — | 6.81e-09 |
| B native loop | 59 | 0.743039 | 27756 | 13878 | — | -4.03e-09 |
| B compact | 59 | 0.013067 | 0 | 0 | — | 4.41e-07 |
| C explicit single | 150 | 0.109313 | 1242 | — | 150 / 150 | 7.82e-08 |
| C iterative, same grid | 150 | 0.302585 | 1242 | — | 1242 / 1242 | 7.82e-08 |
| C iterative, substeps 30 s | 5 | 0.014485 | 43 | — | 43 / 43 | 1.49e-08 |
| C iterative, substeps 15 s | 10 | 0.023508 | 86 | — | 86 / 86 | 5.22e-08 |
| C iterative, implicit 30 s | 5 | 0.009952 | 42 | — | 42 / 42 | -1.1e-07 |

A's final modular/compact temperature difference is zero. B's difference is
3.98e-13 K, with identical mode boundaries. B's signed interface integral is
-2.22e-6 J and accumulated absolute integral 3.57e-5 J; its maximum summed
junction mass residual is zero and summed enthalpy residual 9.51e-10 W. All
cases pass their independent conservation gates.

B costs approximately **57 times** its compact reference here. The native graph
executes 27,756 header evaluations and 13,878 loop iterations for 59 accepted
intervals. A memoryless graph can therefore be numerically correct while
introducing unnecessary cost. Temperature validity flags in B are diagnostics;
they are not fed back into a physical temperature loop. General-purpose native
connection acceleration needs further conditioning/partitioning work before a
large assembly can be recommended.

C's matched-grid explicit/iterative executions have identical final layer
profiles. Verified single-step coupling needs 150 advances/copies instead of
1242, with approximately 2.8 times lower median runtime. This is a validated
special case, not permission to predict outlets for substeps or implicit TES.
The 30 s explicit-substep case takes 12 accepted internal substeps over five
communication intervals; its 15 s counterpart takes 16 over ten intervals.
Across C cases, signed net interface residual magnitudes remain below 5.1e-8 J,
accumulated absolute net residuals below 6.9e-8 J, and each circuit's accumulated
absolute residual below 2.2e-8 J. Mass-integral residuals are zero. Copies count
complete model/state object graphs, not every internal temporary array. Total
trial work includes evaluations discarded by the root solver.

Despite those balances, 30 versus 15 s communication produces a **4.3673 K**
maximum final layer difference in the high-flow switching case. Changing held
boundary updates and internal partitions affects temporal accuracy. Two grids
are not a converged fine-time reference. Comparisons among C substep and
implicit runtime totals also use different flows and interval counts; they do
not rank TES integration methods or root solvers.

## Verified capabilities and remaining limits

PathSim can own native continuous state/energy integration, implicit stage
solves, graph evaluation, supported instantaneous loops, known-time events,
adaptive LTE/event rejection, accepted-step recording and deterministic reset.
External and native dynamic coupling can be separated from memoryless
hydraulics. Two independent external instances share PathSim time and rejection
while keeping complete model/state graphs private.

Domain adapters remain necessary for prescribed-flow ownership, thermal stream
orientation, junction validity at standstill, reversible physical boundaries,
external temperature units, private interval trials, interval-mean observations,
and independent per-interface energy accounting. These are physical/numerical
contracts, not replacements for PathSim scheduling.

Limits not established by this proof:

- Arbitrary external feedthrough, distributed diffusers, separated nozzles,
  variable cp, headspace, active exchangers, pressure hydraulics and multirate
  execution are outside the adapter's constructed capability set. Nozzle/header
  equivalence still requires the earlier topology and numerical assumptions.
- ESDIRK32 can run the held-interval external block, but stage-consistent mixed
  native/external dynamic feedback has not been established. Publishing an
  endpoint candidate is not an interpolated external trajectory or an LTE bound.
- Independent multiple stores are tested; a topology coupling several external
  stores needs one joint residual and acceptance transaction. Committing two
  individually conservative advances does not establish a conservative transfer.
- Native rejection does not serialize arbitrary custom Python fields or undo
  arbitrary event side effects. These fixtures stage controller changes and use
  one schedule per assembly. General multi-event rollback, active-set changes
  within an interval and exceptions halfway through multiple `sample` commits
  need an explicit no-fail commit contract and additional regression evidence.
- The full deepcopy policy is intentionally retained. No audited sharing or
  vendor snapshot/restore optimization was introduced. Restart portability and
  a public immutable TES-design/clone API remain open.
- Native loop iteration exhaustion aborts rather than providing a generic
  physical recovery policy. Noncontractive/discontinuous assemblies may have
  no root. A fixed number of corrections is not an acceptable fallback.
- The narrow two-connection contract is reusable for independent instances;
  it is not evidence that every external model fits this interface. A generic
  multiport compiler would be premature.

## Next implementation phase and go/no-go gates

Proceed only with a bounded, experimental configuration-driven prototype for
prescribed-flow thermal graphs and these validated storage capabilities. Keep
the Tempelhof runtime and Newton reference operational. Do not start a migration,
general compiler or automatic strategy selection from this result.

1. Specify reversible port orientation, independent flow ownership and medium
   compatibility in a deliberate configuration contract, using existing model
   identities and validation infrastructure. Validate all return paths and rank
   of prescribed mass constraints before constructing a PathSim graph.
2. Retain native ODE states and integration of their physical exchanges. Use
   native algebraic loops only with measured convergence and work bounds;
   establish a reviewed partition/conditioning approach for coupled memoryless
   circuits. The observed 57-fold overhead is a gate, not acceptable by default.
3. Keep the explicit-single strategy opt-in to a validated numerical/topology
   capability set. Keep iterative whole-interval coupling for substeps/implicit
   methods, and production Newton as reference. No new generic solver is needed.
4. Extend the contract with explicit interface identities, prevalidated no-fail
   joint commits and frozen discrete branches before supporting coupled stores
   or supervisory switching. Establish real rejection and replay tests for each
   new collaborator and event type; retain complete model isolation meanwhile.
5. Establish communication-time refinement tolerances for temperature and
   switching separately from signed/absolute conservation. The coarse 30 s
   high-flow example fails an accuracy approval despite closing all energy gates.

A general production configuration-driven runtime is **NO-GO until these gates
are met**. PathSim's essential scheduling/integration capabilities exist; the
identified thin interval adapter addresses the missing interval transaction
semantics. Expanding further in this task would add speculative architecture
without resolving the measured overhead and accuracy limits.

## Reproduction and validation

Use the commands in [the example README](../examples/pathsim_native/README.md).
`UV_CACHE_DIR=/tmp/enersyslab-uv` and `MPLCONFIGDIR=/tmp/enersyslab-mpl` were used
in the restricted environment. The isolated worktree has its own environment;
no dependency or lock-file changes were needed. The measurement runner refuses
to overwrite an existing destination.

The full pre-existing suite's integrated-validation helpers load an ignored
prepared weather input before replacing it with synthetic data. A fresh
worktree initially failed 14 such tests because that ignored input was absent.
For the final suite, the already available prepared directory was linked under
the worktree's ignored `data/` directory, read-only by convention. No datasets,
symlinks or measurements from that source are committed; C1 examples and their
archived numerical evidence require only synthetic inputs. This is an existing
full-suite setup dependency, not a new C1 dependency.

Final verification on the C1 worktree:

```text
uv run --locked ruff check .                  passed
uv run --locked ruff format --check .         passed
uv run --locked pytest                       898 passed, 3 existing plot warnings
uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
                                             valid: 5 components, 6 connections
uv run --locked enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml \
  --output /tmp/enersyslab-c1-thermal-loop     balance checks: OK
```

The 898 tests include all 30 new C1 tests and the optional TES tests, with the
TES extra installed. Archived experiment/source/lock hashes match the final
Python files. Production executable files and dependency pins are unchanged
from the stated baseline; documentation adds only the experimental contract
and its verified limitations.
