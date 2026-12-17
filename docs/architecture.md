# EnerSysLab architecture

**Status:** C3h.3 technical acceptance with application limits, 2026-12-14.
Integration base: C3g.2 (`cff7c80`), including C3g.1 (`70b7288`), with
C3h.1 (`5a77b10`) and C3h.2 (`85e9743`) merged. C3h.3a (`c0aae63`)
corrects input-event scaling. The resumed screening, engineering and detailed
years complete within predeclared budgets and pass physical runtime gates.
300 s meets the selected annual/monthly energy requirements, but fails the
local 0.1 K mixed-buffer criterion against 75 s. Keep that application restriction;
see [acceptance evidence](evidence/solar70_c3h3_acceptance.json) and
[event correction](evidence/event_scheduling_c3h3a.json).

## Documentation map

This is the architectural entry point. [AGENTS.md](../AGENTS.md) defines binding
working rules. Current code, validated configuration contracts and tests establish
implemented behavior. This document states design requirements and interfaces.
The specialist documents below explain methods and evidence; historical reports
retain the scope, versions and limitations of their original experiments.

| Document | Purpose | Classification |
| --- | --- | --- |
| [Architecture](architecture.md) | Design decisions, contracts, scope and navigation | Maintained |
| [Numerical methods](numerical_methods.md) | Coupling, model fidelity, routing, integration and control | Maintained |
| [Numerical accuracy](numerical_accuracy.md) | Tolerances, temporal refinement, error budgets and validation | Maintained |
| [Performance diagnostics](performance.md) | Actual CLI, profiling, benchmark and profile-comparison usage | Maintained; contains dated evidence |
| [Shared plant interfaces](modular_plant_interfaces.md) | Common plant runtime and concrete assembly contracts | Technical reference |
| [Execution group contract](execution_groups_contract.md) | Numerical grouping and transactional external models | Technical reference; original scope applies |
| [Storage interfaces](storage_interfaces_c3c2.md) | Independent storage circuits and held environmental boundaries | Technical reference |
| [Dynamic solar interfaces](dynamic_solar_interfaces.md) | Alternative solar models and sampled controller contract | Experimental technical reference |
| [Plotting](plotting.md), [Replay](replay.md) | Saved-result visualization | User guides |
| [Tempelhof project README](../projects/schloss_tempelhof/README.md) | Actual project configuration, run commands and data preparation | Project guide |
| [Solar-70](tempelhof_solar_70.md), [PTES reference](ptes_1d_tempelhof.md) | Project-specific physics, assumptions and historical comparisons | Project reference; dated sections |
| [C3d–C3g evidence](evidence/solar70_c3d_c3g_summary.json) | Compact numerical and performance measurements from the task handovers | Historical evidence |
| [Previous architecture snapshot](architecture_implementation_reference.md) | Preserved detailed implementation notes and original heading anchors | Transitional historical reference |

### Investigation and validation evidence

The following index groups existing reports by question, not by whether their
original recommendation still applies. Read their scope and subsequent decisions
in the maintained documents before applying a recommendation. The index is checked against the integrated
repository; native JSON evidence remains canonical for measurements.

| Topic | Existing evidence |
| --- | --- |
| Original performance and instrumentation | [Dec 9 investigation](performance_2026-12-09.md), [optimization](performance_optimization.md), [quick wins](performance_quickwins.md), [transfer task](performance_transfer_task.md), [TES buffer performance](tes_1d_buffer_performance.md) |
| External TES state, ports and coupling | [TES probe](tes_1d_probe.md), [coupling investigation](tes_coupling_investigation.md), [thermal junctions](thermal_junctions.md) |
| Numerical architecture | [C1 PathSim proof](pathsim_architecture_investigation.md), [C2a execution groups](execution_groups_investigation.md), [C2b builder](modular_builder_c2b.md), [C2c solar/TES](solar_tes_c2c.md), [C2d robustness](modular_coupling_c2d.md) |
| Solar model and controller alternatives | [Task D operating point](solar_operating_point_investigation.md), [D2 sampled/dynamic solar](dynamic_solar_control_investigation.md), [solar pump hysteresis](solar_pump_hysteresis.md) |
| C3 migration | [Storage](modular_storage_c3a.md), [heat supply](modular_heat_supply_c3b.md), [I3 integration](integration_i3.md), [shared runtime](modular_runtime_c3c1.md), [storage boundaries](modular_storage_interfaces_c3c2.md), [routing](modular_routing_c3c3.md) |
| Project and integration history | [Integrated validation](integrated_validation.md), [Tempelhof runs](schloss_tempelhof_run.md), [direct buffer](tempelhof_direct_buffer.md), [supply investigation](solar70_supply_investigation.md) |

| Topic | Additional repository evidence |
| --- | --- |
| Numerical requirements and combined accuracy | [Tolerance measurements](numerical_tolerance_measurements.json), [combined comparison measurements](numerical_comparison_measurements.json); interpreted in [accuracy](numerical_accuracy.md#9-current-evidence-and-regression-gates-through-c3h2) |
| Performance regression | [Stored reference](performance_reference.json), [benchmark selection](../projects/schloss_tempelhof/benchmarks/performance.yaml), [usage and update policy](performance.md#stored-performance-regressions-c3h1) |
| Original performance data | [Initial measurements](performance_measurements.json), [Dec 9 measurements](performance_2026-12-09_measurements.json), [transfer prototype](performance_transfer_measurements.json), [production transfers](performance_transfer_production_measurements.json), [TES buffer benchmark](tes_1d_buffer_benchmark.json) |
| External models and execution | [TES coupling data](tes_coupling_measurements.json), [PathSim lifecycle data](pathsim_architecture_measurements.json), [execution-group data](execution_groups_measurements.json), [C2d data](modular_coupling_c2d_measurements.json) |
| Solar alternatives | [Operating-point data](solar_operating_point_measurements.json), [dynamic solar data](dynamic_solar_control_measurements.json), [C2c measurements](solar_tes_c2c_measurements.json), [common prefix](solar_tes_c2c_common_prefix.json), [root diagnosis](solar_tes_c2c_root_diagnosis.json) |
| Integration checkpoints | [I2](integration_i2.md), [I3](integration_i3.md), [modular integration](integration_modular_runtime.md) |
| Weather provenance | [TRY preparation](weather/schloss_tempelhof_try.md), [source provenance](weather/schloss_tempelhof_try.provenance.json) |

Associated `*_measurements.json` and benchmark JSON files belong to their
respective reports. Keep original provenance and reproduction commands. Do not
turn a dated experiment into a current default by moving or renaming its file.

## 1. Purpose, scope and development principles

EnerSysLab is a Python-first framework for dynamic energy-system simulation and
reusable control algorithms. Plant design studies may use an external experiment
and optimization layer (e.g. CMA-ES); operational control, prediction and design
optimization have distinct responsibilities. This is not primarily an economic
LP/MILP dispatch framework. Dynamic state, temperature levels, physically valid
energy exchange and independent local/supervisory control matter.

The first application is a thermal district heating plant with solar collectors,
PTES, buffer, pellet boilers and consumers. Electrical networks, pressure-based
hydraulics, FMU/Modelica, multirate execution, MPC and RL are possible extensions,
not requirements of the C3 migration. Site calibration and Solites comparison
are outside C3.

Development priorities, in order:

1. Physical suitability, operating limits, state isolation and conservation.
2. Accuracy proportionate to the intended engineering decision.
3. Performance by avoiding unnecessary calculations before optimizing them.
4. Reusability and clear, testable component contracts.

Configuration first; composition rather than installation-specific inheritance;
separate physics, controllers, forcing, numerics and results. Model fidelity and
numerical fidelity are independent choices. Prefer existing libraries and simple
analytical solutions. Extend the framework for demonstrated needs, not speculative
future topologies. An explicit, reusable assembly is preferable to an expensive
general graph solver when the physical problem has a simpler solution.

PathSim first, not PathSim only: use native integration and appropriate native
loops; use NumPy/SciPy, existing specialized solvers, analytical subproblems and
TES-1D where justified. Do not add a competing general simulation engine,
scheduler or generic numerical solver. Measure full-plant performance after
substantial changes; a fast isolated prototype is insufficient evidence.

## 2. Architecture and ownership

```mermaid
flowchart TD
  P[Plant and model YAML] --> V[Validation and shared registry]
  C[Controller YAML] --> V
  S[Scenario, inputs, initial state and numerics] --> V
  V --> B[Common plant builder]
  B --> G[Explicit numerical execution groups]
  M[Pure physical models and external adapters] --> G
  L[Local controllers and supervisor] --> G
  W[Prepared forcing providers] --> G
  G --> E[Single PathSim simulation]
  E --> A[Accepted plant state and energy ledgers]
  A --> R[Common results, diagnostics and manifest]
  R --> X[Plots, replay, physical restart and experiments]
```

The arrows show composition and data flow, not imports. Domain physics, control
and provider APIs must not import PathSim or hardware integration. The integration
layer depends on their contracts and constructs the graph. External adapters are
optional dependencies. Keep core importable without TES-1D and future optional
network/optimization libraries. Prefer one repository/package until an actual
release, consumer or license boundary requires a split.

Logical plant structure names physical assets, media, ports and connections.
Numerical structure groups equations which should be solved together. One group
can contain several physical components, but must preserve distinct component
identities, state ownership, physical exchanges and independent balances.
Explicit grouping does not imply a second clock or generalized graph compiler.

### Current implementation boundary (through C3h.2)

- `modular_config.ModularConfiguration` / `plant-1` and `plant_runtime` share the
  registry, namespace, PathSim graph construction and acceptance barrier.
- `RoutedLayout` and `routed_assembly.py` support the bounded common solar field,
  independent storage circuits and serial preheated network with pellet cascade.
  Other existing bounded layouts and legacy YAML entry points remain available.
- `RoutingSupervisor`, `StorageStreams`, thermal junctions and the external TES
  group compose existing physics and control. Roles resolve via configuration,
  not hard-coded project IDs. This is not arbitrary topology compilation or a
  general hydraulic pressure solver.
- `nonlinear_solver: production` reuses the bounded damped Newton recipe;
  `hybr` remains available. Mixed and stratified buffers are selectable; explicit
  external PTES coupling is supported for the audited mixed-buffer routed layout.
  See [numerical methods](numerical_methods.md) for eligibility and limitations.
- The modular runtime is the regular development path. Common result/CLI
  tooling is available for modular and legacy runs. The legacy Solar-70
  implementation remains an executable reference.
- The C3d annual comparison concerns the earlier iterative, stratified-buffer
  runtime. The resumed C3h.3 years validate the mixed-buffer, explicit-PTES
  configuration at 300 s coarse/strict and 75 s strict settings. Internal
  conservation and model gates pass. Application accuracy is purpose-dependent:
  300 s is suitable for the selected energy study, not local 0.1 K buffer or
  switching-trajectory requirements. Legacy executable references are retained.

### C4f reference integration

The optional routed `buffer_cascade` binds the pure C4c controller to an explicit
mixed pellet buffer. The plant assembly declares `buffer_charge_source: pellet`;
validation requires the matching buffered controller. It disables solar-buffer
routing, preserves solar-first
network/PTES operation, and allocates boiler water heat between network and buffer.
The assembly's ideal charge/discharge exchanger loops include these explicitly
owned heat exchanges; connection records are not a pressure-network solution.
The old `pellet_cascade` and solar-buffer strategy remain selectable. The new
C4 reference alone selects C4b return circulation and C4d gross-area optics.

Conservative interval capabilities, native startup-completion events and the
common acceptance barrier own source feasibility and state installation. Passive
pooled origin inventories distinguish solar, pellet and unknown initial or
environmental heat; they do not resolve source distributions in stratified water.
These pools are secondary diagnostics. Primary routed source accounting uses
validated source ownership: PTES solar and buffer from `buffer_charge_source`
(default solar in the archived solar-only layout). Count direct delivery plus
assigned store discharge, never charge; divide by total demand including unmet
heat. Report storage inventory changes separately and flag the inclusion of
initial stored heat in interpretation. Mixed-source ownership does not permit
this assignment. Saved result tools derive it without solver work; see the
[offline refresh command](c4f_system_integration.md#exchanges-origins-and-saved-tools).
Physical restart resets those origin labels and controller memory. Use the
explicit C4f comparison adapter for this topology; the archived C3 adapter's
source assertions do not apply. See [C4f integration](c4f_system_integration.md)
for physical parameters, ownership, assumptions, supply limits and bounded tests.
C3 annual acceptance remains historical; C4 annual acceptance is deferred to C4g.

### C5c optional solar charging policy

`SolarRoutingControl.charge_target_limit_temperature_k` optionally caps the
storage inlet minimum `T_top + charge_difference_k`, including the existing
startup lift before capping. Admission uses delivered temperature after pipe
losses and requires positive actual receiver enthalpy gain; a hotter upper layer
alone does not prohibit useful charging. Direct network requirements retain
priority and remain independent of this request limit. No additional storage
trial, global coupling loop or time scheduler is introduced.

Separate optional `maximum_charge_temperature_k` (delivered inlet) and
`maximum_storage_temperature_k` (PTES water) distinguish physical limits from
the policy target. The existing `maximum_temperature_k` still limits collector
outlet temperature. Unset optional fields are omitted from canonical dumps to
preserve uncapped configuration identity. The piped-field solver reuses its
scalar operating-point calculation, with an analytical delivery-flow bracket
for the capped policy. Thermal power modulation is explicitly diagnosed apart
from limited heat acceptance and failed temperature admission. Stopped-pump
potential is not booked as lost useful heat.

Only accepted intervals supply exported collector diagnostics and the duration-
weighted `solar_operation` summary in the existing routing summary. No-flow
receiver temperatures remain nontransporting proxies. The independent C5c YAML
variant expands pump capacity and control bounds to 1–30 kg/s; C3/C4 entries
remain unchanged. See [policy, limits and validation](c5c_solar_operating_strategy.md)
for equations, assumptions, result semantics and C5b integration guidance.
The consolidated `solar_70_c5.yaml` entry combines that plant/control pair with
the offline Perez source. Repeated TRY years use the existing physical restart,
including all soil cells, while resetting control/boiler history and ledgers.
This remains an offline experiment, not a new runtime spin-up scheduler; see
[C5 annual comparison](c5d_solar70_reference_comparison.md).

## 3. Configuration and units

Plant design/topology, controller settings, exogenous scenario inputs, initial
states and numerical options are separate. A benchmark/experiment defines which
scenarios or numerical settings to compare, not additional physical plant state.
Each run constructs a fresh validated configuration and independent state.

Maintained application entry points are indexed in their project README. Keep
only variants with a current physical or validation purpose under `projects/`.
Historical configurations required by executable regressions live in shared
test fixtures; other obsolete versions remain in Git. Disposable experiments
keep configuration and output together under ignored `scratch/`. This is an
organizational convention, not a new YAML inheritance or configuration layer.

Use the existing schema/version and model registry; never arbitrary imports or
eval expressions in YAML. Structural and physical validation precede execution.
Reject missing ports, incompatible media, multiple actuator/state owners,
unsupported models, nonfinite parameters and inconsistent bounds. Declare
required return paths and flow drivers. A valid YAML document does not by itself
prove hydraulic feasibility.

Use SI in domain/runtime APIs. Schema 0.2 uses engineering units at human-facing
boundaries (e.g. `*_deg_c`, `*_kw`, `*_kwh`); legacy schema 0.1 SI inputs remain
supported where documented. `enersyslab.units` and `VersionedContract` centralize
conversion and validation. Result version 2.0 uses °C/kW/kWh in portable files;
readers normalize to SI before analysis. Temperature differences remain K.
Annual summary energy is commonly MWh. Do not convert an already normalized
configuration twice or introduce local conversion conventions.

`scenario.numerical_profile` is supported for `plant-1`; `detailed`,
`engineering` and `screening` currently fill a missing `max_dt_s` with 75, 300
and 900 s respectively. Explicit maxima take precedence. Profiles do not change
physical models, controller policy, forcing or coupling strategy. Record resolved
values and explicit overrides in the manifest. See [accuracy](numerical_accuracy.md).

### Routed numerical requirements and comparison tools

`scenario.routed_numerics` separates numerical requirements from physical limits.
In canonical SI, `network_power_tolerance_w` defaults to 1e-6,
`solar_mass_flow_tolerance_kg_per_s` to 1e-13 and `interface_power_budget_w`
to zero. Schema 0.2 uses `network_power_tolerance_kw` and
`interface_power_budget_kw`, normalized once to W; flow tolerance remains kg/s.
Require finite positive solver tolerances and a finite nonnegative budget.
Plant execution groups independently own `temperature_tolerance_k`,
`nonlinear_solver` and coupling `strategy`. Profiles supply only a missing
communication maximum; they never select approximate budgets.

The network criterion permits approximation of its stationary station law;
primary enthalpy, actual source/demand splitting and component invariants stay
strict. Optional external-interface budgets bound approximated exchanges and
accumulated system discrepancy without correction heat or modified state.
[Accuracy](numerical_accuracy.md#3-conservation-coupling-errors-and-consistent-tolerances)
defines the exact allowance and diagnostics.

`numerical_comparison.py` provides reusable configuration, work, channel and
history comparisons. The separate version-1 benchmark YAML and
`enersyslab compare-numerics` add project-defined independent windows, numerical
candidates and application criteria. Different time grids use channel-specific
semantics; physical design, controls and forcing are fixed within comparisons.
Stored-performance mode checks deterministic work and physical results separately
from timing and environment comparability. See [performance](performance.md) for
executable commands and the native reference update policy.

## 4. Stable component and port contracts

Distinguish a functional asset (`thermal_storage`) from a particular model
(`mixed_water_tank`, `stratified_water_1d`). A common functional role does not
make different media or port capabilities interchangeable.

Each port declares a stable ID, domain, medium, units, direction, flow ownership,
connection cardinality and quantity semantics (through, across, transported).
Water interfaces use mass flow, temperature and specific enthalpy as needed.
Temperature must not be blindly equated at mixing junctions. Pressure is reserved
for actual hydraulic modeling; a prescribed-flow circuit does not solve pressure.
Signal ports declare timestamps, validity and discrete/continuous semantics.
At zero flow, a numerical temperature proxy may exist but has no transported heat.

Model metadata should declare kind, ID/version, parameter schema, capabilities,
validity, source/license, exposed observations and required initial state. Relevant
capabilities include stratification, mixing, losses, dynamic transport, rollback,
internal substepping and available error estimates. Model design is immutable;
physical and numerical state are separately owned. The conceptual contract is
`initialize`, `observe`, `advance` (or derivative/residual), private trial state,
commit/discard and deterministic reset. Snapshot/restore does not require full
copying if a smaller audited isolation mechanism is available.

Actual integrated mass and enthalpy exchanges are distinct from endpoint
observations, controller requests and interval means. A model must expose its
actual exchange semantics; see [numerical methods](numerical_methods.md).

## 5. Control and integration contracts

Controllers are pure state transitions from explicit observations, setpoints,
state and elapsed/sample time to commands and candidate next state. Provide
quality/staleness handling, valid ranges, hysteresis, timers and rate limits when
required. One owner commands each actuator; supervisors provide enable signals,
setpoints or constraints. Controllers do not read wall time, network services or
simulation internals. Real deployment uses separate I/O adapters and independent
hardware safety, hard interlocks, watchdogs and fallback operation.

PathSim owns simulation time, events, native integration, attempt rejection and
acceptance. Pinned lifecycle details are in [C1](pathsim_architecture_investigation.md).
External models retain their own internal integrator. Their private candidates
include mutable external caches and state. No model advances or controller
commits during ordinary algebraic `update` callbacks. A common prepare-before-
install barrier validates all storage, ground, boiler, controller, energy-ledger
and observation candidates before accepting any. Rejected attempts leave physical
state and accepted history unchanged; work counters may increase. Installation
must be limited to audited prepared assignments and record appends, not new
solver calls. This is a synchronous in-process transaction, not crash recovery.

## 6. Data, results and diagnostics

Prepare weather and solar geometry offline with provenance. Preserve hourly
irradiation/demand interval energy, calendar offsets and declared temperature
interpolation; do not silently rebase a summer excerpt to January. Held boundary
inputs and actual accepted times are part of the numerical contract. Private site
data and unreviewed third-party files remain outside the public repository.

Full local result archives are retained for active work and explicitly selected
references, protected with a `.keep` marker in the run or its enclosing directory.
The inspection/cleanup script `scripts/manage_results.py` reports logical file
sizes against a default 5 GiB budget and previews explicit run deletions; only
`--apply` deletes them. It does not follow symlinks or delete protected runs.
Unclassified files remain visible in the total and require manual review.
Finished disposable experiments should retain only required compact provenance,
metrics and conclusions in existing evidence/documentation before removal.
Compact evidence cannot replace native traces for replay, restart or detailed
numerical comparisons; keep full reference archives while those uses remain.
This policy does not change exports or the accepted-step recording contract.

Solar preparation defaults to the unchanged NOAA-midpoint/isotropic legacy
method. The optional `solar-preprocessing` extra provides pvlib SPA and isotropic,
Hay-Davies and Perez transposition, selected with `prepare-solar --model`.
New variants reconstruct constant hourly DNI from the mean positive geometric
solar-elevation factor, with an extraterrestrial cap and an explicit unresolved
horizontal-direct diagnostic. Five-minute quadrature is the candidate default;
the output remains an hourly interval mean. Fixed MEZ and a non-leap 2001 proxy
calendar are explicit. Source horizontal irradiation is never rescaled.

Extended prepared CSVs retain sky diffuse and ground reflection separately,
alongside the existing beam, combined diffuse and one incidence angle per hour.
The runtime validates those additional columns and uses the existing immutable
`PlaneIrradiance` contract. The angle is beam-weighted geometry, independent of
collector optics; all IAM remains in the collector, applied once. Sky and ground
share the configured diffuse IAM, including anisotropic circumsolar radiation.
This and the single-angle approximation are declared application limits, measured
against sampled IAM in [C5b](c5b_solar_irradiance.md). pvlib is never imported or
executed by simulation queries or integration steps. Historical C3/C4 scenarios
and prepared files retain their original forcing; C5 is a separate candidate.

Record native accepted `time_s`, `dt_s`, typed channels, actual state and interval
exchange. Store initial dt=0 separately. Rejected trials are diagnostics, not
physical samples. Use integrated energies or the method's consistent quadrature,
not arbitrary endpoint power multiplied by dt. Distinguish endpoint values,
interval means and discrete events. Downsample plots only for presentation.
Saved-run readers, Plotly/Matplotlib and replay share physical results; missing
signals must not be invented. Physical restart imports water/soil/buffer profiles
and resets time, controller/boiler state and ledgers. It is not a complete solver
checkpoint or automatic calendar continuation.

Manifest: source/config/input hashes, effective solver and model settings, code
revision/dirty status, dependency versions, initial state and time origin. For
reproducible experiments also record random seeds where applicable. Diagnostics
should distinguish invalid configuration errors, permitted model-fidelity
warnings and informational capability details. A full automatic readiness report
is an architectural goal, not asserted to exist for all model capabilities.

### Semantic plotting and result-source boundary (P1)

`plot_definitions.py` owns renderer-independent signal semantics and diagram
selection; `plotting.py` retains the existing `Trace` / `PreparedCurve` conversion,
windowing and reduction path. `overview` is the CLI default; `detailed` and
`debug` add operational and numerical evidence. Both renderers consume the same
selected diagrams. The former eight thermal diagnostic families are integrated
into these selections, rather than appended as duplicate Plotly-only exports.

Component kinds/models own signal overrides and proven aliases through
`COMPONENT_PLOTS`; channel metadata may override the `plot` definition. Signal
contracts describe group, priority, role, temporal category, related group and
whether events/limits need preservation. Unknown components retain a generic
view. Selection must not depend on installation IDs or numeric coincidence.
Hydraulic flow equivalence requires explicitly connected, unbranched, directed
ports of known mass-conserving models, a shared medium and matching native grids
and timing. Ambiguous branches remain separate. Only identical native grids and
step histories share an accepted-step curve. Presentation aliases retain source
channel IDs in the plot manifest, and explicit channel selection bypasses them.

`result_source.ResultSource` supplies context, native accounting and an iterator
of SI traces;
`TraceSource` adapts arrays or generators without CSV export. Preparing a component
retains only its reduced display curves, native extrema and compact grid hashes;
providers may release native arrays after iteration. Direct `plot_run` sources
also declare `manifest.duration_s` and an explicit output directory.
`ArchiveSource` projects requested components/channels before loading and
releases each native component after P1/P2 preparation. `load_run` retains its
compatible eager list API. Legacy reconstruction without cached diagnostics can
still require the complete archive; native channel/temperature-group requests
avoid that reconstruction. Trace types and saved reading belong to
`result_source`, independently of renderers; `plotting` re-exports the former API.

Balances, calendar energy ratios and state extrema must come from native accepted
intervals, independently of plot reduction. Existing native calendar reports are
passed through and rendered for covered months/years. A provider with previously
reduced traces must supply native accounting/extrema with its metadata; display
samples alone cannot recover them. Native extrema in current diagrams describe
full component coverage, even when a narrower plot window is selected. Reduced
endpoint archives declare their resolution and native extrema; native
accounting is supplied separately. Fully online calendar/thermal aggregation is
not implemented; P3 uses temporary accepted recording and one native preparation.
P2 coordinates component reduction and preserves observed events; transition
budget overflow remains explicit.

### Validated saved-result tools (C3h.2)

Animation, replay, both plot renderers, portable exports and physical restarts
share accepted results for modular routed plants. Mixed buffers render uniformly;
stratified buffers use native top-to-bottom profiles and physical inventory.
Seasonal source offsets and irregular accepted grids remain explicit. Discrete
commands and endpoint modes retain their distinct transition times; replay adds
native transition edges to the playback grid. Playback-bin powers are conservative
means derived from native cumulative energy and can smooth peaks. Finer playback
does not refine the simulation.

Python CLI regressions and generated-run Chromium tests exercise 75/300/900 s,
stratified/iterative and mixed/explicit cases, nonaligned forcing, saved coverage,
missing channels, plotting and restart follow-up. See [replay regression usage](replay.md#regression-checks-for-modular-result-tools)
and [plotting](plotting.md). Physical restart restores compatible water/soil
profiles, not controller memory, boiler history, solver state or calendar clocks.

## 7. Validation and performance gates

See [numerical accuracy](numerical_accuracy.md) for error budgets and the
step-size/tolerance comparison protocol. The binding priorities are:

- Verify units, equations, physical limits, mass and internal energy conservation.
- Check independent circuit/port exchanges, signed and cumulative absolute
  mismatch; never repair a failed balance by relabeling energy.
- Verify accepted/rejected state lifecycle, deterministic reset, stale candidate
  refusal and event alignment, including a real native rejection test.
- Compare model/solver choices under matched assumptions and inputs. A model
  choice is not merely a numerical setting; parameter calibration is separate.
- Measure actual operation counts and unprofiled full-plant timing in a small
  representative case after significant architectural/numerical changes.
- Validate temporal convergence and output accuracy separately from conservation;
  compare against measurements when making physical accuracy claims.

Large matrices or annual runs require a specific decision. Use small synthetic
regressions for invariants and targeted representative windows for performance;
reserve long runs for final acceptance or long-term state questions. Do not put
machine-dependent timing thresholds into ordinary correctness tests.

## 8. Release acceptance boundary (C3h.3)

The integrated migration passes bounded technical acceptance: three sequential
annual runs, strict internal conservation/model gates, physical outputs and
saved-result tools. The initial event-overhead abort is preserved in evidence;
C3h.3a fixes its cause. No historical year was rerun and no generic profile or
performance reference was changed.

Application acceptance is qualified. 300 s passes the 1% annual/monthly energy
criteria against 75 s, but its maximum mixed-buffer difference is 0.374 K and
fails the predeclared 0.1 K criterion. A matched short window reproduces this
step/switching sensitivity; 75/37.5 s gives 0.056 K locally. Use 75 s for finer
transient studies; it remains a numerical reference, not physical truth or a
global accuracy certificate against an even finer year. Supply deficits and
sample-dependent switching trajectories remain explicit plant/model limitations.
No calibration, new physics or controller architecture is included.

For exact historical schemas, old commands, implementation-specific details and
original heading anchors, consult the preserved [architecture reference](architecture_implementation_reference.md).
The integration review should relocate any still-current unique contracts into
maintained guides before retiring that snapshot. Current branch code and tests
must be checked where the older reference and newer decisions differ.

### C3h.3 bounded release diagnostics

The optional POSIX worker `scripts/accept_modular_release.py` takes a regular
modular scenario YAML. It observes existing counters and the last committed
interval from a coarse background sampler and flushes `progress.jsonl` during
initialization, integration, assessment and export. It does not schedule physical
steps or mutate solver state. Work counters may include an unfinished trial;
committed rows and their accepted times/dt remain authoritative. Records are
observational snapshots, not atomic full solver checkpoints.

Each record defaults to `complete: false`; only a successful assessment and
export produces `acceptance.json`. Failures additionally write `incomplete.json`
when signal handling is possible. SIGKILL can leave only the earlier flushed
progress records. Use a fresh output directory and an outer process-group timeout
with a kill grace period. POSIX phase alarms independently bound initialization
(30 s), integration (explicit argument), assessment (30 s), export (90 s
by default, or an explicit predeclared `--export-limit-s`) and final summary
writing (30 s).
`--probe-duration-s` integrates a short prefix of a graph built for the original
scenario horizon; identity records both durations and the block-event count.
It is a diagnostic probe, not an annual result.

The integrated daily performance gates pass, but do not cover the annual graph's
8,759 separate hourly events. A first annual screening attempt was stopped
before its fixed budget because the same winter intervals were much slower.
The cause was reproduced on a single day with unchanged physics and identical
energies. No further annual stage or merge was performed in that acceptance. Historical
implementation references remain available.

C3h.3a uses one native PathSim `ScheduleList` for the union of known routed
input/weather epochs. The heat-supply coordinator and modular solar control use
the same small factory (`input_events.py`); periodic controller ticks and the
already bounded legacy weather schedules stay native `Schedule` objects. Native
estimation, event localization and reset remain PathSim's responsibility. The
final callback disables an exhausted list through `off()` to avoid 0.32.1's stale
last-time estimate; native reset reactivates it. No independent scheduler or
mutable provider cursor is introduced. See [performance](performance.md#native-input-event-scaling-c3h3a)
for measured invariance, explicit future-graph regression and limitations.

### Replay presentation components

The React/SVG viewer remains an offline consumer of accepted result exports.
`Environment.tsx` owns deterministic scenery; `plant-components.tsx` owns local
collector, boiler and building silhouettes. `storage-components.tsx` shares native
water-profile bands between storage shapes. `Flow.tsx` renders signed flow
animations, and `PlantConnections.tsx` binds the bounded routed plant's saved
exchanges to presentation paths. Physical model selection remains independent of
storage silhouette: a mixed buffer uses one uniform band; TES-1D uses only saved
layer temperatures. Layer thickness metadata, when present, is exported in the
same top-to-bottom order as the channels. Missing geometry uses equal schematic
bands; missing temperatures use the shared missing-data hatch. No model changes
or solver work are introduced by replay.

`tempelhof-layout.ts` owns manual positions, dimensions and waypoints.
`geometry.port` transforms normalized local ports; `geometry.route` inserts
orthogonal bends between manual anchors. It does not avoid obstacles or route
crossings automatically. For example, position another cylinder with
`const tank = {x: 900, y: 380, width: 52, height: 130}`, obtain its upper left
connection using `port(tank, [0, 0.15])`, and connect it with
`route(sourcePort, port(tank, [0, 0.15]), [[880, 350]])`.
Render `CylinderStorage` with that box and channels/temperatures read through
`value(replay, componentId, channel, time)`. Add a binding in the bounded
connection adapter using the exported physical exchange; layout alone must not
create a physical connection.

The Tempelhof scene still supports one pit, one buffer and aggregated fields,
boilers and consumers. Its connection adapter uses exported roles, routing mode
and buffer charge ownership, rather than recompiling ideal-exchanger connection
records into a pressure network. It is not a general topology renderer. Other
assemblies require an explicit presentation adapter. Current scenery and labels
remain Tempelhof-specific; automatic layout and routing are outside this scope.

The optional `solar_coverage_fraction` replay metric is calculated offline from
the shared `heat_origin.assigned_network` single-source plant assignment, divided
by delivered plus unmet heat since the first exported sample. Direct solar and
assigned store discharge count as delivery, including initial stored heat. Pooled
origin inventories remain separate diagnostics. Coverage is unavailable without
a valid single-source assignment or positive demand. The browser does not infer coverage from solar
production or storage charging. Integrating a changed plant-assignment convention
must update the exporter together with its underlying saved accounting contract.

### Active pellet-buffer charging

The optional `buffer_cascade.active_buffer_charging` policy adds the conservative
buffer charge capability to the modulation request of boilers selected for
residual network demand. It never selects an additional stage for charging.
Running units retain an unfinished charge cycle after demand falls, subject to
minimum output absorption, availability and safety. Existing configurations default
to the previous surplus-only policy. Startup reserve covers the configured boiler
startup horizon plus the attempted interval; it assumes the observed residual
load persists and cannot guarantee supply after an unforeseen load step.

`BufferObservation.temperature_k` describes delivery capability;
`charge_progress_temperature_k` describes the charge sensor and defaults to the
delivery temperature. The mixed-tank adapter explicitly supplies the same value
for both. No stratified-buffer implementation is added. Charge/discharge powers
remain conservative physical adapter capabilities and are mutually exclusive.

In the active routed policy, direct solar precedes PTES, then the pellet buffer
and boilers. PTES may preheat the network return below the supply setpoint;
downstream sources provide the remaining lift. Existing exchanger temperature
margins and physical capability limits still apply. Solar routing and PTES
charging are unchanged: feasible direct supply has priority and surplus charges
PTES under the existing conditions. The bounded hydraulic layout determines
feasible partial contributions; no new solar mode or hydraulic solver is added.

### Load-dependent buffered dispatch

The optional `buffer_cascade.load_dependent_dispatch` policy supersedes active
fast charging when both flags are set. Its input is the regenerative residual
before buffer discharge, including the remaining temperature lift after PTES
preheating. An exact exponential held-input filter and debounced power hysteresis
select low-load (0) or continuous modulation (1). Candidate filter/timer memory
commits with the existing controller transaction; rejected trials cannot age it.
Mode changes alone do not command a boiler transition.

Low load uses stable minimum output and charges only the surplus. Continuous
operation requests residual plus `buffer_kp_w_per_k` times the difference between
`buffer_target_temperature_k` and the independent charge-progress sensor.
Negative corrections allow discharge. Stage selection uses immediate demand and
usable startup reserve independently of this correction, preventing extra stages
solely for charging. Flow, inventory and absorption limits, minimum run/off times,
availability and boiler startup physics continue to apply. A load step above
minimum output bypasses the low-load minimum-power target. The mixed buffer's
physical adapter supplies conservative capabilities; no stratified model or new
scheduler is introduced.

`routing.boiler_dispatch` in accepted interval rows exposes mode and transition
reason, raw/filtered residual, target/error, correction/request/actual power,
per-unit dispatch reasons and usable reserve. These are controller diagnostics,
not integrated heat exchanges. The lead boiler CSV also exports numeric dispatch diagnostics with a
`dispatch_` prefix. Textual reasons remain in runtime interval results.

### Thermal diagnostic channels

`thermal_metrics.py` contains pure NumPy state observations, while
`thermal_reporting.py` binds accepted exchanges and reduces native calendar
periods. Neither module depends on PathSim, physical model internals or control.
`modular_results.py` maps committed observations once into a `ResultBundle`;
`runtime_thermal.py` provides pure evaluation and a compatibility accessor.
Diagnostics and export share native arrays and actual model layer volumes.
`PlantRuntime.run()["thermal_metrics"]` supplies
component metadata and calendar summaries without writing detailed CSV files.
Accepted-step recording remains mandatory; no alternate scheduler or integration
path is introduced. Export reuses these arrays. Saved-run loading uses the same
functions and actual saved layer volumes, with geometry-derived fallback for old
archives. No physics is calculated in the viewer.

Storage energy, usable heat, exergy and capacity are endpoint states. Collector
and circuit energies and pump counters are cumulative interval exchanges.
Storage efficiencies use discharge divided by charge minus inventory change,
with explicit undefined-period reasons. Signed and cumulatively absolute coupling
errors remain separate. Calendar edges split cumulative accepted exchanges;
component and combined efficiencies are energy ratios. Plot reduction and replay
sampling cannot change these reports. Replay collector efficiencies use the ratio
of bin energy to bin incident energy, not the arithmetic mean of native ratios.
Discrete operating states preserve native transition edges.

`scenario.thermal_diagnostics` selects per-storage references, thresholds and an
optional network component supplying variable supply/return temperatures. Schema
0.2 uses °C field names for absolute references; thresholds explicitly use Kelvin.
References and actual layer volumes are saved with the results. Different storage
references prevent incompatible extensive state sums. `thermal_metric_display`
selects replay channel lists per component; an empty list hides a group and
`soc_bar` adds an optional SOC meter. Browser controls also toggle individual
metrics, groups and all diagnostics. Existing configurations retain defaults.

The eight thermal diagnostic families now feed the P1 shared diagram selection
for both renderers, with separate semantic panels and physical units.
The historical Plotly diagnostic API remains available for compatibility.
State-statistic objects declare `statistic_kind: state_summary`, allowing the
portable unit boundary to convert their named numeric statistics consistently.
See [formulas, configuration, validation and application limits](c5d_solar70_reference_comparison.md#thermal-diagnostic-extension).


### P2 plot time and event contract

Plot preparation coordinates selection within each component's native grid,
reserves mandatory observed events and missing-data boundaries, and reports
budget overflow. Different component grids are not interpolated. Prepared
interval curves carry explicit native starts and ends; both renderers draw
separate selected segments with gaps for omissions. `x` retains its compatibility
selection envelope and is not the authority for interval duration.
Calendar coordinates are a rendering transform of native seconds and the saved
time reference; fixed-MEZ synthetic years are labeled explicitly. Single native
observation hover prevents nearest-time aggregation across intervals. Native
accounting and saved archives remain independent of plot reduction. See
[plotting](plotting.md#reduction-and-timing-semantics) for limits and provenance.


### Shared result consumers and export demand (P3)

Scenario `result_export` selects `full` (compatible default), `selected`, or
`summary`; CLI export fields override configured fields independently of the
`result_plots` consumer request. `summary` writes native accounting, convergence
information, configuration/manifest and physical restart, without CSV histories.
`selected` adds the intersection of requested component, semantic group and
channel selectors. Native CSV resolution is the default. Optional `max_points`
uses the existing P2 coordinated reducer for endpoint states only; interval means
and cumulative energies require native output. Reduced exports retain original
accepted dt observations, native extrema, counts and reduction provenance. Their
rows do not form a complete accepted grid. Readers reject full-resolution claims
and never reconstruct accounting or rates from those reduced rows.

`prepare_routed` / `prepare_common` own accepted-row-to-native-trace mapping.
`ResultBundle` shares those arrays with pure thermal/calendar accounting, portable
writers and independent `ResultSource` consumers. Physical ledgers remain the
accepted exchanged energies; presentation reductions never feed balances. Native
thermal report channel scope and actual layer volumes are preserved. This
keeps runtime/export mapping under one owner. `result_source` owns trace and
reader types, and replay no longer imports a rendering module. Renderer
registration remains outside the demonstrated two-renderer scope; curve
preparation still belongs to the presentation layer.

For reduced export profiles, routed/supply observations and reference-storage
profiles use a process-owned temporary journal rather than resident row trees.
The routed/supply barrier stages serialization and I/O during read-only
preparation, then publishes an offset only during installation. A later
preparation failure leaves staged bytes invisible to consumers. Native rejected
solver trials never publish records. Reset closes the previous journal; garbage
collection/process exit closes remaining temporary files. This is observation
storage, not a scheduler, checkpoint format or recovery transaction manager.
Native PathSim accepted times/dt and physical state ownership are unchanged.
The synthetic thermal-loop scope can also spool its native observations.

Recording holds one observation plus an eight-byte index per accepted record.
Post-run preparation transposes a journal once to compact columns and computes
reports once; it still has O(native points × channels) temporary arrays. This is
not a constant-memory multi-year reporting engine. Full retains its compatible
resident row history and raw interval JSON. Summary/selected do not serialize raw
routed histories; summary strips legacy reference histories while preserving
final water/soil profiles. No automatic spin-up, controller checkpoint, new
animation interval or video format is introduced. An independent source selection
can supply future animation consumers; existing full-archive replay is retained.
See [export/plot usage](plotting.md#export-profiles-and-direct-plots-p3) and
[measurements and remaining limits](performance.md#shared-result-processing-p3).
