# Proposed execution-group contract (C2a → C2b)

Status: experimental proposal, 2026-12-13. No production registration or YAML
schema changes. See the [German investigation](execution_groups_investigation.md)
for measured scope and limitations.

## Logical composition and numerical ownership

A logical component owns its physical law, immutable design and typed domain
inputs/outputs. It must not know the surrounding installation, group, numerical
engine or scheduler. An assembly owns connections, independent flow commands,
branch decisions and ordering of interface claims. A numerical execution group
is an explicit assembly-level choice over those components, not another asset.
Changing group strategy must not replace a component's physical equations.

The prototype implements two composition boundaries:

- `AlgebraicGroup(residual, direct, strategy)` evaluates an explicitly supplied
  residual with direct analytical elimination or SciPy `root(method="hybr")`.
  It verifies the final absolute temperature residual to 1e-10 K by default,
  independently of the solver status flag. C2d permits an explicitly configured
  modular temperature tolerance, without changing independent energy gates
  (see [architecture](architecture.md#modular-coupling-robustness-c2d)). Direct evaluation requires an explicitly supported
  affine subsystem with a nonsingular elimination. A nonlinear component can
  use the root strategy with the same component evaluation API.
- `IntervalGroup(members)` composes audited external adapters into one private
  joint candidate, one residual vector, and one acceptance barrier. It is not
  equivalent to multiple independently committed interval blocks.

Native PathSim components remain appropriate for ordinary memoryless paths,
well-conditioned loops and native dynamic states. `AlgebraicGroupBlock` is a
memoryless `Function` adapter; the existing PathSim graph identifies any outer
loops. A `Subsystem` may organize a native graph but does not itself eliminate
its internal algebraic iterations. The fixture therefore uses a single grouped
function for analytical/root evaluation, retaining native ODE integration and
scheduled events. No general graph partitioner or strategy chooser is proposed.

## External interval transaction

The existing two-connection SI contract now permits `GroupBoundary`, with stable
member ordering. Observations, withdrawal means and signed exchanges flatten in
member order and upper/lower connection order. Boundary flows remain kg/s,
temperatures K, mass integrals kg, energy integrals J, and intervals s.
Endpoint observations are never substituted for interval withdrawal means.

For one PathSim attempt:

1. `buffer(dt)` discards a pending transaction. Assembly inputs are held over
   the attempted interval; known mode changes are PathSim endpoint events.
2. Each residual evaluation creates complete private model/state copies from
   the same committed generation for every member. A four-header assembly
   evaluates a single four-variable residual. Intermediate trials are discarded.
3. Accept the final private candidate only after temperature closure, every
   independent component-interface error, each member's net interface error,
   signed mass, port enthalpy, finite state/means, endpoint time and internal
   inventory checks pass. Inter-model energy appears once with each opposite
   sign. Equal/opposite interface errors cannot disappear in a total sum.
4. Accepted `sample(t, dt)` prepares every member before installing any state.
   `ExternalTES.prepare_commit` performs all fallible validation and computes
   new cumulative inventories on private copies. `_install_commit` performs
   only plain attribute assignments, with no callbacks, validation or solves.
5. A preparation failure invalidates all member tokens with no committed
   writes. A successful transfer consumes all tokens. Generation/owner checks
   reject foreign, reset, discarded or already consumed candidates.
6. `revert` discards every pending member. Accepted energies, external time,
   physical states and numerical caches remain unchanged. Work counters include
   rejected trials and clear on reset.

The barrier is atomic under the single-threaded, audited-adapter execution
contract. It does not provide process-crash recovery, concurrent access or
rollback of arbitrary third-party `commit` callbacks. The prototype deliberately
requires exact `ExternalTES` members; a generic adapter must first provide an
explicit preparation/installation capability with the same guarantees.

Explicit single-step coupling remains opt-in: each member must satisfy the
pinned point-port geometry, explicit method and actual single-internal-step
condition. No fallback or automatic selection is permitted. Independent balance
checks still apply after the actual external advance. Neither strategy provides
an external LTE estimator; PathSim LTE for an auxiliary ODE does not bound the
communication error of TES intervals.

## C2b recommendation and acceptance gates

Represent logical assets and explicit numerical groups separately. Keep the
prototype Python-only until the group contract is accepted. A future configuration
may reference existing component IDs, one explicit strategy, stable interface IDs,
capabilities and tolerances; it should not duplicate design parameters in a
second component registry or permit arbitrary Python imports.

Before a bounded C2b YAML builder is accepted, require:

- Every referenced component belongs to exactly one physical state owner;
  duplicate external instances and inconsistent interval endpoints are rejected.
- Each residual entry, component energy claim and port exchange has a stable
  identity, explicit time semantics, unit, orientation and independent gate.
- Every external adapter provides private complete candidates and the audited
  prepare/install barrier. Unsupported adapters must fail at construction.
- A branch change invalidates prior trials; controller state is staged until
  acceptance. Mode/event alignment and deterministic reset are tested through
  real PathSim execution, including both LTE and event rejection.
- Strategy equivalence is measured on the same components and time grid;
  separate temporal refinement establishes acceptable communication intervals.
  Conservation alone is insufficient to choose an interval.
- Work statistics distinguish group evaluations, native loop iterations,
  external advances/copies, internal substeps and accepted intervals.

Do not infer arbitrary topology equivalence from coincident top/bottom point
ports. Different nozzle heights, variable properties/flows, ground dynamics,
controllers inside the residual and production active sets require new evidence.
Keep the production Newton/runtime path available as the reference until those
gates are met. C2a does not authorize a production or Tempelhof migration.
