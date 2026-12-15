# C4c: buffered boiler cascade

## Scope and binding

`enersyslab.buffer_cascade` adds an isolated selectable `buffer_cascade`
strategy. It does not change the existing `pellet_cascade`, registered plant
schemas, runtime, assembly, numerical defaults or C3 reference configurations.
C4f must bind this additional strategy into the shared plant YAML/registry and
acceptance barrier. The standalone settings are validated with
`BufferCascadeControl.model_validate(yaml.safe_load(...))`, for example:

```yaml
model: buffer_cascade
buffer_on_delta_k: 3.0
buffer_off_delta_k: 10.0
charge_temperature_k: 348.15
maximum_buffer_temperature_k: 353.15
minimum_run_s: 1200.0
minimum_off_s: 600.0
stage_on_hysteresis_w: 0.0
stage_off_hysteresis_w: 20000.0
```

All domain quantities are SI. These uncalibrated settings are configurable;
absolute temperatures are K. Zero stage-on margin lets a 255 kW load stage two
250 kW units without a default 10 kW deadband. Boiler minimum/nominal powers,
startup duration, startup fuel and efficiencies come from the existing
`DynamicBoilerParameters` contract. The existing `boiler_interval` is called
exactly once per boiler per candidate; 600 s startup and 18 MJ startup energy
remain design inputs, not new global defaults.

## Inputs, state and acceptance

`buffer_cascade_interval(parameters, boiler_states, state, demand_w, buffer,
available, control, dt_s)` accepts any nonempty ordered boiler list. List order
is fixed priority; there are no component IDs or project constants. Residual
`demand_w` is the network duty after usable upstream solar/PTES heat, held at
the desired operating point. Actual startup heat must never feed back to cancel
that request during algebraic candidate evaluation.

`BufferObservation` supplies network setpoint, a representative buffer
measurement, charge/discharge interval limits and usable reserve above the
network setpoint. For stratification the adapter chooses an appropriate sensor
and computes capabilities from its actual layer/port model. The controller
imports no storage or simulation internals. Physical availability is independent
of a positive command: startup can produce zero actual water heat.

The adapter must conservatively bound charge/discharge by flow, temperature,
available inventory/headroom **and losses for the entire attempted interval**.
Charge headroom should stop at the smaller of the configured upper hysteresis
temperature, charging temperature and maximum buffer temperature. The controller
also disables charge at or above the source/max temperature, and disables
withdrawal at or below network setpoint. Usable reserve is an energy limit,
not total tank energy. Boiler direct supply requires the configured source
level to reach network setpoint. The adapter must enforce actual source and
storage interval temperature feasibility; these scalar observations are not a
hydraulic or heat exchanger calculation.

Persist `BufferCascadeState` and all `BoilerState` objects together in stable
configuration order. Controller state contains a charging latch and per-unit
running/off ages; boiler state owns modes, remaining startup time, starts and
energy counters. Running age excludes startup. `initial(count)` has zero off
age and deliberately enforces initial lockout. For known long-off boilers,
initialize off ages to at least `minimum_off_s`; for a running restart restore
ages, modes and remaining startup time explicitly. Dataclasses can be serialized
as named fields; restore tuple vectors and check ordering against plant identity.
This local restart contract does not extend the existing saved-result physical
restart into a full controller checkpoint.

Every result is immutable and private. Repeated calls from the same committed
inputs return identical candidates. Discarding a rejected candidate changes
nothing. C4f must hold inputs at accepted interval start, cache the controller
choice across algebraic evaluations, reject stale candidates, and atomically
install controller, boilers, storage and ledgers only at native acceptance.
Native PathSim events/ticks continue to own time. There is no clock, scheduler,
mutable cache or hidden counter here.

## Dispatch and conservation

With adequate buffer reserve, no new boiler is started. The reserve trigger
uses residual duty times the longest configured startup duration plus one
attempted interval, so it requests heat before reserve exhaustion. This is a
conservative held-load heuristic without forecasting. Low buffer temperature
latches charging until the upper threshold. Zero residual duty starts no new
charge cycle. Running units may continue through minimum run time, with minimum
output going to the buffer. Startup permission survives instantaneous changes
in available water heat.

Selected units receive stable minima, with remaining demand assigned in priority
order. The 255 kW case can use 180/75 kW. During follower startup the lead uses
remaining capacity, accounting analytically for startup heat fractions without
another boiler integration. Commands are additionally bounded by instantaneous
network plus buffer absorption, even for startup completion within a long step.
Unavailable units and disabled control stop immediately. If combined minima
cannot be absorbed, reverse-priority units are stopped and reported in
`safety_stopped`, overriding minimum run time. This can cause temporary unmet
demand; it cannot overfill the store to satisfy a timer. C4f also completes
the charging latch when this absorption safety stop removes all selected units,
so an unreachable exact upper threshold cannot cause off-timer restarts.

The candidate exposes interval means separately:

- total actual boiler water heat;
- boiler heat directly to network;
- boiler heat to buffer;
- buffer heat to network;
- unmet network duty;
- unabsorbed boiler heat (zero under valid capability inputs);
- commands, next states and safety-stop indices.

The identities are `boiler = direct + charge + unabsorbed` and
`demand = direct + discharge + unmet`. No simultaneous charging/discharging is
requested. No boiler path supplies solar/PTES. Startup fuel/loss remains in the
existing physical boiler ledger. Unmet duty is never added to delivered heat.
The mixed-tank test uses the existing `MixedWaterTank` analytical held-power
transition once per accepted interval, with the shared signed charge-minus-
discharge exchange. No extra storage integration is introduced by this strategy.

## Evidence and limits

Focused tests cover small load with surplus charging, reserve discharge, cold
start, modulation, arbitrary boiler counts, 255 kW sharing, 400 kW follower
startup, load drop/solar, full/cold buffer, minimum run/off times, safety override,
repeated/discarded candidates, restored controller state and multiple mixed-tank
charge/discharge cycles. Startup is checked at 75 and 300 s with the same 600 s
and 18 MJ design inputs. An insufficient source temperature cannot claim network
heat. These are isolated component tests, not a native PathSim integration test
of the new strategy; existing runtime regression tests retain that responsibility.

A local `timeit.repeat` measurement (three batches of 10,000 two-boiler
candidates, minimum batch) measured approximately 19 microseconds per candidate,
including design validation and immutable boiler transitions. Work is linear in
boiler count; there is no iterative solve or storage advance. This is isolated
cost evidence, not a full-plant speed or annual-accuracy claim. The production
path is untouched, so stored C3 timing/reference data are unchanged.

C4f remains responsible for hydraulic binding, conservative interval limits,
actual temperature/flow feasibility, independent physical energy/mass gates,
controller YAML ownership, complete checkpoint persistence and native rejected-
interval tests. Sensor aggregation, hysteresis and startup-reserve assumptions
require engineering calibration. Dispatch uses interval-mean boiler heat even
when startup completes inside an interval; it does not resolve a new hydraulic
operating point at the internal startup completion. C4f must check transient
reserve/absorption feasibility and use native event alignment where needed.
Sampling affects switching trajectories;
300 s is the engineering setting and 75 s the numerical reference, without any
new global tolerance or timestep default. No annual simulation was performed.

Validation on the task worktree:

- `uv run --locked ruff check .`: passed.
- `uv run --locked ruff format --check .`: passed.
- `uv run --locked pytest`: 1,412 passed, one optional profiling test skipped,
  149.58 s, with TES-1D installed. Existing plotting warnings remain.
- Focused buffer/pellet/modular heat-supply regressions: 76 passed, including
  the complete JSON checkpoint/discard test added after full-suite collection.
- The first full run lacked ignored local TRY input files (14 failures).
  Weather, solar and solar metadata were copied from the existing local data
  into the ignored worktree data path for the successful run. No data or
  simulation results are committed.
