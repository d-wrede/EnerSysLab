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

## Integrated routed assembly

`RoutedLayout` adds the demonstrated common-field / independent-two-store /
preheated-two-boiler-station capability to `plant-1`. This supersedes the earlier
statement that only separate circuits are executable. It is an explicit bounded
assembly, not a topology compiler. The component roles are `solar_collector`,
`solar_pump`, `supply_pipe`, `return_pipe`, `storage`, `buffer`,
`buffer_charge_pump`, `buffer_discharge_pump`, `network_pump`, ordered `boilers`
and `load`. Each role resolves a component from the same existing registry.
The declared charge/discharge loops represent the established ideal exchanger
and bypass assembly. Validation requires all fourteen directed connections,
a common medium, coincident TES endpoint elevations, one owner per component,
complete controller/state ownership, one root circuit group and one joint
interval storage group. Its `iterative` reference supports both stratified and
analytic mixed buffers; guarded `explicit` external PTES coupling requires the
mixed buffer and `nonlinear_solver: production`. Arbitrary internal TES ports
and alternate layouts require a separately demonstrated capability. The mixed
buffer uses the existing held-power ideal exchangers, not net water transport;
see the [storage simplification contract](architecture.md#routed-storage-simplification-and-bounded-numerical-work-c3f).

The assembly's controls retain the existing `config.Controls` document, including
its routing settings, collector control and pellet cascade. Scenario `inputs`
for the assembly are ordered `RoutedForcing` values (time, ambient, irradiance,
demand, supply/return reference, optional charge permission). Schema 0.2 converts
kW/°C once at the common configuration boundary. `storage_inputs` retain separate
constant/weather air and far-ground settings; initial water/soil and boiler
modes belong to `initial_state`. The existing mode/remaining-startup-time
validation applies to the boiler initial conditions. Counters start at zero.

Optional scenario `sources.<assembly>` names prepared `weather_csv`, `solar_csv`,
`demand_csv` and `time_offset_s`. Paths resolve relative to the scenario YAML.
Existing readers validate coverage, solar checksums, hourly grids and radiation
components. No online preprocessing occurs. Source time is seconds since January
1 00:00 fixed MEZ; the offset selects a representative window without advancing
or warming up the initial states. Air is centre-linear, irradiation and demand
are held hourly. Native PathSim Schedule events align hourly discontinuities,
including a first partial hour, and explicit synthetic forcing changes. For each
attempt, weather and all environmental inputs are sampled at the committed
interval start and held across every residual evaluation and TES substep.
Far-ground temperature and initial soil are never reset from air.

`routed_assembly` contributes one `IntervalCoordinator` subclass through the same
`AssemblyRuntime` and `plant_simulation` builder. Four header temperatures close
the stratified joint residual; with an analytic mixed buffer only PTES headers
are unknowns in the production solver. The bounded production Newton recipe or
existing SciPy `hybr` calculation composes `IntervalGroup`, `ExternalTES`,
`RoutingSupervisor` and `IndependentStorageAssembly`. The routing
supervisor receives charge-return/discharge-header guesses and separate committed
receiving-layer temperatures. Its common-field allocation, inverse solar point,
buffer inventory limits, serial network preheat and actual startup-limited
cascade power are retained. The bounded production charge-active-set retry is
available only on a failed interface convergence after attempted PTES charging;
model and energy failures remain errors. No generic solver, new dispatch policy,
extra scheduler or external LTE estimate is introduced.

Gross `StorageStreams` describe each circuit. For TES-1D, existing
`ThermalJunction` functions mix their external upper/lower headers. Only the net
flow crosses the two physical TES ports; TES-1D therefore does not mix the same
opposing gross streams a second time. Header mixing uses the private candidate's
actual mass-weighted interval withdrawal means. Its charge/discharge powers are
checked separately against the supervisor's receiver powers, and every member's
net port enthalpy is checked independently. The interval coordinator retains the
configured temperature tolerance and the existing `1e-3 J + 1e-8 * scale` exchange
gates. Total gates use actual involved energies, including losses/inventory
change during standstill; no balance correction is applied.

The coordinator prepares both water/soil states, cascade states, routing flags,
energy increments and observations before the plant barrier installs any of
them. Preparation checks the station law and enthalpy, demand split, actual
network heat, collector/pipe split, boiler water increments and fuel books.
A later preparation failure discards all private candidates. Native event/LTE
rejection and reset retain their original semantics. Work counts are diagnostic,
not physical state. Tests force rejection and failures in either store, soil,
boiler and network observations.

The existing common `modular_configuration.json` and `modular_result.json` export
is used; its shared configuration snapshot and routed result values are canonical
SI. Component IDs remain identity keys. Results identify units/time semantics,
source paths/checksums and source offset, actual accepted times/dt, routing powers,
boiler modes/commands/actual heat/fuel/loss counters and water temperatures,
storage layer profiles/header means/withdrawals/physical port energies/used air,
final soil profiles and independent water/soil books. Summary balances also
compare gross circuit totals with physical net port totals and boiler useful heat
with independently accumulated network pellet heat. Signed and cumulative
absolute interface errors remain separate. Existing legacy display-unit exports
are unchanged. The common saved-run adaptation now supplies the established CSV,
manifest, balance, calendar, replay and restart contracts, using the existing
writers and reducers. The SI modular archive remains available beside these
portable presentation files; `read_result_json` recognizes its explicit SI tag.
Full water and soil observations are prepared with accepted rows, without
reconstructing missing historical profiles. Unknown initial interval quantities
remain missing; actual initial states and cumulative books are recorded at zero.

Regular CLI commands detect the YAML family; explicit modular commands retain
compatibility. Short duration overrides filter only future forcing events and
revalidate the complete configuration. Physical restart validates complete
per-owner water/soil profiles through the existing unit mechanism. It starts a
new scenario and new books, not a numerical continuation. Source offsets govern
weather/sun/calendar display and calendar aggregation, while CSV times retain
scenario-relative seconds. Replay roles are saved explicitly; the existing fixed
renderer accepts one routed assembly, not arbitrary graph layouts.

Opt-in profiling reuses `Timings`, `SolverStatistics`, reproducibility metadata,
the existing diagnostics files and optional Pyinstrument. Execution-group scopes
report shared routing/controller work honestly; TES copy/advance scopes identify
individual owners. Recording and export are timed separately. CLI runs skip full
rollback fingerprints; direct library audits remain available and fingerprint
only current state and the last row, not growing historical row lists.
