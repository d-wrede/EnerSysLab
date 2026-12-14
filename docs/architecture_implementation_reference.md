> Transitional reference: complete integrated architecture before consolidation
> (C3g.2, C3h.1 and C3h.2). Original headings and implementation notes follow.
> [Current architecture](architecture.md), [methods](numerical_methods.md) and
> [accuracy](numerical_accuracy.md) take precedence; this snapshot is not a second
> maintained architecture. Historical statements retain their original scope.

# Architecture — Modular Energy-System Simulation & Control

**Status:** Draft / Architecture proposal v0.1
**Date:** 2026-12-05
**Working name:** EnerSysLab (final project/package name pending)
**First application:** Schloss Tempelhof, Kreßberg — solar thermal, seasonal pit thermal energy storage (PTES), biomass boiler and heat consumers.

## 1. Purpose and scope

Build an extensible, Python-first, open-source environment for **dynamic modeling and simulation of coupled energy systems** and for **developing control algorithms that can subsequently run in real installations**. A separate experiment/optimization layer will dimension equipment (e.g. PTES volume, collector area, boiler capacity) using simulation-based optimization such as CMA-ES.

The platform is not primarily an economic-dispatch LP/MILP framework. Unlike a priority-ordered dispatcher, it must permit independent and hierarchical local controllers, dynamic plant state, and physically meaningful exchange between components.

**Initial scope:** thermal systems, especially water circuits and PTES. Electrical components, detailed hydraulic network solving (pandapipes), FMU/Modelica and multi-energy networks are architectural extension points, **not v0 requirements**.

### Development priorities and architectural principles

In priority order, preserve physical suitability, safety and independently checked
conservation; meet application-relevant engineering accuracy; then reduce numerical
work and support reuse. EnerSysLab is an engineering simulation framework, not a
high-precision numerical reference solver.

Schloss Tempelhof and Solar-70 are first applications of a reusable framework for
different energy systems. They must not become permanent installation-specific
architecture foundations. New applications should preferably configure registered,
reusable components and controllers in YAML; new physical capabilities may require
new Python implementations. Extend architecture for demonstrated needs, without
speculatively implementing arbitrary future requirements.

1. **Configuration first:** YAML composes installations; Python implements and
   registers reusable capabilities. Validate configuration before execution.
2. **Composition:** prefer composition and shallow interfaces over inheritance
   and installation-specific specialization.
3. **Separation:** plant design and topology, physical models, controller
   configuration, scenario data, runtime state, numerical execution and reporting
   have separate responsibilities. Domain models remain independent of PathSim
   and hardware I/O.
4. **Independent choices:** component model fidelity and control strategy are
   selected independently, subject to explicit physical port semantics and
   capability contracts; no controller may assume hidden simulation internals.
5. **Logical versus numerical structure:** component identities and physical
   connections are distinct from explicit numerical execution groups. Grouping
   must preserve exchange semantics, state ownership and independent balances.
6. **Shared control:** reuse controller implementations in simulation and future
   real deployments through separate I/O adapters. Independent safety and hardware
   interlocks remain required in real installations (section 7).
7. **Proportionate methods:** choose the simplest sufficiently accurate method,
   reuse established libraries and justify numerical complexity (sections 3, 10
   and 12). These principles do not require new generic infrastructure.
8. **Auditable evidence:** preserve reproducibility, explicit assumptions,
   limitations, conservation checks and accepted-step timing.

### Development and documentation scope

Prefer small, working, reviewable steps. Where practical, commission feasibility,
implementation and extensive validation separately. Reuse existing models, tests
and investigations; use focused synthetic tests and a few representative scenarios.
Large benchmark matrices need a concrete open decision. Annual runs, sensitivity
studies and extensive convergence analyses need a corresponding evidence need.
If work grows unexpectedly, conclude with a working intermediate state and explicit
limitations rather than expanding into unrequested architecture development.

[AGENTS.md](../AGENTS.md) contains compact binding development rules. This document
holds long-term architecture, technical responsibilities, interfaces and rationale.
Detailed implementation accounts and investigation results should go into separate
linked documents. Existing implementation notes below retain their stated historical
scope and limitations; proposals are not claims of implemented runtime capability.

## 2. System terminology

| Term | Definition |
| --- | --- |
| **Plant / EnergySystem** | Topology of physical components, ports and connections; no controller-specific scheduling rules. |
| **Component** | Functional asset such as thermal storage, boiler, solar field, pipe, pump, valve or heat demand. |
| **Model** | A selected physical/numerical representation of a component (`mixed_tank`, `water_1d`, etc.). |
| **Port** | Typed interface with physical quantity semantics, medium, orientation and units. |
| **Connection / Junction** | Topological connection. A junction enforces appropriate continuity, mass/energy balances and medium mixing as defined by its network physics, not merely signal forwarding. |
| **Controller** | Mapping from observations and internal controller state to actions and a new controller state. |
| **Supervisor** | A controller that provides mode selection, setpoints or enable signals to local controllers. |
| **Scenario** | Weather, demand, simulation period, initial conditions, controller settings and solver options. |
| **Simulation state** | Evolving physical, controller, numerical and event states; separate from immutable design parameters. |
| **Experiment** | Reproducible run or collection of runs varying scenarios, controllers or design variables. |
| **Adapter** | Integration code translating an external library's API, units and state lifecycle into the project's model contract. |

A **pipe is a physical component**, not a bus. A thermal/hydraulic junction is not automatically equivalent to an oemof energy balance. Energy conversion, pressure loss and transport delay must belong to physical models/network solvers.

## 3. Logical architecture and dependency directions

```text
Installation YAML       Scenario YAML         Experiment / Design parameters
        |                       |                         |
        +-----------------------+-------------------------+
                                |
                  Schema validation / registry
                                |
              Immutable system + scenario configuration
                                |
             System builder (ports, topology, controllers)
                                |
         +----------------------+----------------------+
         |                      |                      |
 Physical model APIs     Control APIs          Data-provider APIs
         |                      |                      |
 Native / external     Local / supervisor     Weather / Demand
 model implementations       controllers        prepared data
         |                      |                      |
         +----------------------+----------------------+
                                |
               PathSim integration / execution adapter
                                |
         PathSim numerical engine: time, integration, events,
            supported algebraic loops, checkpoints
                                |
                  Results + diagnostics + metrics
                                |
                   Reports / design optimization

Production control runtime: same controller implementations
                         + live measurement/actuator adapters
                         + independent safety layer (no PathSim required)
```

**Non-negotiable direction:** `core` does not import concrete models; control packages do not depend on PathSim; native physics models do not import PathSim. The PathSim integration depends on the domain contracts and builds PathSim blocks. External adapters are optional dependencies. Real-time I/O and safety are separate from physical simulation.

### PathSim first and justified numerical reuse

PathSim remains the central simulation engine and preferred owner of time,
numerical integration, step-size control, events, controller sampling, step
acceptance/rejection and suitable native algebraic loops. The integration layer
builds its graph. This does not require routing every physical calculation through
a native loop. Permitted and encouraged exceptions are:

- Direct analytical calculations for suitable physical equations.
- NumPy/SciPy for appropriate algebraic and numerical subproblems.
- Explicit numerical execution groups when native loop resolution is demonstrated
  to be unsuitable or inefficient.
- Specialized external models with their internal solvers, especially TES-1D.
- Minimal transactional adapters and interval coordination required by external
  model contracts, preserving PathSim's scheduling and acceptance ownership.
- Established external optimization libraries for plant and controller optimization.

Justify exceptions by physical suitability, robustness, measured performance or
necessary external contracts. **Do not introduce a second general simulation
engine, scheduler or self-developed generic numerical solver.** An execution group
is a bounded numerical subproblem, not an alternative outer simulation engine.
See the [C2a evidence](execution_groups_investigation.md),
[group contracts](execution_groups_contract.md),
[C2b builder](modular_builder_c2b.md) and
[C2c coupling limitations](solar_tes_c2c.md). These studies support explicit choices;
they do not establish a universally superior coupling strategy.

## 4. Configuration-first design

A complete installation is assembled from YAML **from the first iteration**. Use Pydantic (or equivalent) for structural validation and convert parsed values to canonical SI quantities before numerical execution. Configuration should be schema-versioned and support references to registered model types, not arbitrary import/eval expressions.

Suggested separation:

```text
projects/schloss_tempelhof/
  plant.yaml           # components and connections
  controls.yaml        # controllers and ownership of actuators
  scenarios/
    try_typical.yaml   # weather, demand, runtime, initial state
    cold_winter.yaml
  design.yaml          # optimizable parameters, ranges and objectives
```

The plant YAML contains **physical design and topology**. Scenarios contain **exogenous inputs and initial states**. Design-study overrides are applied to a fresh, validated model configuration; they must never mutate a shared live simulation.

Example **conceptual schema**, not yet guaranteed executable:

```yaml
schema_version: '0.2'
components:
  ptes:
    kind: thermal_storage
    model: mixed_water_tank
    parameters:
      volume_m3: 5000
      ua_w_per_k: 250
  collectors:
    kind: solar_thermal
    model: simple_collector
    parameters:
      aperture_area_m2: 1000
  boiler:
    kind: heat_generator
    model: biomass_boiler_simple
    parameters:
      nominal_heat_power_kw: 500
  load:
    kind: heat_consumer
    model: prescribed_heat_demand
connections:
  # Real ports and circuit components must be explicitly specified.
  # Shown here only as an example of identity-based connection syntax.
  - {from: collectors.outlet, to: ptes.charge_in}
```

**YAML alone does not establish hydraulic correctness.** A runnable plant must define return paths, any required flow drivers, media and appropriate junctions. The initial prototype may use idealized fixed-flow circuits and explicit assumptions, but missing return connections should be flagged.

### Implemented configuration subset (schemas 0.1 and 0.2)

`examples/thermal_loop/plant.yaml` and `scenarios/synthetic.yaml` are validated
with `uv run enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml`.
The scenario's `plant` reference is resolved relative to its own file. Both
documents use the string `schema_version: '0.2'`; legacy `0.1` documents
remain supported independently for plant, controls and scenario. The plant owns media,
components and directed `from`/`to` port connections; the scenario owns
`duration_s`, component-scoped `initial_state` and constant `inputs`.

`enersyslab.config` registers configuration contracts for `mixed_water_tank`,
`prescribed_mass_flow`, `ideal_heat_source` and `prescribed_heat_demand`.
Each contract specifies its kind, parameter schema, inlet/outlet paths, required
initial state and inputs. Units are explicit suffixes on numeric fields;
unsupported fields and versions, nonfinite values, invalid ranges, unknown
models and incompatible component kinds are errors.

Schema `0.2` expresses absolute temperatures as `*_deg_c` (including
`heating_limit_deg_c`, controller limits, ambient and initial temperatures,
and stratified `temperatures_deg_c` profiles) and thermal powers as `*_kw`
(`nominal_heat_power_kw`, `base_demand_kw`, `heat_power_kw`, `heat_demand_kw`).
Fuel startup energy uses `start_energy_kwh` (e.g. 5 kWh, internally 18 MJ).
Use exactly one field per quantity; legacy K/W/J names in these sections are
rejected for `0.2`, including mixed or duplicate unit representations.
Temperature differences such as `proportional_band_k`, mass flow, volume,
specific heat, conductances and solver step sizes retain their existing units.

`VersionedContract` normalizes these inputs centrally before physical validation:
`T_K = T_deg_c + 273.15`, `P_W = 1000 * P_kW`, `E_J = 3_600_000 * E_kWh`.
The validated configuration uses
the existing canonical `0.1` SI contract, so serialization and repeated runtime
validation never convert twice. Domain models and in-memory result APIs keep SI.
The saved manifest stores plant, controls and scenario in schema 0.2 input units,
plus paths and SHA-256 hashes of original files for provenance.

### Units at input and output boundaries

Human-authored configuration, prepared input files and saved simulation results
use common engineering units. Conversion belongs exclusively at the boundaries;
physical models, controller calculations, accepted-step recording and conservation
checks continue using SI. New fields must follow this policy, with explicit unit
suffixes; do not introduce independent conversion factors in models or renderers.

| Quantity | Configuration / portable output | Internal numerical unit |
| --- | --- | --- |
| Absolute temperature, including nested water/soil profiles | °C (`*_deg_c`) | K |
| Thermal power | kW (`*_kw`) | W |
| Energy, startup fuel, balance residual and tolerance | kWh (`*_kwh`) | J |
| Annual energy summaries and energy plot axes | MWh | J |
| Cumulative irradiation | kWh/m² | J/m² |
| Temperature difference / deficit | K (no offset) | K |
| Irradiance, heat-transfer and material coefficients | W/m², W/K, W/(m² K), J/(kg K), etc. | same |
| Native solver times and accepted step sizes | s | s |

`enersyslab.units` owns reversible factors, absolute-temperature offsets and
field-name conventions. `config.VersionedContract` uses its explicit input-field
allowlist and performs strict physical validation after normalization. Schema 0.1
SI YAML remains readable; schema 0.2 rejects old and duplicate representations,
including `start_energy_j`. Compound material units remain conventional: a heat
capacity in J/(kg K) is not an energy inventory in joules.

`results.write_trace`, `write_result_json` and `write_manifest` convert copies
at export, including channel metadata and nested layer/ground references. New
result files declare `result_version: "2.0"`; CSVs use °C/kW/kWh and balance JSON
converts both residuals and tolerances without changing pass/fail decisions.
Manifests serialize reusable schema 0.2 configuration. Restart YAML uses °C.
`plotting.load_run`, `results.read_trace` and `read_result_json` expose SI to
analysis code, accepting version 2.0 and legacy SI results (version 1.0 or
unversioned). Plots use the same conversion registry; total energy axes may use
MWh. The replay version 1.0 JSON remains an internal SI transport contract for
the viewer, which presents °C/kW/MWh. Runtime channel names in the model and
integration descriptions below refer to the SI API; portable version 2.0 file
names and values use the boundary mapping above.

Prepared weather CSVs use `temperature_deg_c`, preserving hourly irradiation
in W/m² and all source/timestamp provenance. Demand CSVs use `demand_power_kw`,
`supply_temperature_deg_c` and `return_temperature_deg_c`. Both readers still
accept complete legacy SI column sets; mixed or duplicate unit columns are
rejected. Existing local inputs/results are not rewritten implicitly.

All required water ports must have exactly one compatible outlet-to-inlet
connection. Every closed path must have a prescribed flow driver; multiple
drivers on one path must prescribe equal mass flow. Missing supply/return
connections, unknown endpoints, duplicate connections, incompatible media and
invalid scenario references are errors. No general implicit branches or junctions are supported. The weather runtime's
explicit `mixing_bypass` pump assembly below is a reduced hydraulic subcircuit. These checks cover configuration consistency. The prescribed-flow runtime below
implements physics, integration and conservation checks for these four models;
the weather-driven extension below adds local controllers; hydraulic solving remains future work.

### Implemented mixed-water runtime

`enersyslab.models.MixedWaterTank` is an immutable parameter object exposing pure
`powers(T, streams, T_ambient)` and `derivative(T, streams, T_ambient)` functions.
A stream is `(mass_flow_kg_per_s, inlet_temperature_k)`. For constant density,
specific heat, volume and conductance:

```text
C = rho * V * cp
Q_flow = sum(m_dot_i * cp * (T_in_i - T))
Q_loss = UA * (T - T_ambient)
dT/dt = (Q_flow - Q_loss) / C
```

Each inlet has an equal outlet flow at tank temperature, so mass and volume
remain constant. Loss is signed: surroundings can also heat the tank. There is
no stratification, wall capacity, phase change or pressure model. Physics imports
neither PathSim nor NumPy. The analytical constant-inlet solution is available
as a reference, including the zero-flow/zero-loss limit.

`enersyslab.simulation.build_simulation` revalidates plant and scenario, propagates
prescribed flow around each port path, and creates PathSim blocks and connections
from component IDs and YAML topology. Tank state belongs exclusively to a PathSim
ODE block. Its three states are temperature, integrated net stream energy, and
integrated signed loss energy. Rejected trials therefore roll back all three;
the domain object has no mutable committed state. Pumps pass temperature through;
ideal heaters/loads apply `T_out = T_in + Q/(m_dot*cp)`. Loads extract their full
prescribed demand. `required_supply_temperature_k` is a reference requirement,
not an enforced thermostat or feasibility guarantee in this ideal-demand subset.
This runtime does not restrict extraction or report unmet demand.

PathSim is pinned to **0.32.1** (MIT) in `pyproject.toml` and `uv.lock`. It owns
time, adaptive RKBS32 integration, trial rejection and scheduling. Scenario
`solver` options default to `initial_dt_s: 60`, `max_dt_s: 600`,
`absolute_tolerance: 1e-8`, and `relative_tolerance: 1e-8`. Absolute tolerance
applies in each state channel's units (K or J); relative tolerance is dimensionless.
External stratified interval coupling independently uses
`solver.coupling_temperature_tolerance_k` (finite, strictly positive, default
`1e-10 K`). The optional `solver.coupling_enthalpy_tolerance_w` is either null
(default, disabled) or finite and strictly positive. When enabled it adds the
condition `max_i(abs(m_dot_i * cp_i * residual_temperature_i)) <= tolerance_w`
to the temperature test, including both stores in the four-outlet solve.
Inactive outlets have zero enthalpy weight, but still satisfy the temperature
test. These options apply to both routed and single-store stratified runtimes;
they do not change PathSim LTE tolerances or any conservation acceptance gate.
The initial step is capped at maximum step and duration. Inputs are constant for
the entire run. Calling `Runtime.run()` starts a fresh run from initial state.

`enersyslab simulate <scenario.yaml> --output <directory>` writes one
`<tank_id>.csv` per tank and `energy_balance.json`, and prints a compact summary to stdout.
CSV columns are `time_s`, `dt_s`, `mean_temperature_deg_c`, `flow_energy_kwh`,
`loss_energy_kwh`. The initial condition has `time_s=dt_s=0`; every subsequent row
is a completed accepted step, with its actual dt passed to the recorder.
There is no uniform resampling. The balance is
`residual = C*(T_final-T_initial) - E_flow + E_loss`. Acceptance tolerance is
`1e-3 J + 1e-8 * max(abs(delta_E), abs(E_flow), abs(E_loss))`. A failed balance
makes the CLI return status 1. Energy integrals use the same RK stages as the
physical state, rather than endpoint power times dt. The small residual checks
conservation; a separate analytical trajectory comparison checks accuracy.

The [Scope documentation](https://pathsim.readthedocs.io/en/latest/modules/pathsim.blocks.scope.html)
specifies `sampling_period=None` by default, sampling every simulation timestep.
The pinned implementation samples initially and after successful steps, following
rollback on failure. `AcceptedScope` retains this default and records the passed
dt (normalized to zero for the initial condition). `test_simulation.py` connects
a plain default Scope alongside this recorder, wraps the pinned `_timestep` to
independently observe accept/reject outcomes, and checks exact sample counts,
timestamps, dt, temperatures, and restoration after rejection. A synthetic
UA=2000 W/K case starting with dt=3600 s and 1e-9 tolerances produces 577 accepted
steps and 6 rejections in the pinned environment. Only 578 rows, including the
initial condition, are recorded. This regression intentionally depends on the
pinned solver lifecycle and must be rerun when upgrading PathSim.

The public thermal-loop example has constant net heating `P=6000-4000=2000 W`.
Its closed-loop inlet temperatures follow the tank, so its analytical solution
is `T = T_ambient + P/UA + (T0-T_ambient-P/UA)*exp(-UA*t/C)` for UA>0.
Tests compare every recorded temperature with this expression (absolute error
at most 2e-6 K), exercise inlet enthalpy physics independently, and change only
YAML volume from 1 to 2 m³. See the example README for reproducible outputs.

## 5. Stable contract A — physical ports and connections

A port contract must specify:

- **Identity:** unique component ID, stable port name and port kind.
- **Domain and medium:** electrical, thermal-fluid, signal, etc.; water/air/gas identity and compatible properties.
- **Quantities:** typed variable names and their physical units; SI internally.
- **Direction/sign:** explicit convention for positive mass/energy flow; bidirectional flow must be supported where meaningful.
- **Semantics:** which variables are across (e.g. pressure), through/flow (e.g. mass flow) and transported/stream (e.g. specific enthalpy). Temperature is a thermodynamic state/property; it must not be blindly equated at mixing junctions.
- **Cardinality and connectability:** acceptable peers, multiple connections only through explicit junctions where appropriate.
- **Boundary conditions:** which quantities are given and which are solved by the connected physical network; detect over-/under-specification.
- **Model capability:** whether pressure/heat losses, mixing, fluid state and dynamic transport are actually computed or assumed.

**Thermal-fluid v0 (water):** mass flow [kg/s], temperature [K], specific enthalpy [J/kg] when needed, medium ID; pressure [Pa] is reserved for later hydraulic solving. We will not claim to solve hydraulics if flow is prescribed.

**Signal/control port:** numeric, boolean or enumerated signal with unit, timestamp, validity and discrete/continuous sampling semantics.

**Electrical future:** an AC network needs voltage, complex current/power, phase/frequency/network topology; it cannot be faithfully represented by a generic `power_kw` bus for every purpose. pandas/pandapower adapters are postponed.

**Acceptance checks:** known units, compatible medium, matched endpoints, required ports connected, no illegal direct multiple ownership, and conservation/mixing tests appropriate to the model fidelity.

## 6. Stable contract B — model and state

Separate the **functional component identity** (`thermal_storage`) from the **model implementation** (`mixed_water_tank`, `stratified_water_1d`, `packed_bed_air_1d`). Different models may share function without sharing media or port compatibility.

Model metadata should include:

- `kind`, `model_id`, `model_version`, `adapter_version`, source/license reference.
- Parameter schema (units, ranges), exposed ports and outputs.
- Capability flags, e.g. `stratification`, `variable_inlet_height`, `thermal_losses`, `hydraulic_pressure_drop`, `dynamic_transport`, `rollback`, `internal_substepping`.
- Validity/assumptions, validation evidence and known limitations.
- Required inputs, internal physical state and any internally maintained numerical state.
- Deterministic initialization/reset and state snapshot/restore (including random generators and hidden solver state where applicable).

**Minimum conceptual runtime protocol** (not an immutable Python method signature):

```text
initialize(config, initial_state) -> state
observe(state) -> outputs
advance(state, inputs, dt) -> candidate_state, outputs
snapshot(state) -> snapshot
restore(snapshot) -> state
```

Snapshot/restore denotes state isolation and rollback capability, not a requirement
for a full deep copy on every evaluation. Use the smallest safe mechanism supported
by the model contract; existing adapters' documented full-copy behavior remains
unchanged until an implementation change proves equivalent isolation.

For ODE-capable models, derivative/residual evaluation may be a more natural API than `advance()`. The PathSim adapter selects the appropriate lifecycle and commits physical state **only after an accepted integration step**. Rejected steps and trial evaluations must not leave mutations in the committed model state.

**Internal canonical units:** SI; presentation units may use °C, kW, MWh etc. Source data and YAML values must declare/establish units explicitly. No unit-handling libraries inside the hottest solver loops.

**Fidelity contracts:** The v0 `mixed_water_tank` accepts fluid mass flow and inlet temperature and computes enthalpy/heat exchange internally; it is not merely a heat-power accumulator. It represents mass/volume and energy conservation under an explicit constant-mass assumption and fixed-density approximation; it does **not** represent thermal stratification or inlet-height effects. A detailed 1D model supports additional capabilities without forcing all models to implement them.

## 7. Stable contract C — control software shared by simulation and production

Local controllers (solar differential temperature, buffer charging, heat supply, boiler modulation) and optional supervisory controllers operate on explicit observations and commands, **not by importing the plant simulation**.

Conceptual control transition:

```text
compute(observation, setpoints, controller_state, dt)
    -> commands, new_controller_state, diagnostics
```

Contract requirements:

1. Stable named observations, units, timestamps, quality/staleness flags and missing-data behavior.
2. Stable named commands with units, valid ranges, allowed modes, rate limits and ownership.
3. Explicit sampling schedule and state for hysteresis, integrators, timers, anti-windup and minimum on/off duration.
4. Deterministic replay and snapshot/restore of controller state.
5. Exactly one controller ultimately owns a physical actuator; supervisors change modes, constraints or setpoints rather than writing to the same actuator concurrently.
6. Controllers cannot rely on system time, network access or PathSim internals to compute their results.
7. A real-time integration layer provides live measurements and dispatches commands; **hardware safety, hard interlocks, watchdogs and fallback operation remain independent** from the optimization/controller code.
8. MPC and RL are future interchangeable control modules. Their plant prediction/model and training runtime may be separate from the operational controller.

**Control terminology:** `control` covers both open-loop Steuerung and feedback Regelung; use `controller` for software controllers and `supervisor` for supervisory coordination.

## 8. Input data and demand models

Two processing stages are distinct:

**Offline preprocessing** reads DWD TRY or real weather series and heat consumption data, handles time zones/stamp conventions, unit conversion, quality checks, solar geometry (e.g. pvlib), and optional generation of heating demand + required supply-temperature series.

**Runtime providers** (`WeatherProvider`, `DemandProvider`) expose prepared exogenous signals at simulation times and implement declared interpolation/holding policies. Providers are inputs and should not be coupled to PathSim internals. `ProfileDemand` replays prescribed demand; `DynamicDemand` may later represent building heat capacity, indoor temperature and a thermostat.

Requirements:

- Preserve original hourly data and source provenance.
- Temperature may be interpolated linearly; hourly-average solar irradiance should initially be held/integrated so incident energy is conserved, rather than naively resampled.
- Required supply temperature, actual delivered supply temperature and unmet heat demand must remain separate.
- Hot-water and space-heating demand may be separate series, aggregated initially if appropriate.
- Weather scenarios for the Tempelhof location: representative TRY, cold-winter/stress TRY, and later multi-year real sequences where available.

### Implemented offline TRY and weather provider contract

`enersyslab import-try <source.dat> --output <directory>` validates the supplied
DWD TRY2015/2045 17-column ASCII format offline and writes `weather.csv` plus
`metadata.json`. It requires an ordered complete 8760-hour non-leap year;
duplicates, missing hours (including edges), changing grid coordinates and
invalid numeric/calendar values are errors. Source checksum, header, location,
DWD attribution, handbook reference, units and time policies accompany the data.
No dependencies were added. Local originals and prepared site data remain ignored.

The CSV uses seconds since January 1 00:00 MEZ of an abstract 365-day year,
fixed UTC+01:00 without DST. Source HH=1..24 labels the **end** of the preceding
radiation hour, represented by explicit half-open `[start, end)` intervals.
DWD's July 2017 handbook (printed pp. 6, 8, 10) places temperature at HH minus
30 minutes, so CSV temperature timestamps are interval centres. Temperature is
stored as `temperature_deg_c`; the provider converts °C to K on loading.
B and D remain direct and diffuse **horizontal** W/m². B is not DNI.

`enersyslab.weather.WeatherProvider.from_csv(path).at(time_s)` returns an immutable
`Weather` value. The provider has no PathSim imports or advancing runtime state.
It linearly interpolates temperature between sample centres, holding the first
and last sample over the outer half hours. This endpoint assumption avoids
inventing neighbouring data. Radiation is constant within each hourly interval
and right-continuous at transitions, preserving each component's hourly integral
under subhour partitioning. Coverage is `[0, duration_s)`; outside queries,
including the final endpoint, fail. There is no implicit yearly wrap.

The original thermal-loop scenario continues to use constant inputs. The
weather-driven runtime now uses the extension below, with integration regressions
covering hourly boundaries, rejected trials and final-endpoint handling.

### Implemented weather-driven thermal system (schema 0.1 extension)

`projects/schloss_tempelhof/{plant,controls}.yaml` and
`scenarios/try_typical.yaml` define the first full TRY application. All equipment
and demand numbers are explicit uncalibrated assumptions. The scenario references
`controls` and `weather.{weather_csv,solar_csv}` relative to its own file. Control
configuration declares model, actuator ownership and SI settings, separately
from physical design and initial state. Every collector/boiler actuator requires
exactly one compatible controller. Unsupported weather-runtime combinations fail
validation: exactly one mixed or stratified tank, collector, biomass boiler and synthetic load,
one common water medium, and both complete tank circuits are currently supported.

Registered models add `simple_collector`, `biomass_boiler_simple` and
`synthetic_heating_demand`. Domain equations and memoryless local solar/boiler
controllers import neither PathSim nor NumPy. The solar controller continuously
tapers admitted yield near maximum storage temperature. The boiler controller
modulates to the heating-curve supply requirement with a thermal rating limit.
The synthetic emitter derates delivery below required supply and caps extraction
by available flow enthalpy above reference return, reporting unmet heat explicitly.

`boiler_supply` is an independent local controller with
`maximum_temperature_k` (or `maximum_temperature_deg_c` in schema 0.2) and
`enabled: true` by default. Its pure transition receives inlet temperature,
required supply temperature, actual house flow, cp and enable. The request is
`max(0, m_dot*cp*(min(T_required, T_max)-T_in))`; disabled or zero flow requests
zero heat. The physical `biomass_boiler_simple` separately clamps this request
to `[0, nominal_heat_power_w]`. The rating is useful water-side thermal power;
efficiency must not multiply it again. Native boiler observations expose capped
`supply_setpoint_temperature_k`, `boiler_enable_command`, requested
`heat_power_command` [W] and actual `heat_power_w` [W], alongside actual inlet,
outlet and flow. An enabled boiler may request zero when storage is hot enough.
At 670 kW demand with cold storage and a 500 kW boiler, delivered heat is
500 kW and unmet heat is 170 kW; required supply is not falsely enforced.

The simple boiler assumes continuous modulation down to zero and instantaneous
response. Minimum-load cycling and thermal inertia remain optional future model
capabilities behind the separate request/actual interface, not active configuration
knobs. A dynamic model must put its thermal state under the numerical runtime's
accepted/rejected-step lifecycle; a positive minimum output must include cycling
or an explicit heat sink rather than silently overheat the house or PTES.
Deliberate boiler charging of PTES will require an explicit supervisor mode and
charging path; changing the house supply setpoint alone does not enable it.

`solar_pump_hysteresis` optionally owns the sole prescribed charge-circuit pump.
Its separate configuration declares `sample_period_s`, `on_power_kw` and
`off_power_kw` (0 <= off < on); the control transition receives watts internally.
The initially off state changes only at fixed PathSim `Schedule` events starting
at t=0 and is held between them. The switching observation is the potential
useful collector heat at nominal flow, including the independent collector
temperature taper, using withdrawal temperature and (for tapering) tank top.
It is a startup proxy while the collector has no stagnation-temperature state.
Off sets charge flow and solar heat to zero; collector curtailment remains its
own actuator command. Shared hourly/controller boundaries use new radiation for
the new command and old inputs for the completed integration interval. Rejected
trials cannot change hysteresis or append switches. Native traces export the
right-continuous pump command and effective flow; a separate switch CSV records
exact scheduled transition times and potential useful power. Omitting this
controller retains the fixed-pump comparison mode. See the
[timing, assumptions and reproducible 1D pump comparison](solar_pump_hysteresis.md).

`prescribed_mass_flow.parameters.mixing_bypass: true` declares an ideal
house assembly at the discharge pump: storage injection joins recirculated
consumer return upstream of the boiler; the consumer return splits into equal
storage-return/injection mass flow and recirculation. External YAML connections
retain the storage → pump assembly → boiler → load → storage path. This compound
assembly is supported only in that order. Its nominal `mass_flow_kg_per_s` is the
pump design ceiling. The optional `house_supply` local controller owns the pump
and the assembly's internal mixing/bypass valves as one actuator, and declares
`minimum_mass_flow_kg_per_s` and `maximum_mass_flow_kg_per_s` (0 ≤ min ≤ max ≤
nominal). With no house controller the valves remain fully open to storage and
the legacy fixed-flow comparison is retained. Tempelhof's main controls enable
the assembly; `controls_ptes_comparison.yaml` retains the earlier comparison.

The pure, memoryless house controller sizes circulation as
`m = clamp(demand / (cp * (heating_curve_supply - design_return)), min, max)`;
zero demand stops it even with a nonzero minimum flow. The same controller uses
the actual return observation for the storage mixing fraction
`f = clamp((required_supply - actual_return)/(storage_outlet - actual_return), 0, 1)`;
storage at or below actual return commands full bypass. The hydraulic reduction
solves actual return and emitter delivery algebraically, including minimum-flow
recirculation, maximum-flow shortage, boiler rating and boiler supply limit.
The boiler controller remains independent. Boiler-only recirculation satisfies
`Q_boiler = Q_delivered`; unavailable storage has zero discharge flow, preventing
unintended charging. Hot storage is mixed down to the heating curve before the
boiler. Intermediate storage temperatures can contribute alongside the boiler.

At every evaluation, `m_house = m_storage + m_recirculation`,
`m_house*T_mixed = m_storage*T_storage + m_recirculation*T_return`, and
`Q_delivered = Q_boiler + m_storage*cp*(T_storage-T_return)`.
Only `(m_storage, T_return)` is passed to the tank/1D adapter. The consumer exports
requested, delivered and unmet W separately; their existing energy channels
remain independently integrated by PathSim. Component observations also export
actual/setpoint supply, return, storage and recirculation mass flows, and valve
commands. The pump assembly's inlet is recirculation return and its outlet is the
mixed boiler inlet; `heat_power_w=0` denotes no generated pump heat, while its
additional storage stream supplies the mixing enthalpy. Temperature observations
at zero flow are reference values, not transported heat. No pressure losses,
pump electricity, valve dynamics, pipe capacity or real-site calibration are
represented. The design return is the emitter's lower reference, not a second
imposed temperature boundary; minimum flow can raise actual return above it.

Synthetic acceptance tests check 30 kW at 45/35 °C: house flow is 0.718 kg/s
(instead of 8 kg/s), and at 90 °C storage injection is 0.130 kg/s. Balance tests
cover hot/intermediate/cold storage, zero demand, pump limits, boiler limits and
unmet load (power residual tolerance 1e-7 W). Mixed and optional 1D YAML runs
verify integrated energy closure and deterministic restart with the new controls;
accepted-step and held-interval observation semantics remain unchanged.

`enersyslab prepare-solar` performs approximate NOAA midpoint solar geometry and
isotropic sky/ground transposition **offline**. B remains direct horizontal,
not DNI. Solar CSV and metadata record geometry, fixed-MEZ convention, low-sun
regularization, method and input/output checksums. Runtime verifies their
association. See [equations and assumptions](../projects/schloss_tempelhof/README.md#horizontal-radiation-to-the-collector-plane).

`try_simulation` reduces the validated series topology around the single tank to
inlet streams: zero-capacity devices apply their heat through `Q/(m_dot*cp)`.
`MixedWaterTank.powers` computes the net enthalpy and losses. PathSim integrates
one ODE with temperature plus solar, boiler, requested, delivered, unmet, loss
and incident-POA integrals. This is a reduced graph of the declared two
prescribed-flow circuits; it is not a hydraulic network solver. Integrated
channels share the physical state's RK stages and rejected-trial rollback.

A PathSim hourly `Schedule` changes only the held radiation index **after** an
accepted boundary step. All RK stages completing that interval, including its
endpoint, use the previous interval's radiation; the following step uses the new
interval. Event localization can reject trials without advancing the held index.
Temperature still follows the stateless provider's linear interpolation. At the
terminal coverage endpoint the adapter explicitly uses the last temperature and
held radiation; it does not change or epsilon-shift provider timestamps.

`simulate --duration-s <seconds>` supports a validated short-run override. The
weather runtime exports `ptes.csv` (all native accepted times/dt and state
channels), `energy_balance.json` and `manifest.json`. Energy balance is
`delta_E - E_solar - E_boiler + E_delivered + E_loss`; a second balance checks
`E_requested - E_delivered - E_unmet`. Both use the existing absolute-plus-relative
energy tolerance, scaled by the largest storage/source/delivery/loss energy.
The manifest stores normalized configuration, original YAML, data, metadata,
Python-source and lock hashes, git revision and solver statistics. Reset restores
the radiation index, ODE states and event schedule. Synthetic integration tests
independently count accepted/rejected attempts, verify hourly irradiation,
conservation and identical reset replay. The full local TRY run and its metrics
are documented in [the run record](schloss_tempelhof_run.md).

### Implemented optional stratified weather runtime

`projects/schloss_tempelhof/plant_stratified.yaml` selects the registered
`stratified_water_1d` contract with geometry, layer count, four port heights,
conductivity, advection and ambient loss model. `geometry` defaults to
`cylinder`, retaining volume/height behavior for existing YAMLs. The optional
`truncated_pyramid` is a square inverted frustum specified by
`top_side_length_m`, `bottom_side_length_m` and `height_m`, with top >= bottom.
Volume is derived as `h*(a_top² + a_top*a_bottom + a_bottom²)/3`. An optional
`volume_m3` acts as a consistency assertion (relative/absolute tolerance
1e-10); contradictory dimensions are rejected, without implicit rescaling.
The adapter passes a `TruncatedPyramidGeometry` to `StorageConfig.geometry`.
Both geometries use equal-height layers; frustum layer volumes differ, so
mean temperature is volume-weighted and calendar inventories use the recorded
`stored_energy_j` rather than an unweighted mean of layer temperatures.

`constant_ambient` retains one total `ua_w_per_k`, distributed over all wall,
lid and floor areas with uniform U. Optional `surface_ambient` instead requires
`u_lid_w_per_m2_k`, `u_side_w_per_m2_k` and `u_floor_w_per_m2_k`. Configuration
derives total UA from the three surface areas; an optional supplied UA must
agree within relative/absolute tolerance 1e-10. The adapter computes each
layer's conductance from its sloping/cylindrical side area and the relevant
cap area; the uppermost side retains the side U-value, separately from the lid.
Those two loss models retain their common ambient boundary. The optional
`transient_ground` instead requires `u_lid_w_per_m2_k` and a `ground` block
with `conductivity_w_per_m_k`, `density_kg_per_m3`,
`specific_heat_j_per_kg_k`, `thickness_m` and `layers`. Fixed total UA and
side/floor U-values are rejected for this model. By default all sloping sides
and the floor exchange heat with local surface-normal ground chains.
`upper_side_boundary: air` is an explicit simplification: the entire top
water layer's exposed area (lid plus top side strip) uses the lid U-value
against air with no soil delay. The corresponding top ground row is inactive.
Tempelhof selects this approximation; other configurations default to `ground`.

Stratified scenario inputs choose `ambient_temperature_source: constant`
(legacy default, requires `ambient_temperature_deg_c` in schema 0.2) or
`weather` (requires weather binding, rejects a competing fixed temperature).
The weather source uses the existing linear TRY temperature interpolation,
held at the committed interval start for each attempted coupled step. It
never changes the fixed `far_ground_temperature_deg_c`. Transient ground
requires that far boundary in scenario inputs and exactly one of uniform
`ground_temperature_deg_c` or a water-layer-by-ground-cell
`ground_temperatures_deg_c` matrix in initial state. Soil material and
discretization belong to plant design; soil temperatures belong to runtime.

The optional TES adapter extends the pinned `TransientGroundLoss` RC model
with explicit cap/side area mapping, half-cell boundary resistances and
conservative exchange/diagnostics. The soil has N cell centres along a total
wall-to-far-field distance L: internal R = (L/N)/lambda, boundary R = R/2,
and C = rho*cp*(L/N), all per unit surface area. This retains exactly L
of heat-conduction path; it does not add a full cell at each boundary.
The same initial water/soil flux advances both water and soil once per TES
substep. Validation bounds `max_dt_s` by R*C/3 (R*C/4 for one soil cell),
preventing independent soil substepping from changing interface energy.
The ordinary 75 s Tempelhof interval is retained. The ground approximation
has constant cross-sectional area per chain, no lateral interaction,
groundwater advection or extra side/floor lining resistance.

Native accepted traces add signed `air_loss_energy_j` (lid plus optional
top strip), `ground_transfer_energy_j`, `ground_stored_energy_j` (change
from initial soil inventory), `ground_far_energy_j`, near-wall soil
temperatures, every `ground_layer_<i>_cell_<j>_temperature_k` in K,
used air temperature and the fixed far temperature. `results[id].ground`
declares the channel matrix, cell-centre wall distances, chain heights,
active rows and the combined lowest-side/floor chain. These are additive
result-version-1.0 fields; historical traces retain only near-wall values.
An inactive top ground row retains its initial temperature and contributes no energy.
The additional mandatory balance is
`ground_stored - ground_transfer + ground_far = 0`, with tolerance
`1e-3 J + 1e-8 * max(abs(stored), abs(transfer), abs(far))`. Full ground fields
and cumulative accounting live in `StorageState.loss_state`; private trial
copies ensure rejection/iteration never modifies the committed soil.
Both stratified runtimes export `restart_state.yaml`, containing physical
water and soil temperatures (plus buffer temperature for routing).
`simulate` and `validate` accept `--initial-state-from <restart_state.yaml>`
or a run directory containing that file. Python callers pass the same path as
`load_configuration(scenario_path, initial_state_from=...)`.
The saved versioned state replaces each included storage's complete initial
state before plant-specific validation; other component states remain as
configured. Unknown components, incompatible state schemas and mismatched
water/ground layer counts fail validation. Grid errors show expected dimensions
and both saved temperature profiles in degrees Celsius for manual interpolation;
there is no automatic interpolation. The source YAML is unchanged and the
restart file joins the run manifest's hashed provenance. Alternatively copy its
`initial_state` into a schema-0.2 scenario to reuse a warm physical state;
weather/calendar time and energy counters restart at zero. This is not a
solver checkpoint or a claim that the state has reached cyclic operation.

Scenario `try_stratified.yaml` owns a top-first Kelvin profile with exactly one
value per layer. Its initial 60 °C and total UA match the mixed baseline.
Configuration validation does not import TES-1D; execution imports the optional
adapter lazily and reports the missing `tes-1d` extra explicitly.

PathSim's dynamic buffer/step/revert/sample lifecycle solves each attempted
interval transactionally. A damped two-variable Newton iteration matches the
circuit withdrawal temperatures to TES-1D's interval-mean outlet temperatures,
including internal substeps and shared-cell header mixing. Each residual
calculation advances private copies of the same committed model/state over the
whole attempted dt. Weather, sampled pump commands and the top-layer observation
for solar curtailment stay at the committed interval start; memoryless collector,
boiler and consumer calculations use the iterated outlet means. Instantaneous
port-layer observations remain separate signals and serve as the initial guess.
Only successful sampling commits the converged candidate and energy integrals;
rejection discards all pending data. Accepted Newton line-search evaluations
are reused at the next convergence test, together with the pending routing,
boiler and second-storage candidates installed by that exact evaluation.
No candidate is reused across intervals, active-set changes, rejection or reset.
Failure to converge is a simulation error.
Coupling errors include the committed simulation time, attempted interval and
outlet-temperature residual to locate the failed operating point.
PathSim schedules hourly irradiance boundaries and owns interval acceptance;
TES-1D owns only internal stability substeps. No external LTE estimate is claimed.

Storage result traces use `mean_temperature_k` for the volume-weighted
water temperature (also the uniform temperature for mixed tanks), replacing
the historical output name `temperature_k`. Physical initial-state keys are
unchanged. Saved-run plotting accepts both names and translates channel names
through `plot_labels.CHANNEL_LABELS`, with patterns for water/ground layers
and readable fallbacks for other signals. Display units belong on axes (°C
for temperatures); version 2.0 CSV temperatures use `*_deg_c` and °C.
The internal trace API continues using kelvin.

Instantaneous outlet-layer channels are `charge_outlet_temperature_k` at
`charge_out_height_m` and `discharge_outlet_temperature_k` at
`discharge_out_height_m`. These replace the ambiguous historical names
`charge_port_temperature_k` and `discharge_port_temperature_k`; they do not
observe the charge inlet. The separate `*_outlet_mean_temperature_k` channels
retain their interval-mean fluid-outlet semantics. Existing saved CSVs retain
their original headers; comparison and validation scripts accept both names.

Accepted traces include every layer, instantaneous ports/top/volume mean,
interval-mean outlets, stored energy, TES port flow/loss integrals, held circuit
energy integrals, and signed plus accumulated absolute interface discrepancies
for each circuit. Storage conservation uses TES interval means, separately from
`delta_E-E_solar-E_boiler+E_delivered+E_loss`. The latter equals storage residual
plus both signed interface discrepancies. Storage, demand, total-system and
accumulated absolute interface residuals must all pass the numerical tolerance `1e-3 J + 1e-8 * energy_scale`.
`within_tolerance` combines these mandatory gates and a failure makes the CLI
return status 1. Temporal refinement remains a separate accuracy check. See
[the explicit timing, equations, tolerances and run evidence](ptes_1d_tempelhof.md).
`python scripts/compare_ptes.py` writes reproducible YAML/CLI runs and evaluates
300/150/75 s refinement; annual comparisons use the same path. This adds neither
hydraulic pressure solving nor validation of the illustrative cylinder/ports.

## 9. Native integration-step trace and result handling

**Decision: primary engineering/debug output uses native, irregular time stamps from accepted integration steps.** Do not silently resample or hide adaptive timing by default.

Recommended modes:

- `trace: accepted_steps` (**default for development**): observation/state snapshots at each **accepted** step, with actual simulation time and dt.
- `trace: solver_diagnostics`: include available solver error, iteration counts, convergence status, event markers and rejected-step **metadata**. Rejected trial states are *not* valid plant states and must never be treated as normal physical observations.
- `output: regular_grid` (**optional**): explicit, declared sampling/resampling for reports and comparisons; retain native trace if requested.
- `output: metrics_only`: no full time series needed for thousands of design-optimization candidates; optionally retain selected traces.

Plot temperature, commands, delivered heat and dt against **actual time**. Use *step plots* for discrete controller commands and line plots for continuous states. Offer a dt-versus-time plot, marked events, rejected-step counts and controller switching frequency. Zig-zag behavior is an indicator to inspect, **not proof** of an unstable controller: adaptive step errors, solver oscillation, aliasing and physical chattering must be distinguished.

**Sampling caveat:** PathSim's internal multistage trial evaluations are different from accepted simulation steps. The PathSim integration must confirm that our recorder samples only committed steps; `Scope` may be reused when its sampling semantics match. Performance and storage costs of all-step tracing must be visible.

Data architecture:

- `Trace`: irregular native `time_s`, `dt_s`, typed channels with units, simulation provenance.
- `Results`: model/port-scoped signals, optionally multidimensional layer temperatures (`time`, `layer`, `storage`).
- `Metrics`: integrated energy and mass balances, renewable fraction, boiler consumption, unmet demand, system costs and storage losses.
- `Report`: plots/exports; format can be pandas/xarray/parquet as appropriate, independent of PathSim.
- `Manifest`: exact YAML/config hashes, source data checksums, model versions, dependency lock, solver settings, git revision, random seed.

**Conservation note:** Adaptive/nonuniform integration requires energy integrals that reflect the actual integration method or accurate quadrature, not blindly summing `power * last_dt` when it introduces material error.

## 10. Quality diagnostics and validation policy

### Engineering accuracy first

Accuracy must be proportionate to the application and to model, parameter and
input-data uncertainties. Prefer the simplest sufficiently accurate model and
calculation; examine analytical and explicit methods before adding numerical
iterations. Compare strategies using relevant outputs rather than demanding
numerical equivalence beyond engineering relevance. Increase accuracy only for a
traceable application benefit.

Keep model uncertainty, time-discretization error, algebraic residuals and
conservation errors distinct. A small algebraic residual does not establish a
small temporal error; a closed energy balance does not validate physical models.
Control timing should match physically relevant controller sampling.

The following are **provisional, application-dependent engineering targets** for
long-term energy-system analysis. They are neither universal numerical limits nor
validated default settings:

| Quantity | Provisional target / assessment rule |
| --- | --- |
| Numerically induced deviation in key annual energy metrics | Aim for 1–2%; deviations up to 5% require justified application-specific assessment. |
| Cumulative absolute artificial interface energy error | Aim for less than 0.5% of relevant energy throughput; declare the interface, period and throughput basis. |
| Numerical storage-temperature deviation | Typical target range 0.1–0.5 K, for application-relevant temperature outputs. |
| Algebraic temperature tolerance to investigate | 0.001–0.01 K; evaluate its effect on outputs and independently checked energy exchange. |
| Control timing accuracy | According to the physically relevant controller sampling period. |

Document the comparison/reference and relevant outputs when assessing deviations;
these targets do not prescribe a common error budget for every component.
Physical operating limits, safety requirements and independent balance checks
remain mandatory. The P1 targets themselves changed no solver tolerances,
conservation gates or test limits. Subsequent scoped adjustments require
application evidence and implementation review; the targets alone do not
authorize relaxing a gate. C2d's modular algebraic tolerance is described below;
production tolerances and independent energy gates remain unchanged.

### Conservation by construction

Where possible, use shared physical exchange quantities to construct mass and
energy conservation. Actual exchanged energies over an accepted interval are
distinct from instantaneous observations and actuator commands. A held command or
endpoint temperature must not silently replace an interval exchange contract.
Do not introduce unintended energy generation or hidden retrospective balance
corrections.

Measure remaining numerical coupling errors transparently and independently of
the coupling solve, including individual interfaces and component inventories.
Report both signed error and cumulative absolute error (sum of absolute interval
errors); cancellation in a signed total must not conceal artificial exchange.
Energy conservation is separate from temporal accuracy and physical validation.
See [the interface contracts](execution_groups_contract.md) and
[the TES coupling study](tes_coupling_investigation.md) for scoped implementation
evidence.

### Capability diagnostics and validation evidence

Every compiled configuration should yield a machine-readable **Simulation Readiness Report** with severity and suggested remediation:

- `ERROR`: cannot simulate correctly (incompatible medium, invalid units, missing mandatory connection, controller conflicts).
- `WARNING`: permitted assumption reduces physical suitability (prescribed flow without pressure losses; mixed PTES no stratification; no switching dynamics for boiler).
- `INFO`: optional fidelity available / model version details.

Diagnostics are generated from model capability metadata and requested objectives/outputs, not only manually written text. A warning can be escalated if an experiment requires an unsupported physical effect (e.g., assessing thermocline movement using a mixed-tank model).

Component verification tiers:

1. Equation/units and conservation tests.
2. Analytical or manufactured solutions, numerical convergence studies.
3. Code-to-code model comparison.
4. Validation against experimental or operational measurements with stated conditions/error metrics.

A model is not universally “validated”: evidence and applicability ranges must be recorded. External dependency licenses and exact versions must be pinned and reviewed.

## 11. Physical component taxonomy and extensibility

Prefer functional interfaces and semantic port capabilities, not a deep `Storage` inheritance chain:

| Asset | Functional kind | Typical medium/ports | Modeling concern |
| --- | --- | --- | --- |
| Water PTES | `thermal_storage` | Water supply/return | Layering, advection, loss to ground |
| Packed-bed rock store | `thermal_storage` | Air inlet/outlet | Solid-fluid exchange, high temperatures |
| Compressed-air tank | `gas_storage` / `pressure_storage` | Gas mass/energy ports | Compressibility, p, T, composition |
| Battery | `electrical_storage` | Electrical DC/AC converter link | SOC, efficiency, degradation |
| Biomass boiler | `heat_generator` | Fuel inputs, water loop, actuator | Efficiency, min load, thermal lag |
| Solar thermal | `solar_thermal` | Irradiation input, fluid loop | Collector efficiency, stagnation |
| Pipe | `thermal_fluid_transport` | Fluid endpoints | Transport, pressure loss, insulation |
| Heat consumer | `thermal_load` | Supply/return fluid | Demand, supply temperature, return behavior |

A compressed-air energy-storage **system** is a compound of compressor, tank, heat exchangers/store, expander and controllers. A whole system can be a composite component/subsystem; the pressure vessel itself is a storage component.

## 12. Performance strategy

Before choosing a numerical architecture, ask whether the calculation is needed,
whether it can be analytical/direct or use simpler coupling, whether commands and
unchanged boundary conditions can be held, whether nested/repeated evaluations can
be avoided, and whether an established library already solves the subproblem.
Holding inputs must respect their declared sampling and interval semantics.

Justify optimizations by measured bottlenecks and relevant system metrics. Do not
require unnecessary model complexity, complete state copies or extensive diagnostic
recording everywhere; retain necessary trial-state isolation and rollback. Existing
audit implementations and their limitations remain as documented until changed.

- Object orientation and validation live at **component/config boundaries**; numerical arrays and kernels remain NumPy/SciPy-native.
- Avoid Python objects for every 1D finite-volume cell and avoid allocating unnecessary arrays within inner loops.
- Profile actual PathSim evaluations and component solver time before adding optimization layers.
- Prefer native optimized array/linear-algebra libraries; add Numba/Cython only for demonstrated hot spots. Rust/FastSim is **not** a required dependency and should not be assumed to JIT arbitrary external Python libraries.
- Respect accepted/rejected-step and rollback semantics when integrating custom stepping solvers.
- Select benchmarks to answer a concrete open question. Use representative short
  scenarios first; measure annual runs, snapshot costs, candidate batches or tracing
  overhead only when the decision requires that evidence.

## 13. Design optimization and control optimization boundary

The **initial optimization target is plant design**, not joint optimization of operational trajectories:

- Design variables: PTES volume/geometry/insulation, collector area, generator nominal heat output and similar asset parameters.
- Fixed or scenario-selected controllers operate each candidate plant.
- An established external optimizer (e.g., a CMA-ES library) creates fresh configurations, launches independent simulations and evaluates capital + operational cost, emissions, delivered energy and hard feasibility constraints.
- Compare multiple predefined operating strategies to avoid fitting an optimal design solely to an arbitrary control setup.
- Preserve reproducibility, independent RNG and exact scenario/weather provenance.
- MPC and RL are part of the controller-development mission and may be studied separately, but are **not a prerequisite** for initial design optimization.

## 14. Packaging and repository strategy

**Start with one monorepo** to simplify integration, CI and cross-cutting schema changes. Establish package boundaries now, but do not require multiple published distributions from day one.

```text
<working-repo>/
  architecture.md
  pyproject.toml
  src/<package>/
    core/          # domain contracts, registry, typed config
    topology/      # connections, junction validation
    runtime/       # PathSim integration, step/trace handling
    models/        # small native physics models
    controllers/   # reusable controller logic
    adapters/      # TES-1D and future external libraries
    data/          # preprocessing + runtime providers
    diagnostics/   # model capabilities and readiness reports
    results/       # traces, metrics, export
    experiments/   # design optimization and scenarios
  projects/schloss_tempelhof/
    plant.yaml
    controls.yaml
    scenarios/
  tests/
  docs/
```

The core must remain importable without optional TES-1D, FMI, pandapipes, or optimization dependencies. Evolve to separate installable packages/repos only once genuinely independent release cycles, external consumers or license boundaries justify the cost. The controller package is an early candidate for eventual independent distribution in production settings.

## 15. First application and staged implementation

### Stage 0 — Config-to-plant smoke test

- Parse and validate YAML for a small thermal loop including supply and return.
- Instantiate `mixed_water_tank`, idealized mass flow, heat source, thermal consumer and two local controllers.
- Generate the PathSim graph; run short simulation and energy balance checks.
- Capture accepted-step trace with irregular timestamps and dt, even if a fixed-step solver is used initially.
- Confirm restart, controller separation and model diagnostics.

### Stage 1 — First usable thermal system

- Add simple solar collector (weather-dependent), **biomass boiler**, heat demand with heating curve, optional domestic hot-water demand, simplified loop heat losses and local pump/boiler/storage controllers.
- Use DWD TRY weather and scenario-aware preprocessing/providers.
- Run a reproducible year; report heat delivered, unmet demand, boiler input, solar yield and storage losses.
- Flag simplifications: prescribed flow, no stratification, simplified boiler transients.

### Stage 2 — External 1D PTES model

**Coupling decision (2026-12-06):** the isolated optional
[`tes_1d` probe](tes_1d_probe.md) verifies transactional interval coupling with
PathSim 0.32.1 (MIT) and thermal-energy-storage-1d 2.1.0 (MIT), pinned to source
commit `870aaf25273b488cbe8723ef658f590373b6d3d8`. Dynamic-block `buffer`/`step`/
`revert` hooks isolate trial state and solver internals; successful `sample`
commits them. Two real adaptive rejections with adapter calls preserve the last
accepted state and time, and native Scope records accepted steps only. Fresh
external replay over the accepted intervals agrees and closes the energy balance.
Inputs are held from each interval start; the new interval outlet is published
at its end, giving subsequent feedback one coupling interval of delay. There is
no rollback lifecycle blocker, but PathSim's LTE does not estimate the external
solver's error. Production feedback coupling requires temporal refinement and
event/discontinuity tests. The probe remains separately executable. Its transactional trial lifecycle now
underpins the registered `stratified_water_1d` weather-runtime adapter; `tes-1d`
remains an explicit extra and the mixed path never imports it. See the
[Tempelhof coupling contract and acceptance record](ptes_1d_tempelhof.md).

- Integrate `thermal-energy-storage-1d` as an adapter preserving its external `StorageState` semantics.
- Test equivalence of configuration/ports, conservative heat exchange and rollback after rejected solver steps.
- Compare simple vs. 1D model, and compare 1D results against the project's documented validation references (do not assume universal validation).
- Pin exact source version and review license provenance, including older GPL releases vs. the new MIT line.

### Stage 3 — Controller and numerical robustness

- Replace solar/boiler controller implementations with the same plant.
- Test supervisor mode changes; demonstrate production-style controller invocation with synthetic I/O.
- Test fixed vs. adaptive stepping, controller sampling rates, event switching and a purposeful algebraic loop.
- Validate that the simulator reproduces initial states and checkpoint reruns.

### Stage 4 — Design optimization

- Run weather scenario sweeps and CMA-ES over PTES volume, collector area and biomass capacity.
- Record objectives, feasibility, constraints, assumptions and reproducible manifests.
- Only then evaluate detailed hydraulic solvers, FMI/Modelica or pandapipes based on demonstrated need.

## 16. Architectural risks and open decisions

| Topic | Decision / next verification |
| --- | --- |
| Project name | `EnerSysLab` working name; second-round naming and domain/trademark clearance pending. |
| PathSim release/API | 0.32.1 pinned; default Scope, accepted steps and adaptive rollback tested. Checkpointing remains future work. |
| State management | Optional TES-1D two-circuit adapter verifies transactional feedback, event rejection and deterministic reset; interval refinement is a separate acceptance gate. Checkpointing remains open. |
| Thermohydraulic ports | Define proper sign and mixing semantics without claiming a full pressure solver in v0. |
| Different model fidelities | Keep same *functional* interface only where physically valid; provide capability warnings and declared constraints. |
| Units | Agree on SI internally and explicit source/YAML units. |
| Output strategy | Native accepted steps by default; optional regular-grid/metrics-only output with provenance. |
| Model licensing | Pin exact versions and inspect transitive dependencies before commercial reuse/distribution. |
| Initial plant topology | Decide practical solar charge, PTES discharge and biomass backup hydraulics with separate supply/return paths. |
| Data calibration | Use synthetic profiles initially; replace/calibrate with Schloss Tempelhof measurements when available. |
| Real control deployment | Control computation reused; real-time IO, safety, testing and device interfaces remain separate. |

## 17. Key acceptance tests (architecture gates)

1. YAML changes PTES design and component topology without changing Python model code.
2. Two model implementations of `thermal_storage` can be selected; capability differences are reported explicitly.
3. Controllers can be exchanged without modifying physics models; two controllers cannot command the same actuator concurrently.
4. Same starting state + same scenario + same commands => reproducible results; snapshot/restore test includes external model and controller states.
5. At any output resolution, native accepted-step timing and solver diagnostics can be inspected without hidden resampling.
6. Conservation residuals satisfy stated numerical tolerances for the relevant model fidelity.
7. System runs with a simple biomass backup and weather-dependent solar thermal input for a full synthetic/TRY year.
8. A minimal controller is callable without importing PathSim or simulation-specific packages.
9. The optional 1D PTES adapter does not mutate committed state during solver trial evaluations.
10. A repeated design study can instantiate independent system states and report identical objectives under fixed seeds and configurations.

## 18. References and implementation notes

- PathSim documentation: https://pathsim.readthedocs.io/en/latest/
- PathSim simulation API: https://pathsim.readthedocs.io/en/latest/modules/pathsim.simulation.html
- PathSim block lifecycle: https://pathsim.readthedocs.io/en/latest/modules/pathsim.blocks._block.html
- 1D thermal storage model: https://github.com/JonasPfeiffer123/thermal-energy-storage-1d
- pandapipes (future network integration): https://pandapipes.readthedocs.io/
- Modelica Buildings (future validation or FMU integration): https://simulationresearch.lbl.gov/modelica/
- pvlib (solar geometry and irradiance handling): https://pvlib-python.readthedocs.io/

**Implemented coupling and numerical comparison do not establish physical validation against PTES site measurements.**

### Implemented portable plotting and result version 1.0

`enersyslab plot <run-directory>` reads only saved CSV traces,
`energy_balance.json` and `manifest.json`. It imports neither the runtime nor
external storage adapters, does not resolve source paths in provenance, and
never starts a simulation. All component IDs and model selections share this
reporting path. The default writes one interactive offline HTML per component
into `plots/`, sharing a local `plotly.min.js` asset. `--show` opens these files
in the browser. `--renderer matplotlib` (or `--format png`) uses Matplotlib/Agg
and closes saved figures; with `--show` it displays them. `--renderer plotly`
selects HTML explicitly. A renderer-independent prepared-curve contract
contains selected native times or interval edges, values, display units, labels,
style and native hover provenance. Both renderers consume this same preparation;
Plotly imports neither Matplotlib nor the simulation runtime. Matched time axes
synchronize zoom; unified hover and legends stay local to the selected subplot.
Panels follow an explicit operating-state, flow/power, command, energy and
numerical-diagnostics order independent of CSV discovery. Each tooltip identifies
the actual native sample time and original completed interval, even after
independent reduction. `--start-s`/`--end-s` select the native time
window before plot reduction, retaining neighbouring samples to cover crossing
lines/intervals, without rebasing time or cumulative energies.

New exports declare `result_version: "2.0"`, `time_reference` and `results`.
Each `results[component_id]` declares its relative CSV filename, model, and
`channels` mapping (portable display `unit`, `kind`: continuous/discrete/cumulative or
interval_mean, and optional `timing`). The initial native row is time=dt=0;
subsequent dt values describe accepted intervals ending at the row timestamp.
Weather time zero is January 1 00:00 MEZ of an abstract 365-day year, without DST;
constant-input runs use scenario start. Layer metadata lists channel names and
cell-centre `heights_m` above bottom in CSV order (TES-1D is top to bottom).
The reader supports version 1.0 and unversioned older runs by SI suffix conventions and rejects
unknown explicit result versions. Missing optional channels omit curves only.
Layer temperature curves are also plotted for older traces containing
`layer_<index>_temperature_k` columns without layer metadata. These curves are
ordered numerically and labelled by exported index; heights are never guessed.

All models in the constant-input runtime now export component inlet/outlet
traces and applied constant flow/power inputs, alongside each tank's state and
energy trace. The weather circuit reduction optionally returns the same actual
intermediate temperatures, powers, supply setpoints and commands used in its
physics calculation. Accepted-only component observations are exported on the
same native time axis. Mixed-tank observations use accepted endpoint states and
right-hand weather/control values. TES-1D circuit observations retain the actual
held inputs of the completed accepted interval; their metadata declares
interval-end timing. Recording never commits rejected trial observations.
Existing pump telemetry on the storage trace retains its right-continuous event
semantics. No unavailable signal is inferred when plotting an old run.

Continuous states use lines with selected native-point markers. Time-based
min/max reduction preserves endpoints and extrema per bin, using vectorized
NumPy reductions. Automatic budgets give monthly windows four points/hour
(2,880 for 30 days), annual windows 8,760 points, and long windows at most
50,000 points per curve; see [plotting](plotting.md) for the exact rule.
`--max-points` overrides the budget; mutually exclusive `--full-resolution`
disables selection. Discrete commands retain transitions and declared stair
timing, with an explicit warning when transitions exceed the budget.
Energy-derived power is computed from native `diff(E)/diff(time)` before
selection of original interval values and edges, never from reduced energies.
The reader parses each CSV once using NumPy. Channel NaNs mark gaps; finite,
nondecreasing native times may repeat at events if their matching dt is zero.
Zero-duration energy differences produce NaN rates rather than infinite power.
No simulation export or balance is modified.
Presentation converts K to °C, J to MWh, W to kW and seconds to hours on the time
axis; native CSV uses °C, kW and kWh. Each plotting invocation writes `plot_manifest.json`
with result version, time reference, energy balance, view limits, point budget,
per-curve selection method and source/window/displayed counts, output format,
renderer/version, local assets and output filenames. Plotting is independent
of model-specific runtime dependencies.


### Temperature-compatible solar charging

The optional `solar_pump_hysteresis` controller supplements power hysteresis
with `on_temperature_difference_k` (default 5 K) and
`off_temperature_difference_k` (default 2 K), validated as `0 <= off < on`.
The pure `solar.potential_collector_outlet` predicts an outlet at nominal flow
using the existing collector power and temperature taper, even at pump standstill.
This zero-capacity proxy is not a stagnation or warmup model. The sampled pure
`controllers.solar_temperature_command` compares it with the configured storage
charge inlet layer, independently of heating control. Both power and temperature
conditions must permit the sampled transition; PathSim Schedule, simultaneous
weather ordering and accepted/rejected-step semantics remain unchanged.

A physical circuit admission guard suppresses flow and solar heat for an outlet
no warmer than the receiving layer, including between controller ticks. Mixed
storage evaluates this at RK stages. TES-1D uses its exact PointDiffusor inlet
mapping and committed receiving temperature. It solves the flowing coupled
branch, checks its inlet, and if necessary repeats the interval with charging
closed. That active set is held for the trial and discarded on rejection;
putting a discontinuous cutoff in the Newton residual would break convergence.
Receiving temperature remains an interval-start boundary approximation; temporal
refinement is still required. No hydraulic or collector transient model is added.
Historical runs without a solar pump owner retain their fixed-flow baseline.

`solar_pump_running_time_s` integrates actual nonzero charge-flow duration with
the RK state / TES accepted interval, separately from sampled commands; it is
exported with the storage trace and balance JSON. `solar_energy_j` provides
annual yield. Component traces expose potential outlet, receiving temperature
and actual admitted flow. Existing storage pump telemetry retains commanded-flow
semantics. Switch CSV adds potential outlet and receiving temperatures. Historical
power-only annual results do not describe the new temperature control.

### Integrated operational acceptance

Weather-run export now writes `physical_validation.json` and gates its existing
`within_tolerance`/CLI success on component enthalpy, house mixing/bypass mass
and energy, direct connection continuity, physical operating limits and native
time-axis checks, in addition to independent storage/demand/system/interface
energy integrals. These pure diagnostics introduce no integration or scheduling.
Failed or nonfinite evidence prevents acceptance; unmet heat remains a visible
service metric. Storage mass equality is a prescribed closed-stream assumption,
not a new hydraulic solution.

`scripts/validate_plant.py` generates explicit synthetic YAML entry points for
six operating regimes, runs each at a coupling interval and its half, studies
5/10/20 PTES layers, and optionally runs the operational TRY year at both
intervals. Only its combined `validation.json` can mark a year `evaluable`, after
all synthetic, spatial-run and annual physical checks plus temporal refinement
pass. Spatial convergence is reported separately and limits sizing claims.
Ordinary run manifests state that integrated assessment is still required.
`--assess-existing` rechecks saved native traces without simulation or source
weather access; simulation provenance remains intact and audit hashes are added
to the physical report. See [policy, tolerances and limitations](integrated_validation.md).

### Prescribed hourly demand and calendar reports

A weather scenario may bind `demand_csv` relative to its YAML file. The optional
CSV has exactly
`interval_start_s,demand_power_kw,supply_temperature_deg_c,return_temperature_deg_c`
columns (the complete legacy W/K set is also accepted), one finite row per weather hour, nonnegative demand and
`0 K < return < supply` after normalization. Validation checks full matching coverage before execution.
The pure `demand.load_demand` provider has no PathSim dependency. If omitted,
the existing synthetic weather demand and heating curve apply. If supplied,
all three boundaries replace those defaults without changing plant design or
controller configuration. The existing hourly PathSim event switches the held
boundary; endpoint integration stages complete with the old hour. The 1D
adapter uses the committed interval boundary and preserves rejected trials.
House observations expose `return_reference_temperature_k` separately from the
actual return; physical validation checks the applicable interval reference.
Manifests hash the demand CSV along with weather and configuration.

Weather exports additionally write `calendar_energy_report.json`, differencing
native cumulative integrals at calendar month edges. It reports requested,
delivered and unmet demand, admitted collector heat, boiler heat, signed losses,
water inventory change and system residual, plus initial/final layer profiles
and sensible inventory relative to 0 °C. For the existing house bypass circuit,
`non_boiler_network_heat_mwh = delivered - boiler` is separately reported.
It includes initial inventory: no origin tracer assigns that heat to solar
production during this year. Annual comparison must retain both boundary states.
This reporting adds neither a solver nor an energy-closure tolerance.

### Two-field direct-supply and buffer assembly

`tempelhof_solar_70` uses a single combined `collectors` component and the
2 × 7.5 m³ existing buffers represented by one five-layer 15 m³ cylinder. Its current
PTES design and initial conditions remain scenario-specific. The dedicated
`controls_tempelhof_solar_70.yaml` owns the common field controller and flow
limits (`field_flows.new`, retained for export compatibility).

The single-field variant requires the common supply/return pipe pair and a
buffer charging exchanger branch driven by `existing_pump`, with no separate
existing-field collector. One common collector outlet feeds direct network
supply and ideal parallel storage exchangers. Charging flow splits according
to `existing_pump / solar_pump` nominal capacities; exchanger returns mix before
the shared return pipe. A full, temperature-incompatible or interval-energy-
limited buffer is bypassed for the trial. Legacy `existing_charge` and
`new_charge` channels identify buffer/PTES receivers; `new_collector` records
the common field and `existing_direct` stays zero. Independent collector/pipe
conservation includes both storage charging powers. The two-field scenario
retains its previous roles, controls and accounting.

`Plant.solar_routing: direct_buffer_ptes` explicitly selects the reduced
heat-exchanger/valve topology in `solar_routing.py`. Its two-field variant requires two distinct
solar fields (`simple_collector` or `quadratic_collector`), one
`mixed_water_tank` or `stratified_water_1d` buffer, one
`stratified_water_1d` PTES, four prescribed branch pumps, a network pellet
heater and a demand component. Exact named branch connections are validated;
unsupported wiring, mixed media, missing routing settings or competing pump
controllers are rejected. The ordinary single-storage runtime is unchanged.
Plant YAML owns this physical assembly and component design. Controls YAML's
`routing` section owns direct/charge/discharge temperature margins and maximum
solar temperature. Scenario YAML owns both initial states and surroundings;
the same prepared hourly `demand_csv` and weather serve both variants.

Optional `routing.field_flows.existing/new` entries set positive minimum and
maximum field mass flows in kg/s; maximum flow cannot exceed the plant pump
capacity. An omitted entry retains fixed-flow operation. The pure controller
chooses the highest flow meeting the active path's required inlet temperature
using the selected collector curve. Direct supply has priority; any remaining
field area may charge its assigned store at the same flow per area. Unused
area is curtailed/bypassed in this ideal exchanger reduction. Below the minimum
feasible flow the path shuts off. `startup_difference_k` adds an on-threshold
reserve to the direct/charge margins; running paths retain the base margins,
so hysteresis never admits heat below the required temperature. Path states
commit with both stores on acceptance and reset on a fresh run. The
`solar_control.csv` export reports full-field flow commands and mode outlet
temperature proxies for each accepted interval (zero initial commands).

The pure domain reduction `route_heat` splits each collector's one admitted
power between direct network delivery and its storage receiver. Existing-field
direct heat precedes new-field direct heat, then buffer/PTES serial preheating
and network-only pellet reheating. Both direct powers are capped together by
current demand. Preheating is limited by the actual temperature lift remaining
after the upstream store; pellet heat cannot charge either store. The existing
mixed model also exposes an exact held-exchanger-power temperature solution,
using its unchanged heat capacity and signed UA loss model.

`routing_simulation` integrates this assembly with PathSim. `RoutedStorage`
extends the transactional TES-1D adapter: each attempt computes a private PTES
candidate and a stratified or exact mixed-buffer candidate from held controls, with interval
energy caps on buffer extraction/charging. Both states and separated cumulative
energies commit only in successful sampling; event rejection restores both.
The PTES retains its conservative interval-mean outlet solve. This dedicated
assembly is an ideal hydraulic reduction, not a generic priority-dispatch engine
or a pressure solver. Its configured 75 s interval needs independent refinement.

A shared inlet/outlet header can move the collector return across a minimum
flow or temperature admission threshold during outlet iteration. The switched
residual can then have no consistent root. If a routed solve fails after trying
PTES charging, the adapter retries once from the same committed state with that
solar charging branch closed for the entire trial. The combined collector also
closes its shared buffer charging branch; direct solar supply and both storage
discharge paths remain available. Independent existing-field buffer charging in
the two-field variant remains available too. This conservative active-set
fallback curtails heat for that interval rather than relaxing temperature,
minimum-flow or conservation tolerances. It resets on rejection and on the next
interval; no failed candidate, water/soil state, buffer state, control hysteresis
or energy integral is committed. A second coupling failure is still an error.

Exports separate field direct heat, both stores' charging and discharge,
pellet/network heat, losses and curtailment. SI cumulative-energy differences
provide accepted-interval mean powers. Independent buffer/PTES/network/system
balances, absolute PTES coupling errors and interval direct caps gate CLI
success. The comparison script verifies saved forcing hashes, demand integrals,
PTES design/initial profile and duration before comparing annual energy and
PTES temperatures. See [the scenario assumptions](tempelhof_direct_buffer.md).

### Offline saved-run replay version 1.0

`enersyslab replay <run-directory>` uses the existing portable result reader;
no simulation, YAML resolution, PathSim or TES-1D execution is involved.
The single offline HTML embeds the packaged React/TypeScript/SVG bundle and
versioned gzip/base64 data. `--data-only` exposes the same JSON for Vite.
The frontend sources live under `viewer/`; its built bundle is packaged under
`enersyslab/viewer_assets`. Frontend changes require rebuilding that bundle.

Replay separates the saved plant graph (component IDs, connected ports,
directed connections, design parameters), signal metadata and common-time-grid
arrays from the explicit Tempelhof presentation layout. The layout supports
the single-storage circuit and `direct_buffer_ptes` with two aggregated solar
fields and a smaller circular buffer. Optional replay `metrics` sum direct
solar delivery plus charging of both stores, and retain separate PTES/buffer
exchange paths. Biomass/delivery/unmet counters come from the routing integrals,
not the PTES-only parent counters. Source IDs remain in the graph and each
aggregate names its source channels; saved routing-summary endpoints are checked.
The routed Solar-70 common quadratic field, aggregate substation and pellet
cascade use the same layout. Optional `roles.boilers` lists the aggregated
generators; `roles.boiler` selects the unit connected immediately upstream of
the load for the shared outlet. The flame uses summed nominal water power;
displayed biomass heat retains the conservative routing useful-heat integral,
excluding fuel losses. Missing boiler outlet observations fall back to the
load's actual `supply_temperature_k`; older single-boiler JSON remains supported.
Buffer inventory prefers its exported physical inventory, with saved SI heat
capacity and temperature as the legacy fallback. Stratified buffers use their
saved top-to-bottom profile inside the existing circular symbol; mixed buffers
remain uniform. Historical runs without a buffer show an explicitly unmodelled
15-m³ placeholder. All playback controls clamp to saved source coverage,
including a nonzero seasonal start.
No runtime or controller contracts are changed.
Continuous states interpolate on the playback grid. Native discrete transition
edges augment the requested grid and source-hour edges; discrete endpoint modes
and interval-end commands retain their respective switching times and are held
between edges. The requested regular grid is limited to 200,000 intervals;
retaining native switches/hour edges may increase the final grid and file size.
Interval observations are
conservatively integrated; heat displays use differences of the full native
cumulative integrals evaluated at playback edges. Summing replay mean powers
recovers endpoint energy changes; final cumulative values are checked against
the saved energy balance. Missing channels/NaNs remain missing, never zero.
Water inventory is explicitly relative to 0 °C and includes initial inventory.

The pure shared `solar.sun_vector` extracts the existing NOAA calculation
without changing transposition. Replay exports location-dependent east, north
and up vectors. The scene projects azimuth (monotone through daylight) and
height, rather than the non-monotone east component. Opaque terrain and plant
symbols occlude the sun; no horizon opacity switch is applied. Legacy JSON
without north uses a monotone clock projection until re-exported. Replay reads
optional original hourly GHI only after matching its saved SHA-256.
Missing forcing disables cloud-density inference. Below the 20 W/m² clear-sky
reference threshold, the viewer linearly bridges cloud density between the
nearest valid evening and morning samples. At run boundaries it holds the
nearest daylight value; no valid daylight data means unknown density. This
visual assumption keeps clouds visible at night, with darker colour and no
sun-elevation opacity fade. Sky animation and flow points
are functions of absolute simulation time. `Scene({data, time})` separates
rendering from browser playback so a future Remotion composition can reuse it.
All saved soil cells are rendered as contiguous strips along the side slopes
and across the entire floor width, with pipelines above the soil and a distinct
water/soil outline. Inactive air-side rows are distinguished from missing
observations. Historical near-wall-only runs retain hatched deep cells and an
explicit explanation; missing historical profiles are never reconstructed.
The viewer uses 2015 as its display calendar for TRY2015, with fixed MEZ and
no DST. TRY denotes a test reference year, not measurements of calendar 2015;
the abstract native seconds and physical results remain unchanged.
Playback speed is a logarithmic 15-minutes/s to 14-days/s slider, expressed in
simulation time per real second; the default is 3 days/s.
See [replay usage, schema and acceptance evidence](replay.md).

### Optional performance diagnostics

`enersyslab.diagnostics` owns optional runtime instrumentation and the CLI
orchestrator. `simulate --duration 7d` (or legacy `--duration-s`) creates a fresh,
validated shortened scenario, preserving source files and initial-state reference.
The actual PathSim endpoint changes; original YAML remains unchanged. Overrides
cannot extend the configured duration. No calendar start override is supported:
weather, demand, events and restart-state time retain their existing zero origin.

`--profile` installs bounded aggregate `perf_counter_ns` scopes around loading,
providers, construction, graph blocks, unique reduced-circuit physical/controller
roles, solver lifecycle, transactional coupling, recording and export. Native
blocks expose instance/model identifiers. TES private model copying and external
advancement have separate integration boundaries; their state lifecycle is
unchanged. Shared reduced work is labelled explicitly. Nesting subtracts child
time for exclusive costs; reports distinguish inclusive and exclusive timings
and expose unattributed phase/outside-phase residuals. Disabled runs install no
wrappers, use no timing clocks and import no statistical profiler.

PathSim 0.32.1 per-attempt return values supply acceptance, evaluation and
implicit solver iteration counts. Accepted time differences supply step sizes;
rejected wall time is inclusive. Rejection reasons and external solver internal
iterations/substeps are unsupported, never inferred. No rejected physical
observations are committed. Instance/function instrumentation is restored on
exit and supports synchronous execution, not concurrent profiled CLI runs in
threads. Third-party sources and domain contracts are unchanged.

The optional `profiling` extra supplies Pyinstrument HTML/JSON/text sampled
stacks. Existing run directories gain `diagnostics/` and manifests record
effective configuration, overrides, target duration and reproducibility metadata.
Runtime estimates separate fixed initialization, duration-scaled execution and
measured short-run export. These are estimates with seasonal and export-growth
limitations, not additional simulations. See [measurements and usage](performance.md).

### Stationary thermal supply and return pipes

`pipes.ThermalPipe` is a reusable pure model, registered in YAML as
`kind: thermal_pipe`, `model: stationary_thermal_pipe`, with `inlet`/`outlet`
ports. Parameters are `length_m`, `linear_loss_w_per_m_k` and
`ambient_temperature_deg_c` (converted to K). For prescribed nonnegative flow,
`T_out = T_ambient + (T_in - T_ambient) exp(-length * linear_loss / (m_dot cp))`;
signed loss is `m_dot cp (T_in - T_out)`. At zero flow, transported power is
zero and the outlet proxy equals the inlet. Zero length or loss coefficient
is lossless. The model has constant medium cp, uniform fixed surroundings,
no fluid/pipe heat inventory, travel time, pressure loss or diameter parameter.
Below ambient, negative losses represent environmental heat gains.

The `direct_buffer_ptes` assembly optionally accepts a pair named
`solar_supply_pipe` and `solar_return_pipe` in the new-field loop. Both pipes
must be wired explicitly. `tempelhof_solar_70` uses 400 m each, provisionally
0.3 W/(m K) and 10 °C surroundings; these are uncalibrated design assumptions.
The piped field uses one common collector outlet and shared pipe pair. Ideal
parallel direct/storage exchanger returns mix before the return pipe. A bounded
algebraic branch-fraction calculation respects network demand; the collector
uses the cooled return-pipe outlet. Variable-flow admission and startup margins
observe temperature behind the supply pipe for both receiving branches.
Demand-limited direct operation reduces flow and curtails collector power;
minimum flow and the maximum collector temperature still apply. The existing
unpiped field retains its ideal field-area split. These are stationary ideal
exchangers, not a hydraulic network or a collector warmup model.

Pipe observations and signed cumulative losses share the adapter's existing
accepted-interval commit/revert lifecycle. Each pipe CSV exports inlet/outlet °C,
actual kg/s, signed loss kW and cumulative kWh; metadata declares interval-end
observations. `routing_summary.json.pipes` reports each native maximum actual
mass flow in kg/s and cumulative loss in kWh and MWh. Pipe enthalpy checks use
1e-5 W, while collector/pipe and whole-system balances use the existing
1e-3 J + 1e-8 times reference-energy tolerance. `routing_new_collector_energy_j`
records admitted collector heat before pipe losses, independently of delivered
network/store heat. The stationary pipe pair currently has a YAML runtime
adapter in the two-field assembly; the pure model can be reused independently.

### Recording transfers

Both weather builders use one public PathSim multi-channel `Connection` for
the storage-to-recorder edge, with explicit ordered source/target indices.
The single-store graph retains its three pump telemetry edges; the routed graph
includes the entire buffer, routing and pipe suffix in its one recording edge.
The constant-input graph is unchanged. Directed dependencies, scheduling,
stage updates and accepted-step sampling retain their existing semantics.

`TwoCircuitStorage.update` publishes its base prefix using
`Register.update_from_array`. PathSim 0.32.1 preserves capacity and untouched
suffix values. `RoutedStorage.update` then publishes its two existing suffix
groups using public slice assignment; `Register.resize` grows only when needed.
Base values, routing energies and observations retain their publication order
and candidate/committed selection. No observation cache or private register
access is introduced. Domain and result contracts are unchanged.

### Quadratic mean-fluid solar collector

`kind: solar_thermal`, `model: quadratic_collector` is selectable independently
for each field in both weather runtimes and both routed assemblies. The legacy
`simple_collector` retains its inlet-based linear curve. The new parameters are
`reference_area_m2`, required `reference_area_basis` (`aperture`, `gross`, or
`absorber`), `eta_0`, `a1_w_per_m2_k`, `a2_w_per_m2_k2` and optional `iam_b0`.
Area is positive, eta_0 is in (0, 1], and loss/IAM coefficients are nonnegative;
all values are finite. The area and **all coefficients must use the declared
same reference surface**; the schema cannot certify manufacturer provenance.
No automatic aperture/gross conversion is performed.

The pure `models.collector_outlet` returns outlet K and useful W together:

```text
Tm = (Tin + Tout) / 2
Q = A * [eta_0 * (Kb * Gbeam + Gdiffuse) - a1*(Tm-Ta) - a2*(Tm-Ta)^2]
Q = m_dot * cp * (Tout-Tin)
Kb(theta) = max(0, 1 - b0 * (1/cos(theta) - 1))
```

The positive heating solution is evaluated analytically with a stable quadratic
root (the linear limit supports a2=0). Zero mass flow, zero irradiation or no
positive useful yield gives Q=0 and Tout=Tin. This is a stationary useful-heat
model with constant medium cp, no collector inventory, reverse cooling,
stagnation or ambient heat harvesting. Negative yields are bypassed. Ideal
active-area admission scales area, including its losses; temperature/demand
caps curtail available heat. Such capped operation can therefore fall below the
full-field curve. It adds no thermal transient or hydraulic pressure model.

Both `potential_collector_outlet` and actual circuit transfer call this same
solve. Variable-flow admission searches for the highest allowed flow whose
solved outlet meets the receiving requirement, observing temperature **after**
the supply pipe where present. Heat transferred at that operating flow is
recomputed with the same curve. Two-field area fractions retain the same
flow/area ratio; a common field retains one inlet/outlet with mixed exchanger
returns. PathSim integration, transactional storage trials and acceptance
lifecycle are unchanged. Existing collector/pipe/system energy checks remain
applicable; unit tests independently check the curve against enthalpy at mean
fluid temperature to 1e-7 W for representative operating points.

Offline `prepare_solar` now writes total `poa_w_per_m2`, `beam_w_per_m2`,
`diffuse_w_per_m2` (sky plus reflected ground), and `incidence_angle_deg` from
the existing midpoint geometry. The method metadata identifies isotropic-v2;
source checksums, fixed MEZ convention and held hourly interval means remain.
`load_solar` checks finite/nonnegative components, their sum and angle [0, 180].
Its float-compatible `PlaneIrradiance` retains radiation components through
runtime queries while legacy recording continues to see total irradiance.
IAM affects only beam radiation; diffuse/reflected IAM is assumed 1. At grazing
or rear incidence beam IAM is zero. Missing b0 **or** legacy total-only solar
files imply Kb=1, without reconstructing angles online. Existing two-column
prepared files remain valid and need offline regeneration to enable beam IAM.

Solar-70 selects this model on 2718 m² aperture with **provisional, uncalibrated**
eta_0=0.78, a1=3.5 W/(m² K), a2=0.015 W/(m² K²); IAM is assumed 1 until a
collector-specific coefficient is available. Historical yields must not be
reused as predictions for the changed curve.

### Aggregate finite-UA heat substation

`kind: thermal_load`, `model: aggregate_heat_substation` selects the pure
counterflow model in `substation.py`. It keeps the consumer's `inlet`/`outlet`
water ports and existing demand/heating-curve parameters. Additional positive,
finite design parameters are `ua_w_per_k`,
`secondary_return_temperature_deg_c` (canonical K), and
`secondary_capacity_rate_w_per_k`. The secondary return is the exchanger's cold
inlet, not the primary network return. Existing demand CSVs remain unchanged:
they provide requested heat and the supply setpoint; their prescribed return
column is retained for compatibility but does not impose this model's return.
Without a demand CSV the existing synthetic demand/heating curve is used.

For primary capacity rate `Cp = m_dot * cp`, secondary rate `Cs`,
`Cmin = min(Cp,Cs)`, `Cr = Cmin/max(Cp,Cs)`, and `NTU = UA/Cmin`, counterflow
uses `epsilon = (1-exp(-NTU*(1-Cr)))/(1-Cr*exp(-NTU*(1-Cr)))`, with the equal-rate
limit `epsilon = NTU/(1+NTU)`. Delivered heat is
`min(demand, epsilon*Cmin*max(T_supply-T_secondary_return,0))`.
The primary return is `T_supply-Q_delivered/Cp`; at zero flow, duty is zero
and the return proxy equals supply. Unmet heat is `demand-Q_delivered`.
Demand modulation assumes ideal duty throttling/bypass without heat inventory.
Constant cp, stationary counterflow, fixed secondary boundaries, no pressure
solution, exchanger losses or secondary building dynamics are assumed.

Both weather runtimes support the model. In `direct_buffer_ptes`, the load
pump circulates only while demand is positive. Optional paired plant parameters
`minimum_mass_flow_kg_per_s` and `maximum_mass_flow_kg_per_s` on `load_pump`
select variable operation; require `0 < minimum <= maximum <= mass_flow_kg_per_s`
(the existing design/storage-branch limit). These limits are rejected on other
pumps or assemblies. Without them the existing fixed active circulation remains.
For variable operation, a bounded monotone solve of the station's epsilon-NTU
capacity selects the smallest flow transferring requested duty at the supply
setpoint. It clamps to minimum at low demand and maximum when duty exceeds
station capacity at that setpoint. Zero demand stops the pump. Solar70 uses a
provisional 0.5–8 kg/s active range; no hydraulic pump curve or electrical pump
consumption is modeled. Flow selection assumes ideal stationary modulation,
without ramp limits or a flow hysteresis.

The initial operating point is the station evaluated at that flow and supply
setpoint. Its primary return follows the exchanger duty, not the demand CSV's
reference return. Direct solar and serial buffer/PTES exchangers preheat this
return first, subject to their existing flow, temperature-margin and accepted-
interval inventory limits. The boiler request is the remaining enthalpy lift
`max(0, m_dot*cp*(min(T_setpoint,T_boiler_ceiling)-T_return)-Q_preheat)`.
The cascade evaluates that request from committed states and returns actual
interval-mean water heat. The request and boiler candidate are held while a
bounded stationary return solve closes the station duty against available
source heat to 1e-6 W. Starting, disabled, minimum-load-limited or rating-limited
boilers can therefore leave supply below setpoint without canceling a required
start. Full available boiler heat at the initial point reaches the setpoint;
insufficient station capacity can still leave unmet duty at that temperature.

The actual-power solve recomputes preheat and PTES inlet/flow at each return
trial. If the return bracket collapses across the PTES minimum-discharge-lift
switch, the ideal discharge valve modulates flow at that minimum lift. A
bounded power solve between bypass and full admissible flow closes the same
1e-6 W balance while retaining the held boiler request and actual output.
Other convergence failures remain errors and report return and power-residual
brackets. This is an algebraic physical balance; PathSim retains integration
and scheduling ownership. No source or boiler state commits in this solve.
The single-storage house assembly retains its existing flow controller and
mixing/bypass ports, replacing the load's extraction law and fallback balance.

Routed `consumers.csv` exports actual `supply_temperature_deg_c`,
`return_temperature_deg_c`, `mass_flow_kg_per_s`, `delivered_power_kw`,
`demand_power_kw`, `unmet_power_kw` and `capacity_power_kw`, plus
`supply_setpoint_temperature_deg_c`, `boiler_request_power_kw`, `boiler_heat_power_kw`
and `supply_deficit_temperature_k` (nonnegative, zero without flow). These
held accepted interval observations are also `network_*` storage channels; the initial row
is a zero-duty placeholder. Manifest metadata declares °C (K for the deficit), kg/s and kW and
`interval_end` timing. Delivered/unmet energy remains in existing cumulative
routing channels. Export independently checks the exchanger law, primary
enthalpy and demand split to 1e-5 W, alongside storage/interface/network/system
energy gates. Candidate observations and energies commit only on acceptance;
rejected attempts and fresh-run reset preserve the established lifecycle.
`routing_summary.json` additionally reports `unmet_heat_kwh` and
`supply_below_setpoint_time_s` separately. The latter sums actual accepted
interval durations with active flow and supply deficit greater than 1e-6 K
(to exclude roundoff); no-flow placeholders contribute no time. Existing energy
summary fields keep MWh. An export gate also checks active pump bounds and
zero flow without demand.
See `tests/test_substation.py` for full coverage, low supply, standstill,
YAML selection, integrated PTES response, reset and rollback checks.

### Dynamic pellet boilers and cascade

`pellet_boiler_dynamic` is a selectable heat-generator model with the same
water ports as the simple boiler. Each component owns its immutable design:
nominal/minimum water-side power, positive start duration, fuel start energy,
and efficiencies at minimum/nominal load (linear interpolation between them).
Schema 0.2 uses `nominal_heat_power_kw`, `minimum_heat_power_kw` and
`start_energy_kwh`; normalized
runtime quantities are W, s and J. Efficiencies are dimensionless in (0, 1].
Minimum power must be strictly below nominal power. The existing simple model
retains its instantaneous behavior.

The implemented runtime is the `direct_buffer_ptes` assembly with separate
`boiler` and `boiler_2` components, explicitly connected in series downstream of
storage. `pellet_cascade` owns the lead actuator and named follower. Its
configuration owns enable, maximum water temperature, restart hysteresis above
minimum power, follower on hysteresis above lead rating, and follower off
hysteresis below lead rating. These thresholds use kW in schema 0.2 and W in
canonical configuration. In the substation assembly, cascade demand is the
held setpoint enthalpy lift after direct solar and both storage preheaters, as
described above. Other routed consumers retain their residual-duty request.
The follower's minimum stable output can reduce the lead's allocation; both
remain within their ratings. During follower startup, the lead allocation uses
the follower's actual interval-mean water heat, including intervals crossing
startup completion. The lead continues supplying the residual up to its rating;
commanded but unavailable follower heat never displaces lead heat. This avoids
a downward supply jump at staging in the substation's algebraic return balance.
Fixed lead order is intentional; there is no
runtime-balancing rotation.

`pellet.BoilerState` is immutable and independent of PathSim. Modes are 0 off,
1 starting, 2 running. A held positive request initiates a start; its fuel is
consumed uniformly over the start duration and entirely counted as start loss.
Startup delivers no water heat. A partial/aborted start consumes only its elapsed
fraction; restarting increments starts and requires the complete start duration
again. The pure interval candidate splits startup completion exactly, even when
an accepted interval crosses it. Running time excludes startup. Running fuel
is useful water heat divided by efficiency; combustion loss is their difference.
There is no retained metal/water thermal inventory, standby loss, post-purge,
minimum on/off timer or electrical parasitic demand in this first model.

The controller stops below minimum stable load and restarts above minimum plus
restart hysteresis. No surplus is dumped into the network or stored implicitly.
Low-load demand while off and startup shortages are explicitly unmet heat.
Continuous service below minimum would require an explicit boiler-buffer
charging circuit and temperature controller; the current solar buffer has no
boiler charging path. A varying load can switch the boiler off and on through
these thresholds; this is not a duty-cycle approximation below minimum power.

`RoutedStorage` computes private boiler candidates during each coupled trial,
always starting from committed states. Only accepted `sample` commits them;
rejection discards candidates and counters. Reset starts both boilers cold/off
with zero counters. Temperature-only restart files retain their existing meaning
and do not resume boiler startup/counters. Native `boiler.csv` and `boiler_2.csv`
contain mode, remaining startup time, starts, running seconds, useful/fuel/start-
loss/combustion-loss cumulative kWh and interval-mean water power in kW. The manifest
identifies modes and channels; `routing_summary.json.boilers` reports each unit.
Each fuel balance checks `fuel = useful + start_loss + combustion_loss` using
1e-3 J + 1e-8 times fuel energy; an additional check equates summed boiler useful
heat to the independently accumulated network pellet heat. `fuel_system` also
closes the whole-system balance directly against fuel and both boiler losses.
Existing network,
storage, substation and whole-system water balances remain acceptance gates.

The six-hour [synthetic example](../examples/pellet_cascade/README.md) exercises
startup, single-unit supply, follower staging, hysteresis, low-load shutdown and
restart. Tests also force PathSim event rejection and compare committed snapshots
including boiler states/counters, verify exact startup splitting and aborted
starts, and check deterministic fresh-run replay.

### Functional routing names and terminal summary

The routed assembly accepts `buffer_charge_pump`, `buffer_discharge_pump`
and `network_supply_pump` for the legacy roles `existing_pump`,
`buffer_load_pump` and `load_pump`. Original IDs are preserved in validated
configuration and manifests; declaring both aliases for one role is rejected.
Legacy YAML and saved results remain readable without migration.
In the common field, buffer charging flow is a fraction relative to
`solar_pump.mass_flow_kg_per_s`, not a fixed pump operating point.

Routing summaries add receiver-based MWh aliases `solar_buffer_charge`,
`solar_ptes_charge`, `solar_direct` and `solar_network`; legacy fields and
native channels remain available. `solar_thermal_demand_coverage_percent`
uses requested heat; legacy `solar_share_percent` retains delivered heat as
its denominator. `solar_network` is delivered minus pellet
heat and includes initial storage inventory, without an origin tracer.
The CLI shows only available totals, hours below setpoint and balance status;
failed tolerance gates retain exit status 1 and are named in the summary.
Machine-readable checks remain in `energy_balance.json`.
Solar thermal coverage uses consumed non-boiler network heat / requested heat,
including initial storage heat. Collector production is not this numerator.
Optional `pv_consumed_mwh` / `electricity_demand_mwh` routing totals enable PV
coverage only with explicit consumption allocation; generation alone does not.
Missing quantities and zero demand omit coverage. Current thermal scenarios
have no electrical consumption allocation and therefore show no PV coverage.
The same summary is used for profiled runs. Single-store weather runs use
available cumulative J totals from the balance, converted to MWh; unassigned
solar production does not yield a coverage percentage.

### Stratified buffer in the routed assembly

`direct_buffer_ptes` also accepts `stratified_water_1d` for `buffer` with the
existing geometry, port-height and initialization contracts, with constant or
surface ambient losses (transient ground is rejected for the buffer). Solar-70
selects a provisional 15 m³ cylinder, 3 m high (derived diameter 2.523 m), five
layers, total constant-ambient UA 15 W/K, and water conductivity 0.6 W/(m K).
Charge ports are top-in/bottom-out; discharge ports bottom-in/top-out. Its
uniform initial 50 °C and ambient 20 °C retain the mixed baseline conditions.

A joint four-variable Newton residual closes both stores' interval-mean charge
and discharge outlets. Solar charging observes the buffer's committed charge
inlet layer for admission, its interval-mean charge outlet for return enthalpy,
and its interval-mean discharge outlet for network preheating. Storage-side
exchangers remain ideal; actual charging branch flow and an enthalpy-derived,
bounded discharge flow become the buffer's two balanced port streams.
Each residual evaluation starts from private model/state copies. PathSim
acceptance commits both water stores, soil, counters and controls together;
rejection discards both candidates. The original mixed-buffer path remains
available. Buffer CSV adds native layer, top, port, stored-energy and interface
channels; restart files contain `temperatures_deg_c` for stratified buffers.
The existing buffer, interface and whole-system conservation gates apply.


### Coupling work diagnostics and immutable calculation caches

`TwoCircuitStorage.coupling_statistics` reports residual and Jacobian
evaluations, convergence-test iterations, private storage copies/advances,
convergence failures, and maximum converged temperature/enthalpy residuals.
Counters include rejected work and recovered active-set failures, survive
`revert`, and clear on `reset`. They are diagnostics, outside the transactional
physical snapshot. In the joint solve the outer residual count is joint work;
the buffer's separate counters count its own copies and advances. PathSim's
implicit iteration count does not describe this Newton solve.

The pure aggregate-substation operating-flow result has a bounded process-local
LRU cache (256 entries), keyed on the immutable station's three parameters,
supply setpoint, cp, demand and both flow bounds. The immutable pipe factory
has a 128-entry cache keyed on length, linear heat loss and ambient temperature.
Neither cache contains runtime/controller state. Both can safely survive reset
and restart; changing a design parameter produces a different key. Their
`cache_clear`/`cache_info` methods support explicitly cold benchmark runs.
Stratified buffer observations use public `to_array()` and slice assignment
for the appended channel block, preserving prefix publication and accepted-step
semantics. The performance study and numerical limitations are documented in
[the quick-win study](performance_quickwins.md).

### Isolated prescribed-flow thermal junction prototype

`junctions.ThermalJunction` extends the physical-port conventions in section 5
with a pure, unregistered zero-volume mixing evaluation. Boundary flows use
positive-into-component signs and the existing plant medium identity and
`Water` properties. All flows are externally prescribed; the model validates
mass and enthalpy and calculates outgoing temperatures. Reversal requires a
new upstream temperature; all-zero flow has no transported temperature or state.
It imports no PathSim and adds no pressure solver or coupling algorithm.

`junction_reference.two_header_storage` reduces two independent circuit flows
to signed net flow through physical upper/lower storage connections. Optional
TES-1D tests compare this external-header formulation to actual shared-node
mixing, preserving geometry, diffusors, buoyancy and interval-mean withdrawals.
The existing directed pair registry, production YAML schemas and Tempelhof
routing remain unchanged. The proposed port/YAML extension, analytical example,
equivalence conditions, tolerances and adapter recommendations are documented in
[thermal junctions](thermal_junctions.md).

### Isolated native PathSim lifecycle and interval coupling proof

The C1 experiments in `enersyslab.experiments` and `examples/pathsim_native`
verify native dynamic feedback, a genuine memoryless two-header hydraulic loop,
and private TES-1D interval responses. They do not register models, alter YAML
schemas, or replace the production runtime. Existing `MixedWaterTank`, controller
functions, `ThermalJunction` and the two-header reduction remain the domain models.

The experimental `interval_contract` separates held boundaries, instantaneous
observations, interval withdrawal means, signed integrated mass/enthalpy, private
candidates and accepted commits. `external_interval.ExternalTES` implements that
contract without importing PathSim or plant policy. `interval_pathsim` depends on
the contract and PathSim; assembly callbacks own topology and circuit behavior.
External numerical methods and explicit single-step eligibility are declared;
unsupported explicit intervals fail before advancement. Full candidate copies
isolate external physical state, numerical caches and mutable collaborators.

Native `update(t)` resolves instantaneous algebraic relations. It carries no
communication interval and must not commit external state. The thin coordinator
uses native `buffer/step/revert/sample`; it evaluates whole-interval candidates
in `step` and commits only in accepted `sample`. PathSim retains integration,
event scheduling and rejection decisions. There is no second scheduler, generic
numerical solver, adaptive coupling-strategy selection or production migration.
The [C1 investigation](pathsim_architecture_investigation.md) documents exact
pinned lifecycle semantics, conservation/rollback evidence, substantial native
loop overhead, remaining transactional/temporal limits and the go/no-go decision.

### Isolated reusable solar operation prototype

`solar_operating_point` provides a receiver-independent experimental domain API:
`CollectorModel.evaluate` computes physical heat at prescribed flow;
`NativeCollector` wraps the existing analytical collector with a copied immutable
parameter mapping; `SolarCircuit.solve(OperatingInputs, SolverOptions)` composes
that model with optional existing `ThermalPipe` instances. Results distinguish
collector heat, delivered heat, signed pipe losses and curtailed potential.
All domain values use SI; configuration validation and unit conversion remain
at the existing boundaries. No new registry, port abstraction or production
YAML schema is introduced.

`LocalSolarController.decide` receives external delivery requirements, flow
limits and permission plus explicit immutable `ControllerState`; it returns a
candidate `SolarDecision`. Repeated calls do not advance state. The integrating
runtime owns atomic acceptance/discard with physical state, reset and event
scheduling. Receiver identities, priorities, capacities and branch allocation
belong to a supervisor/assembly; return mixing belongs to `ThermalJunction`.
Instantaneous observations and interval-mean coupling returns are distinct
caller-selected inputs; neither is inferred from a temperature value alone.

The implementation has analytical lossless native flow inversions and a bounded
sample/peak/Brent search with SciPy bisection and checked-sample fallback.
Physical admission is independent of root convergence. Search scope is reported
explicitly: finite sampling is not a guarantee of exhaustive feasible-interval
detection for arbitrary discontinuous or narrow branches. Production routing,
TES coupling and conservation gates remain unchanged. Proposed registration,
YAML representation and thin future PathSim integration are documented with
the validated limits in the
[solar operating-point investigation](solar_operating_point_investigation.md).

### Explicit numerical execution groups (C2a experimental proposal)

Logical component composition and numerical evaluation can be selected separately.
`experiments.execution_groups` composes existing `ThermalJunction` instances and
replaceable temperature laws through one residual, evaluated by explicit affine
elimination or SciPy's existing nonlinear root API. `execution_pathsim` publishes
the grouped result as a memoryless PathSim function; native ODE integration,
outer graph loops, scheduling, events and step acceptance remain with PathSim.
Native component blocks remain an explicit alternative. No graph partitioning,
solver selection, configuration compiler or production migration is introduced.

`experiments.interval_group` extends the C1 held-interval contract with stable
member-ordered boundaries, observations and exchanges. Two thermally connected
TES-1D models share one residual vector and one acceptance unit. Each trial
starts from complete private model/state copies; every interface and member
balance must close independently. All members prepare before any state is
installed, using an audited callback-free assignment phase. Preparation failure,
rejection and reset cannot partially advance the physical group. Atomicity is
limited to single-threaded acceptance with the audited adapters, not arbitrary
external callbacks or process-crash recovery. Explicit single-step eligibility
remains a per-member checked capability, without fallback.

The [proposed contract and C2b gates](execution_groups_contract.md) specify
ownership, units, lifecycle and the bounded future configuration boundary.
The [German investigation](execution_groups_investigation.md) records measured
speedups, remaining copy/root costs, temporal errors, production-Newton
comparisons and actual PathSim rejections. Production runtime, schemas and
standard numerical settings remain unchanged.

### D2 reusable solar model and sampled-control intermediate state

The isolated D2 modules retain production routing and default configuration.
`solar_control` supplies immutable instantaneous observations and pure sampled
candidate transitions, independent of physical fidelity and PathSim.
`dynamic_solar` supplies inventory-conserving lumped collector and pipe models;
`solar_search` adds certified native target-feasibility paths with the existing
checked general fallback. `NumericalDiagnostics.scalar_residual_evaluations`
has a backward-compatible zero default and distinguishes target-expression work
from physical collector evaluations.

`experiments.solar_comparison` builds A–D on the C1 native acceptance lifecycle;
PathSim owns sampled events, numerical integration and recording. Its separate
validated example YAML does not extend production configuration. The physical,
control, rollback and energy contracts, coefficient compatibility and remaining
model limitations are documented in [D2 interfaces](dynamic_solar_interfaces.md).
The reduced investigation is in the [German D2 report](dynamic_solar_control_investigation.md).

### Bounded modular YAML builder (C2b)

`modular_config.load_modular` and `modular_runtime.build_modular` provide a
reusable, explicitly bounded alternative assembly. Entry points are
`enersyslab validate-modular <scenario.yaml>` and `simulate-modular ... --output
<directory>`; TES execution requires the `tes-1d` extra. Existing `validate`,
`simulate`, production routing and standard configuration retain their contracts.
The runnable examples are in `examples/modular_thermal/`.

The shared model registry now describes bidirectional ports separately from
unidirectional paths. `tes_1d_two_port` registers the audited lossless,
constant-property, upwind TES subset with physical upper/lower point ports;
`thermal_junction` registers the three-port mixing law. `bounded_heat_demand`
registers the existing `delivered_heat` and `heated_outlet` composition: requested
power is derated below required supply and capped by the prescribed flow and
minimum return. It is distinct from the existing ideal full-extraction load.
No physical equation or generic solver is added.

Plant YAML owns components, media, complete identified port connections, layout
roles and numerical groups. Controls own the sole charge-pump actuator and its
sample period; scenario YAML owns initial layer temperatures, independent load
flow, demand, permission, temperature requirements and piecewise-constant input
epochs. All three use the existing schema 0.2 unit normalization into canonical
0.1 SI. Duplicate YAML keys and interface IDs fail before graph construction.
The logical graph is verified against the declared bounded layout. Exactly one
root `AlgebraicGroup` owns the memoryless circuit and one `IntervalCoordinator`
owns the external TES state (a single store in the original C2b layout). Groups
must partition the logical components; C3a extends interval ownership below.
The only topology variation is a second stationary supply pipe; equal supply-pipe
ambient temperatures permit exact series-UA composition for inverse control A.
Every pipe's configured ambient is respected independently of collector weather.

The algebraic group closes two header temperatures against interval withdrawal
means. The interval residual passes the guessed inlet temperature to a private
TES candidate; its final closure checks each component enthalpy identity and the
net storage exchange independently. `iterative` and guarded `explicit-single`
are explicit choices. The latter requires the explicit external method and an
actual single internal substep on every attempted interval, with no fallback.
The audited adapter additionally accepts initial SI layer profiles; its previous
default remains unchanged. C3a adds joint multi-storage groups to this YAML subset as described below.
D2 dynamic models remain available through their existing assemblies.

Native PathSim Schedule events stage input and controller changes; accepted
sampling commits them for the next interval. Controller A reuses the production
inverse operating-point function at each tick; C reuses the sampled feedforward/PI
controller. Actual stationary circulation still requires strict receiver admission
at the held flow. There is no fictitious warmup inventory. The initial command
is computed from the initial state on reset. PathSim owns time, event alignment,
trial rejection and acceptance. No external LTE estimator is claimed, and a
conservative energy balance does not establish communication-step accuracy.

Accepted result times and actual dt, work counts, independently accumulated
component/interface energies and total inventory residual are exported to
`modular_result.json` in common engineering units. A revalidatable configuration
snapshot is saved alongside it. Interface gates retain `1e-3 J + 1e-8 * scale`
and initially `1e-10 K` closure; total energy is checked independently.
C2d revises only the modular algebraic temperature setting as described below. The reference tests
cover charging, discharging, simultaneous operation, standstill, off-grid input
events, reset, real LTE rejection and explicit-step capability rejection. This
is not an arbitrary hydraulic compiler, automatic partitioner, multirate engine,
or a migration of Tempelhof.

C2c's [integrated solar/TES comparison](solar_tes_c2c.md) uses this unchanged
builder with `examples/solar_tes_comparison/` design/control YAMLs. Its offline
script generates private weather entry points and instruments accepted exchanges
and work; it adds no model, configuration interface or scheduler. Both A and C
already hold flow commands across the outer TES residual. The original C2c full-week attempts
failed the algebraic closure gate, including at 30 s. C2d resolves those cases;
C2c's historical partial-run measurements retain their original scope.


### Modular coupling robustness (C2d)

The bounded modular assembly solves the stationary heating branch separately
from receiver admission. It rechecks delivery against the original required
supply, positive net heat and source temperature cap. If full held-flow delivery
has no resolved admissible closure, the solar valve closes for that evaluation;
load and storage remain coupled through the existing ThermalJunction components.
This explicit curtailment policy adds no collector warmup inventory, reduced-flow
search, fictitious heat or retrospective energy correction. The stateful sampled
controller remains independent. In particular a WARMUP command need not deliver.

`AlgebraicGroup` optionally reuses validated numerical solutions and tries three
deterministic alternative seeds. Seeds are numerical hints, not physical state;
every use recomputes residuals against current boundaries and branch, and reset
clears them. Trial, rejected and curtailed work remains visible in work counters.
The branch override is local to evaluation and clears on failure as well.
External TES candidates, actual exchanges, controller state, and accepted energy
ledgers still commit only through native PathSim acceptance.

The existing modular execution-group configuration accepts optional positive,
finite `temperature_tolerance_k` (K, no offset). Omitted/null retains 1e-10 K
for both groups. The C2d comparison plant explicitly selects 0.001 K for its
algebraic group. These are separate gates; neither replaces physical admission nor component/interface
energy checks. The C2d synthetic regressions also exercise 0.01 K. All internal
TES, component, interval and total energy gates retain their strict existing
absolute-plus-relative limits. The generic experimental group keeps its 1e-10 K
default; production runtime and standard configurations are unchanged.

`iterative` remains the explicit reference choice. The existing conservative
`explicit-single` uses last accepted layer observations for the temporal storage
boundary while resolving immediate hydraulic mixing algebraically. It requires
the explicit TES method and an actual single internal step on every attempt;
implicit integration or explicit substepping cannot use this strategy. Actual
TES withdrawal means and exchange energies are checked after advancement. A
small storage with large exchanged layer fraction can therefore require smaller
communication steps or iterative coupling; there is no automatic strategy switch
or added approximate strategy.

Modular results additionally expose signed and cumulative absolute net TES
interface errors, actual signed/absolute net TES exchanged energy, initial/final
inventory, algebraic maximum residual and retry/curtailment work counts. The
relative absolute interface error uses sum(abs(net TES interval exchange)) as its
denominator (null at zero throughput), excluding gross header bypass
circulation. Existing independent per-component absolute errors
remain available. Neither this ratio nor conservation establishes temporal
accuracy. See [the German C2d result report](modular_coupling_c2d.md) for the
bounded weather-week and scaled seasonal-store comparison and limitations.


### Modular storage integration (C3a)

The modular registry entry `tes_1d_storage` is an upper/lower point-port view of
existing TES-1D physics, not a new storage model. Its parameters reuse
`StratifiedParameters` with an explicit `solver` choice (default `explicit`).
The four existing charge/discharge elevations must coincide at the top/bottom
endpoints; interior ports are outside this view. Cylinder and truncated-pyramid
geometry, derived layer volumes, constant-ambient and separate lid/side/floor
losses, and transient ground reuse `adapters.tes_factory.create_storage`.
This factory is extracted from the existing production adapter, which continues
to use the same equations and default explicit solver. The external interval
adapter remains independent of PathSim. The old lossless `tes_1d_two_port` and
all existing single-store YAMLs retain their defaults.

The bounded layout optionally adds `layout.buffer`. Its only additional topology
is a series storage branch: hot header → first store upper/lower → buffer
upper/lower → cold header, with the shared internal connection expressed through
the registered bidirectional ports and an identified YAML connection. Existing
`ThermalJunction` laws mix the hot/cold header streams. Series flow is prescribed
by the existing solar/load flow difference, and reverses during discharge; no
hydraulic network solver, independent store routing or Solar-70 policy is added.
Each store has independent design, initial water/soil profiles and constant
scenario boundaries in `storage_inputs`, reusing `StratifiedInputs`. Weather
boundaries are not yet supported in this modular storage contract. Ground needs
exactly one initial scalar or water-layer × ground-cell profile, a far boundary,
and a scenario maximum dt respecting the existing explicit RC stability limit.

One existing C2a `IntervalGroup` owns both exact audited `ExternalTES` members in
layout order. The existing coordinator solves their joint four-temperature
residual, checks each member's independently predicted net circuit exchange via
optional `AssemblyEvaluation.member_powers_w`, and separately gates the shared
connection. Every member prepares before any physical installation. Ground state
finiteness and its independent energy ledger are checked during preparation as
well as in final results. Actual external exchanges, physical state and caches
commit only at accepted PathSim sampling; reset recreates both water and soil
initial states. There is no additional scheduler, external LTE estimator or
retrospective energy correction. Existing energy and temperature tolerances remain.

Coupling strategy remains explicit and group-wide. `iterative` permits external
explicit substeps or implicit water integration; in this C3a layout transient ground uses explicit
TES integration and iterative communication coupling only. The routed C3f
layout below separately supports guarded explicit external coupling. `explicit-single`
requires explicit integration, no transient ground, and exactly one actual
internal substep for every member on every attempt. It retains immediate header
mixing and checks actual withdrawal means after advancement. Large layer volume
alone does not establish eligibility: geometry-specific volumes, flow and
conduction determine the external substeps. Mixed coupling strategies would need
a different residual/capability contract and are deferred; use joint iterative
coupling when either member is ineligible. No automatic fallback is introduced.
The limited fixed-loss PTES comparison does not establish explicit suitability
for transient ground or long-term accuracy.

`examples/modular_storage/coupled.yaml` exercises charging, standstill and
reverse discharge of two unequal, thermally connected stores. Results add a
`storages` mapping with independent water inventories, actual net port/loss
energies, accepted upper/lower histories, final water/soil profiles and ground
transfer/inventory/far-boundary ledgers. Existing circuit claim energies retain
their meaning: zero-valued `.net`/`.exchange` claims are conservation checks,
not per-store exchanged energies; those are `storages.<id>.port_energy_j`.
The existing top-level temperature history follows the two outer storage-branch
endpoints; `final_temperatures_k` retains the primary store profile. Group work
counts sum members. See [the German C3a report](modular_storage_c3a.md) for scope,
strategy recommendations and validation. Production routing, Solar-70 parameters,
standard configuration and dependency pins are unchanged.

### Modular pellet heat supply (C3b)

The existing modular CLI also accepts the explicit entry discriminator
`modular_version: heat-supply-1`. `heat_supply_config.SupplyConfiguration`
validates a bounded lossless series circuit: one variable network pump, two
independently configured dynamic pellet boilers and one aggregate substation,
with a complete identified return path. Plant, controls and scenario retain
separate schema 0.2 boundaries and canonical SI validation. The shared registry
and production configuration are unchanged. Layout IDs, ordered boiler ownership
and all design/control parameters come from YAML; duplicate/missing connections,
wrong media/models, conflicting state/actuator ownership and incomplete execution
group membership fail before simulation. This layout is an explicit assembly,
not an arbitrary topology compiler. The original modular solar/TES layout remains
available without changes and no C3a implementation is required.

`heat_supply.cascade_interval` is a pure composition of the existing
`controllers.pellet_cascade_command` and `pellet.boiler_interval`, including the
production adapter's compensation against actual interval-mean follower heat
during startup. Explicit design parameters, committed states, demand and control
configuration yield immutable candidate states, commands and actual powers.
Boiler modes, minimum/nominal power, startup splitting/loss, interpolated
running efficiency and fuel counters keep their existing meaning. There is no
new dispatch strategy, subminimum modulation, surplus sink or fuel-mass estimate.
Initial modes and remaining startup times belong to the scenario, with counters
starting at zero; these are initial conditions, not a full restart format.

`heat_supply.supply_interval` composes that controller/model API with the existing
`AggregateSubstation` and its bounded variable-flow operating-point calculation.
The pump is sized at the scenario supply setpoint; the cascade request is the
same temperature-ceiling-limited enthalpy lift used by production routing, held
before evaluating startup availability. For this circuit without storage or
pipe loss, delivered boiler power Q directly inverts the station relation
`Q = conductance(m_dot, cp) * (T_supply - T_secondary_return)` when supply is
limited. At full requested duty the specified supply operating point is retained
because demand throttling makes hotter solutions nonunique. Return, capacity,
delivered duty and unmet demand are evaluated by the unchanged epsilon-NTU model.
With positive target duty but no available heat, supply/return equal the fixed
secondary return; at zero target duty or standstill temperatures are finite
setpoint proxies without transported enthalpy. No primary water inventory or
startup thermal mass is introduced.
Heating-curve design fields remain validated but explicit scenario demand and
setpoint are used in this subset.

Physics and local control import no PathSim. A separately declared numerical
`interval/analytic` group owns the circuit's candidate lifecycle through
`heat_supply_runtime.SupplyCoordinator`. Native Schedule events align forcing
changes; RK trial stages reuse a private analytic candidate and native accepted
`sample` commits both boiler states, all counters, observations and ledgers.
`buffer`/`revert` discard candidates. PathSim remains the sole clock and acceptance
owner. There is no additional scheduler, generic solver or external LTE claim.
Startup completion is split exactly by the existing model even inside a step;
controller allocation is held over each actual interval, as in production.

Accepted endpoints and actual dt, interval-mean powers/network operating points,
endpoint boiler modes and cumulative useful/fuel/loss counters are exported in
`modular_result.json`; initial state at time zero is separate. A revalidatable
`modular_configuration.json` accompanies it. Saved quantities use °C/kW/kWh,
while domain values and conservation checks use SI. Independent boiler useful
increments, primary enthalpy, demand split, whole water balance, individual fuel
balances and the fuel-system balance use the established `1e-3 J + 1e-8 * scale`
gate. Direct inversion introduces no new iterative coupling tolerance. Independent
scalar-root tests check the limited-supply inversion to 1e-10 K and primary
enthalpy to 1e-7 W on the small reference. These are regression tolerances for
this stationary composition, not a general temporal accuracy claim. The targeted
1/7/19 s comparison and limitations are in the
[German C3b report](modular_heat_supply_c3b.md); the runnable fixture is
[modular heat supply](../examples/modular_heat_supply/README.md).

### Integrated modular baseline (I3)

C3a storage and C3b heat supply coexist on the I3 baseline. The common CLI,
model registry and parameter contracts serve both bounded assemblies; their
configuration discriminators, runtime builders and acceptance units remain
separate. No combined solar/storage/boiler assembly is implied. See
[the I3 integration report](integration_i3.md) for validation and concrete C3c
integration points. Existing production behavior and Solar-70 parameters remain
unchanged by the integration.

### Shared modular plant runtime (C3c.1)

The historical I3 separation above is superseded for modular graph construction
and acceptance by `modular_config.ModularConfiguration` (`plant-1`) and
`plant_runtime`. One plant-wide component/port/group namespace composes explicit
bounded solar/storage and boiler/substation assemblies. Controls, forcing and
initial state retain separate ownership. Legacy YAML entries and configuration
imports remain supported through the same shared graph and acceptance path.
Numerical assembly builders contribute blocks and connections without creating
an engine; one native PathSim simulation owns all timing and accepted samples.

A first sampled barrier prepares storage groups, boiler/cascade candidates,
sampled controller transitions, energy ledgers and accepted observations before
any physical installation. Preparation failure discards candidates and aborts
without committing another participant. Installation contains only prepared
assignments and record appends; PathSim retains native rejection/reset ownership.
This adds no scheduler, numerical solver or physical state history. The existing
TES-specific `IntervalGroup` gains split preparation/installation while retaining
its compatibility `commit` method and exact audited member restriction.

The executable shared reference has two physically separate circuits. Coupled
storage flows and storage-preheated network routing still require their explicit
C3c.2/C3c.3 assembly capability; no arbitrary topology or complete Solar-70 plant
is claimed. See [the concrete integration interfaces](modular_plant_interfaces.md),
[the synthetic YAML](../examples/modular_plant/scenario.yaml) and
[the German result report](modular_runtime_c3c1.md). Production runtime, model
parameters, tolerances and dependencies remain unchanged.
### Independent storage boundaries (C3c.2)

Storage-specific Python assemblies can now supply independently prescribed
charge/discharge circuits and inlet temperatures for each `ExternalTES` member.
`StorageStreams.evaluate` composes the existing `ThermalJunction` header reduction;
there are still exactly two physical storage connections carrying signed net
flow. Circuit bypass and gross circuit energies belong to the assembly, while
external exchanges record actual upper/lower net port transport and withdrawal
means. `IndependentStorageAssembly` supplies per-circuit and per-member claims
to the existing coordinator and atomic storage group. The old series assembly
and C3a YAML remain supported.

`HeldBoundary` optionally carries air temperature sampled at committed interval
start and held over the entire attempt. `StorageEnvironment` reuses the existing
WeatherProvider and explicit scenario time offset; far soil, initial soil and
design parameters remain independent. TES-1D applies held air on private trial
copies without changing configured losses or committed ground/water state.
Transient ground with a small buffer retains joint iterative coupling; explicit
single-step coupling keeps its existing eligibility limits. Central modular
configuration/build/runtime changes are deferred to integration. See the
[interface contract and concrete C3c.4 requirements](storage_interfaces_c3c2.md)
and [German result report](modular_storage_interfaces_c3c2.md).
### Reusable routing and preheated network balance (C3c.3)

`routing_supervisor.RoutingSupervisor` exposes the existing production solar
priority and finite-UA network balance through explicit component roles,
observations, requirements, interval inventory limits and immutable routing
state. Components are supplied by the caller, independent of installation IDs.
A private compatibility view delegates to `solar_routing.route_heat` and its
piped/common-field compositions; no physical equation or dispatch policy is
copied. The common field retains its design-flow buffer share and conservative
buffer bypass, rather than introducing a new sequential allocation optimizer.

`network_interval` composes `route_substation_network` with the existing pure
`heat_supply.cascade_interval`. It retains the held boiler request, actual
startup-limited heat, serial storage preheating, finite-UA station solve and
PTES switching-valve treatment. Optional buffer/PTES discharge power caps further
restrict the production network's existing bounds; omitted caps preserve its
behavior. The separate lossless `supply_interval` inversion is not used.
Results distinguish requested, delivered and unmet heat and expose candidate
controller/boiler states with receiver powers and balanced PTES streams.

The caller supplies consistent storage withdrawal means and receiving-layer
observations. Nothing here advances storage, installs boiler/controller states,
schedules events or owns a clock. A combined runtime must prepare and accept
all physical, control and ledger candidates through one common barrier; these
pure functions add no independent commit lifecycle. Central modular builders,
production adapters and TES contracts are unchanged. Interface details, the
retained inverse-solar calculation limitation and deterministic reference
assemblies are documented in [the C3c.3 report](modular_routing_c3c3.md).

### Integrated modular solar/storage/network assembly

`plant-1` now also supports `RoutedLayout`, the bounded common solar-field,
independent PTES/buffer and serial boiler/substation assembly. This completes the
physical coupling deferred in C3c.1–3 above, while retaining those earlier solar,
series-storage and separate supply capabilities. Explicit YAML roles resolve
registered components, controls and state ownership. Solar-70's migrated YAML
preserves the original physical parameters and control settings; the old YAML
and production runtime remain comparison references.

The numerical contribution composes the existing `RoutingSupervisor`, thermal
headers, `StorageStreams`, audited external TES group and joint iterative
coordinator. Header mixing sees actual interval withdrawals; physical TES ports
see only net transport, with separate independent gross circuit claims. Held
weather air is distinct from initial/far soil. One plant-wide acceptance barrier
prepares water, ground, boilers, routing state and all energy books before any
installation. PathSim continues to own events, time and rejection. There is no
new simulation engine, physical model, sequential charging strategy or automatic
solver choice. The existing common result archive records accepted intervals,
SI channel semantics, source provenance and component/interface/system balances.
Presentation/restart compatibility is implemented below; broader seasonal
validation remains separate follow-up work. See the [extended shared interface contract](modular_plant_interfaces.md#integrated-routed-assembly) and the [runnable Solar-70
entries](../projects/schloss_tempelhof/README.md#modular-solar-70-entry-points).


### Modular tooling and saved-run compatibility

Regular CLI validation and simulation select production or modular loading from
YAML, retaining the explicit modular commands. Duration and physical-state
overrides are revalidated before graph construction. Plant/control/design values,
physical equations, routing policy and numerical tolerances remain unchanged.
The effective normalized modular snapshot remains independently revalidatable.

`modular_results` adapts accepted runtime observations to the existing result
writers, channel metadata, calendar reducer and fixed replay roles. It adds no
reporting engine or physical solve. Both Plotly and Matplotlib consume the same
SI saved-run reader and curve preparation, including the existing point budgets.
Native accepted times and dt are unchanged. Water/ground profiles and inventories
are sampled from the actual candidate in prepare and appended only in install;
failed trials append nothing. Header temperatures and mass-weighted withdrawals
are interval means, distinct from endpoint temperatures. Initial unknown interval
observations remain missing. Report integrals use accepted interval claims and
actual dt; no endpoint-power integration or retrospective balance correction is
introduced. Calendar totals include source offsets and combined PTES/buffer
inventory, with boiler fuel/loss/start counters and routing splits. Monthly start
counts use endpoint events rather than interpolation into fractional starts.

Physical restart reuses the existing schema 0.2 temperature YAML for complete
per-storage water/soil profiles. Restart replaces initial conditions and resets
time, controller/boiler state and energy books; it does not restore a PathSim
checkpoint, solver caches or an old forcing position. Programmatic rejection
audits remain available. CLI runs retain native attempt decisions but skip full
per-attempt fingerprints, and fingerprints inspect only current state and the
last accepted row, never complete historical row lists. Optional existing timing
scopes aggregate TES, execution-group, solver, recording and export costs without
installing instrumentation on ordinary runs. See the [usage sequence](../projects/schloss_tempelhof/README.md#modular-solar-70-entry-points)
and [shared interface details](modular_plant_interfaces.md).


### Routed storage simplification and bounded numerical work (C3f)

The routed interval group accepts `nonlinear_solver: production` or `hybr`
(default for existing YAML). Solar-70 selects `production` without changing
physical parameters. This reuses the established bounded damped Newton recipe:
40 convergence checks, 1e-4 K finite differences and six damping factors from
1 down to 1/32. A stationary header initialization and one direct substitution
precede a Jacobian when necessary. Every candidate is tested immediately against
`temperature_tolerance_k` (Solar-70 remains 1e-10 K); a converged candidate is
retained without another TES advance. `hybr` retains SciPy's 1e-10 relative
iterate tolerance and separate residual acceptance test. Neither setting replaces
independent port, circuit, member, water, soil, fuel or station balance gates.

Routing depends on header guesses and held committed observations, not the
candidate withdrawal argument. One-entry reuse within an attempt avoids repeated
supervisor, solar and boiler calculations at the same headers. The key includes
the blocked charge branch and is cleared by `hold`; no candidate/control state
survives a rejected attempt through this cache. Work counters include failed
attempts and active-set recovery; physical states and energy books remain
transactional. Histories grow linearly and are not copied inside residuals.

A routed `buffer` may select the existing `mixed_water_tank` registry model with
`volume_m3`, `ua_w_per_k` and scalar `temperature_deg_c`. The alternative remains
`stratified_water_1d` with its existing port geometry and profile. Both use the
same water properties, volume, total UA and controls. For model comparisons,
initialize the mixed temperature from the stratified volume-weighted inventory.
The mixed model has no layer conduction or stratification. As in the legacy
runtime, it receives held ideal-exchanger powers and uses
`MixedWaterTank.constant_power_temperature`; it is not a one-cell TES-1D model.
Its charge/discharge thermal exchanges carry zero mass. Recorded gross circuit
flows describe the ideal exchangers, while the adapter net water flow is zero.
Its two exchange energies represent positive charge and negative discharge heat,
not the absolute cp*T enthalpies at TES-1D upper/lower water ports. Scalar endpoint
observation, analytic loss integration and independent inventory closure are
preserved in the common result/restart tools. The adapter owns no clock or solver.

Only PTES header unknowns enter the production residual with a mixed buffer;
its accepted uniform temperature is held for routing, and its simple analytic
candidate is prepared with PTES, ground, boilers and supervisor state by the
existing plant acceptance barrier. `hybr` remains available for comparison with
the same physics and strict balance gates.

For this mixed-buffer routed layout, `strategy: explicit` with
`nonlinear_solver: production` closes only the instantaneous zero-volume header
mixing against accepted water observations, then advances PTES once for the
interval. TES-1D still chooses its internal water substeps and integrates its
transient soil. The old `explicit-single` guard is deliberately unchanged:
its original no-soil rule belongs to that historical fixture's capability audit,
not a physical prohibition on explicit external soil coupling.

The new explicit strategy checks actual TES withdrawal means and port energies
after advancement. It retains all existing strict conservation gates and records
signed and cumulative absolute interface errors; no approximate energy budget or
retrospective energy correction is introduced. One explicit upwind TES step uses
start-of-step withdrawal temperatures even though endpoint water/soil evolve;
this makes the external strategy conservative for the tested Solar-70 windows.
Multiple internal steps are not suppressed, but changed withdrawal means that
fail closure stop the run with an explicit diagnostic. Use `iterative` in such
cases; there is no silent fallback or general multi-step eligibility claim.
PathSim remains the sole time, event, rejection and acceptance owner. Neither
strategy estimates communication-step temporal error.

### Resolved numerical profiles for modular plants

A `plant-1` scenario may select `numerical_profile: detailed`, `engineering`
or `screening`. Validation fills a missing `max_dt_s` with 75, 300 or 900 s,
respectively. An explicit `max_dt_s` wins. Existing scenarios without a profile
still require their explicit maximum. Resolved serialization includes both the
profile and effective maximum; loading that snapshot preserves overrides. When
changing the profile in a saved snapshot, remove its resolved `max_dt_s` to use
the new default. Profiles never alter components, topology, controls, forcing,
storage solvers or execution-group strategies.

All three profiles retain the existing numerical safeguards: PathSim RKBS32
LTE tolerances 1e-8/1e-8, group temperature residual defaults 1e-10 K and
independent conservation checks 1e-3 J + 1e-8 times their local energy scale.
Existing group `temperature_tolerance_k` and `nonlinear_solver` overrides remain
available. C3g.1 adds explicitly assessed numerical requirements and interface
budgets below; the standard profiles retain their strict defaults.
The normalized configuration, result `numerical_settings` and common manifest
expose resolved maxima, group settings, fixed tolerances and recording policy.
Physical model/strategy compatibility and ground stability are validated before
execution. The initial PathSim dt is bounded by the configured duration because
PathSim 0.32.1 otherwise uses an untrimmed first step; subsequent adaptive
steps retain native endpoint clipping. A profile is a communication-accuracy choice, not a guarantee of
physical model accuracy or an estimator of external TES temporal error.

For routed assemblies, control decisions use committed interval-start
observations and held input data, and commit with the interval. Stationary
residual evaluations can call controllers repeatedly without committing them.
There is no independent fixed controller sample period in this assembly;
communication intervals determine control resolution. Other modular layouts
retain their configured native sampling events, which may shorten actual steps.
Hourly source boundaries (including non-hour-aligned offsets) and declared input
events also shorten steps. Irradiance and demand remain hourly interval means;
air temperature remains centre-linear and held at the accepted interval start.
TES water substeps are internal to one advance and do not call the plant solve.
Transient soil has a separate validated positivity limit, not a PathSim LTE
estimate. Recording retains every accepted time, dt, withdrawal mean, actual
port energy, initial routing observation and internal substep count.

The explicit routed strategy is strict by default. It is conservative for an explicit
upwind TES interval with unchanged withdrawal means, as observed in the four
Solar-70 windows even at 900 s. Different means after multiple water substeps
still fail the existing gates; select the existing iterative strategy in that
case. C3g did not introduce an approximation budget; C3g.1 adds the explicit
opt-in contract below. No energy correction or automatic strategy fallback is
introduced. Signed net and cumulative absolute circuit errors remain separate.
Use gross useful storage charge plus discharge as the diagnostic throughput;
absolute cp*T port enthalpy or stored inventory is unsuitable as an accuracy
budget denominator. See [profile usage and short comparisons](performance.md#numerical-profiles-and-short-accuracy-comparisons).


### Explicit numerical requirements and comparison contract

`plant-1` scenario `routed_numerics` separates numerical requirements from physical
plant parameters and controller operating limits. The validated SI fields are
`network_power_tolerance_w` (default 1e-6),
`solar_mass_flow_tolerance_kg_per_s` (default 1e-13) and
`interface_power_budget_w` (default zero). Positive finite solver tolerances and
a finite nonnegative budget are mandatory. Schema 0.2 YAML uses
`network_power_tolerance_kw` and `interface_power_budget_kw`, normalized once to
W; mass-flow tolerance remains kg/s. Normalized snapshots use schema 0.1 SI.
For example, the optional 0.1 W network criterion and 10 W interface budget are:

```yaml
scenario:
  schema_version: '0.2'
  routed_numerics:
    network_power_tolerance_kw: 0.0001
    solar_mass_flow_tolerance_kg_per_s: 1.0e-13
    interface_power_budget_kw: 0.01
```

The outer `execution_groups[].temperature_tolerance_k` remains independently
configured in the plant's numerical grouping, alongside `nonlinear_solver` and
`strategy`; it is not a physical store property. Effective numerical settings
and routed assembly applicability appear in results and manifests. Profiles
still supply only missing communication maxima and do not select these overrides.

The network criterion controls an approximate stationary constitutive equation.
Its station-law acceptance includes `dt * network_power_tolerance_w`; primary
water enthalpy, demand splitting, network source summation, collector/pipe balance
and boiler water/fuel checks keep their independent strict requirements.
A converged scalar root does not authorize changing an operating limit.

For an explicitly chosen external-interface budget B in W, the existing
`1e-3 J + 1e-8 * local useful energy scale` gate gains `dt * B` at each circuit
and each member interface. The group sum gains `number_of_circuits * dt * B`.
Routed accumulated circuit checks gain `2 * elapsed_time * B` per store and
whole-system checks `4 * elapsed_time * B` for their four interfaces. These are
bounds on approximated component-to-storage exchange, not relaxations of the
storage model's own mass, port cp*T enthalpy, water inventory/loss, ground or
boiler fuel invariants. Domain model acceptance remains independent and strict.
The default B=0 retains all original external-interface and system gates.
Errors remain observable as signed and cumulative absolute circuit energies;
there is no retrospective energy correction or state change to hide them.
Gross useful storage charge plus discharge is the throughput denominator.

The interval adapter's diagnostic solver calls, convergence tests, actual Newton
updates, residual and Jacobian evaluations and failures remain outside the physical
transaction. They include rejected work, survive `revert` and reset on a fresh
run. Routing diagnostics distinguish network calls/bisections/evaluations and
solar calls/Brent iterations/root evaluations/fallbacks from all operating-point
evaluations. They do not determine controls or accepted physics. The bounded
comparison API runs fresh validated configurations and records available shared
channels, runtime/work and failed checks without assuming component IDs or
calendar dates. It compares endpoint/interval channels only at matching actual
times and equal interval lengths; incomparable/missing histories remain explicit.
See [tolerance methodology and findings](performance.md#tolerance-sensitivity-and-reusable-comparisons-c3g1).

### Independent numerical benchmark documents

`numerical_benchmark` adds a separate version-1 YAML entry point over the existing
validated modular configuration and `numerical_comparison` runner. Windows define
calendar-relative source offsets, durations and optional initial-state/restart
inputs; each creates an independent initial-value problem. Candidate changes are
restricted to numerical profile/maximum, group residual/solver and routed numerical
requirements. Physical design, controls and inputs cannot vary between cases.
The reference runs once per configured repetition, without an extra warmup.
Accepted endpoints, held interval means, discrete interval flags/endpoint modes
and native energy totals have distinct comparison policies; unknown semantics
remain explicit. This supersedes exact-grid-only comparison for the new YAML
entry point while retaining that policy for legacy Python callers. Criteria add
application assessment without overriding runtime gates. JSON retains resolved
states, settings, per-window failures, work availability and provenance; summed
independent energies do not represent a seasonal trajectory. See the C3g.2 section
in [performance](performance.md) and the public modular-plant benchmark example.


The `compare-numerics` stored-performance mode reuses the same independent window
resolution and comparison runner. It adds phase timings and per-repetition work
snapshots outside the integration clock; optional native export runs once per
repetition. It never changes physical/runtime interfaces, numerical defaults or
acceptance gates. A versioned reference contains effective configuration with
content-addressed source paths, initial state, work and physical summaries.
Work/result assessment is independent of host timing; only repeated slowdowns
in a matching environment produce a confirmed timing-regression status. Missing
local inputs are explicit non-executable cases. See the stored-performance usage
in [performance](performance.md#stored-performance-regressions-c3h1).
