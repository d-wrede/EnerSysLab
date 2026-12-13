# Common modular plant interfaces (C3c.1)

## Configuration and graph contributions

`modular_config.ModularConfiguration` is the canonical shared plant contract.
The YAML entry discriminator is `modular_version: plant-1`. Plant, controls and
scenario remain separate versioned documents. Schema 0.2 uses the existing display
unit conversion; normalized snapshots use schema 0.1 and SI. Component IDs are
keys, never quantity names. No second registry or alternative physical parameters
are introduced.

The plant has one `components`, `media`, `connections` and `execution_groups`
namespace. `assemblies` maps IDs to the existing explicit `Layout` (solar/header/
one or two series stores) or `SupplyLayout` (pump/two boilers/station). Controls
and forcing lists use those assembly IDs. Duration, maximum step, initial states
and storage environmental inputs are scenario-owned. Group and connection IDs
are unique across the plant; every component and dynamic initial state has one
owner. Controllers own exactly their assembly's declared actuators. Projection
through `assembly_configuration(id)` reuses the bounded model, connection, medium,
control, state and numerical capability validators. Groups spanning assemblies
and physical links outside either supported circuit fail validation.

Several instances of either capability can coexist. This is composition of the
two demonstrated circuits, not a topology compiler or a coupled Solar-70 layout.
The old YAML discriminators and Python configuration imports remain supported;
`heat_supply_config` now only re-exports contracts from `modular_config`.

`build_solar_assembly` and `build_supply_assembly` return an `AssemblyRuntime`:
PathSim blocks and connections, acceptance participants, an audit callable and
a result view. Neither builder creates or runs a simulation. `plant_simulation`
constructs one RKBS32 PathSim graph with one accepted-sample barrier. Legacy
entries use that same graph constructor and acceptance contract. The common
`PlantRuntime` gathers results after one run; it never runs assembly simulations
in sequence. Shared exports nest results by assembly and retain canonical SI.
Legacy exports retain their existing format and display units.

## Candidate lifecycle and integration with C3c.2 / C3c.3

`plant_runtime.AcceptanceParticipant` defines the integration-layer lifecycle:

| Method/data | Contract |
| --- | --- |
| `pending` | Private current interval or sampled-controller candidate; never a physical signal. |
| `requires_candidate` | True for interval state owners, false for controllers sampled only at events. |
| `prepare_sample(t, dt)` | Check endpoint, physical candidates and all independent energy gates; compute accepted ledger increments and records without changing committed state. Return private ready assignments, or None for an idle sampled controller. |
| `install_sample(ready)` | Transfer prepared assignments and append prepared accepted records; no solve, validation or user callback. Clear pending. |
| `discard_pending()` | Drop private candidates only, without touching committed state or the PathSim solver history. |

The barrier is the first PathSim sampled block. It prepares every participant
before installing any. Missing interval candidates fail at accepted endpoints;
PathSim's initial sample has no candidates. On preparation failure all pending
members are discarded and the exception aborts the run before physical installation.
Reset is required before restarting an aborted run; the barrier does not rewind
PathSim events or implement an alternative retry scheduler. Native LTE/event
rejection continues through PathSim's `buffer`/`revert` lifecycle. Subsequent
ordinary participant samples are idle because the barrier cleared pending data.
Observers sample after installation. These guarantees cover validation failures
in the single-threaded audited adapters, not process crashes, memory exhaustion,
concurrent access or arbitrary failing installation callbacks.

`IntervalGroup.prepare_commit(GroupCandidate)` prepares all existing exact
`ExternalTES` members; `_install_commit` transfers those prepared assignments.
`commit` remains the compatibility composition of both. No boiler is inserted
into this deliberately TES-specific group. The storage coordinator exposes its
whole group and independent interface/energy ledgers as one barrier participant.
The heat-supply participant prepares the existing immutable `CascadeCandidate`,
actual `NetworkObservation`, useful/fuel/loss counters and accepted records.
The solar controller's pending forcing, command and transition record use the
same barrier. No additional physical-state copies or historical snapshots are
needed by acceptance; audit fingerprints retain counters and the latest record.

The following existing SI interfaces are the concrete handoff points:

- **Storage flows (C3c.2):** `AssemblyEvaluation` supplies held boundaries,
  interface temperatures, ordered independent component powers/residuals, and
  `member_powers_w`. `HeldBoundary` / `GroupBoundary` currently represent one
  signed two-point flow per member. Positive mass flow enters the upper port.
  `GroupCandidate.members` follows declared storage order. `Exchange.mass_kg`
  and `.enthalpy_j` are signed into the storage at each port; `.loss_j` is outward.
  Endpoint observations are distinct from mass-weighted interval withdrawal
  means. Independent simultaneous streams require C3c.2's extended adapter and
  assembly boundary, not a reinterpretation of net flow. Its coordinator must
  expose the same prepare/install/discard lifecycle and per-member energy gates.
- **Routing/network balance (C3c.3):** use the shared component IDs, registered
  parameters, media and controls, committed `BoilerState` values and
  `cascade_interval(parameters, states, request_w, control, dt_s)`. Its immutable
  `CascadeCandidate` contains ordered states, commands and actual interval-mean
  useful powers. Startup can deliver less than commanded. Routing must balance
  actual heat and actual storage exchanges, with independent component gates;
  it must prepare its cascade, controller and ledger assignments through a
  participant in the same barrier. The existing `supply_interval` remains the
  lossless circuit without upstream storage and must not be used as if it
  already included storage preheating.

A routed coupled assembly will need its explicit bounded layout validation and
`AssemblyRuntime` contribution integrated into the central builder. This task
provides the shared ownership and acceptance boundary, not that physical routing
or a speculative generic routing plug-in. Temperature and energy tolerances,
TES physics, production routing and Solar-70 parameters are unchanged.
