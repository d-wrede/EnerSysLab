# D2 solar component interfaces

These experimental modules are reusable and independent of the production
routing defaults. Quantities in Python are SI. Investigation output JSON is a
machine-readable SI diagnostic artifact; the German report presents kWh.

## Physics and local control

- `SolarCircuit` / `NativeCollector` retain the stationary prescribed-flow
  heating physics and inverse-search API. `stationary_point(circuit, inputs,
  flow)` fixes both flow bounds: it performs one physical evaluation, with no
  inverse search. Admission is checked at the actual receiver boundary. Failed
  admission stops actual stationary circulation and exchanges; no fictitious
  warmup inventory or bypass is introduced. Its hot startup proxy is an
  explicitly evaluated potential flowing temperature, not a sensor at rest.
- `DynamicCollector.powers(T, Tin, Ta, G, flow, cp)` returns absorbed optical
  heat, signed ambient loss, and signed fluid extraction, in W. Its capacity
  includes absorber and fluid. The single temperature represents mixed fluid
  and absorber; losses use that temperature. A tested mean-fluid stationary
  curve instead uses `(Tin+Tout)/2`. Reusing coefficients does **not** make
  these steady limits identical. Calibration of a higher fidelity collector
  remains open; this model must not be used to infer a measured yield gain.
- `DynamicPipe.derivative(temperatures, Tin, Ta, flow, cp)` returns per-cell
  K/s and total signed ambient loss in W. Volume and UA are divided equally
  over a small series of mixed volumes. Fluid is conserved, including at zero
  flow; restart flushes retained cold fluid. Residence time is `rho*V/flow`;
  fronts are dispersed, not exact plug-flow fronts. No wall capacity, pressure,
  flow reversal, IAM, glycol, boiling, radiation exchange or pump electricity.
- `DynamicSolarCircuit.evaluate(temperatures, inputs, command, permitted=...)`
  composes return pipe, collector and supply pipe. The temperature array is
  ordered return cells, collector, supply cells. Powers are absorbed optical,
  collector ambient loss, total pipe loss, delivered heat, bypass pipe loss,
  and signed collector fluid extraction. Bypass pipe loss is a **subset** of
  total pipe loss. During OFF there is solar absorption and cooling but no
  circulation. WARMUP closes supply to return; DELIVERY replaces that return
  with the receiver return only when actual supply meets its requirement.
  The ideal admission valve evaluates each physical trial and can veto cold
  delivery independently of the held command. This branch is discontinuous;
  native adaptive integration can require very short steps near admission.
  There is no overtemperature protection or phase-change model in D; callers
  must inspect the recorded temperature range. A–C retain their source cap.
- `SolarObservation` carries instantaneous irradiation, estimated heat, return,
  actual/potential supply, required supply, and external permission.
  `SampledSolarController.decide(observation, committed_state, period, cp)`
  returns an immutable candidate `SampledSolarState(mode, integral, flow)`.
  Its strategies are feedforward, PI, their combination and differential
  temperature tracking of the required lift. Gains have explicit SI names.
  More flow corrects positive temperature error; conditional integration
  prevents windup at flow bounds. Hysteresis gates irradiation and delivery.
  The common benchmark uses one fixed feedforward-PI setting, without tuning.
  No root search, clock, receiver identity or simulator import exists here.

## Improved inverse calculation

`native_piped_operating_point(circuit, inputs)` retains general checked search
for uncertified cases. For native mean-fluid quadratic physics without IAM,
common pipe/collector ambient, `Tr>=Ta`, `Treq>Tr`, nonnegative loss coefficients
and a cap above the requirement, target feasibility has a concavity proof.
With `z=1/(flow*cp)`, `d=Tr-Ta`, `r=Treq-Ta`, supply/return conductances `Us,Ur`:

```text
inlet_lift  = d*exp(-Ur*z)
needed_lift = r*exp(Us*z)
mean_lift   = (inlet_lift+needed_lift)/2
F(z) = A*(eta*G-a1*mean_lift-a2*mean_lift²)
       -(needed_lift-inlet_lift)/z
```

The required transported power equals `(r-d)/z` plus
`r*integral_0^Us exp(v*z) dv + d*integral_0^Ur exp(-v*z) dv`.
Every term is convex; the first is strictly convex since `r>d`.
The positive exponential mean and its square are convex. Thus `F` is strictly
concave and its feasible superlevel is an interval. This proves target
feasibility structure, not global unimodality of outlet temperature. The source
cap additionally requires `z <= log((Tmax-Ta)/r)/Us` for `Us>0`.
Bounded maximum search followed by Brent on the lower-z boundary finds the
highest feasible flow. A 1e-6 W reserve and final original-model evaluation
protect admission; near tangency or failed verification retains the general
sample/peak/Brent path. Sampling still cannot certify arbitrary narrow islands.
A separate analytic single-peak path handles an inlet-based linear collector
with lossless return and supply pipe. Production reference A is untouched.
`NumericalDiagnostics.scalar_residual_evaluations` counts the new target
residual separately from actual physical model calls. Existing callers receive
its backward-compatible default zero. General fallback diagnostics describe
the returned search; abandoned certified work is not fully included when
verification falls back. Runtime still includes all work. Exhaustive work
accounting for these exceptional branches remains a diagnostic limitation.

Dynamic RHS calls require finite positive absolute temperatures and cp,
nonnegative irradiation/flow, and externally consistent pump bounds. These
are caller preconditions; the isolated YAML validates the design and the
provided controller supplies bounded actions. Live measurement quality,
flow-limit reconciliation and invalid-state recovery are not implemented.

## Execution, recording and configuration

`build_comparison(A|B|C|D, stationary, dynamic, provider, ...)` is a small
installation assembly, not another engine. It reuses the C1 `AuditSimulation`,
PathSim ODE, Schedule, connections and existing `AcceptedScope`.
Native Schedule ticks stage controller candidates. `SolarTick.sample` commits
only on accepted steps; buffer/revert discard pending candidates. Algebraic
updates and RK stages cannot advance controller state. Reset clears commands,
controller history, physical state and work counters. Zero initial-value block
engines opt into PathSim's rollback protocol; they implement no dummy dynamics.
Hourly irradiation changes after accepted hourly events, so the interval-ending
RK stages see the preceding hour. Temperature remains provider-interpolated.
No external time loop or second scheduler is implemented.

The default receiver is unlimited with prescribed return, without topology or
capacity constraints from Tempelhof. Optional native mixed-receiver capacity
exists for conservation/lifecycle tests; no TES-1D assembly is added. Every
positive delivered trial passes strict temperature and permission admission.
Energy states use the same RK stages as temperatures. `summarize` independently
compares capacity-weighted inventory change to absorbed/useful heat, losses and
actual delivery, with `1e-3 J + 1e-8 * energy_scale`. It also checks mixed-receiver
inventory when selected. Same flow enters and leaves each component: mass is
conserved by construction. Actual accepted times/dt remain in `scope.read()` and
`scope.step_sizes`; rejected work is counted but never recorded as accepted heat.

The isolated `examples/dynamic_solar/reference.yaml` has a strict Pydantic
schema with plant, controls and scenario sections. Temperature input uses °C;
code converts once to K. It is not a new production builder schema. The CLI
example selects a variant independently of controller parameters. Benchmark
weather is prepared offline and checksum-validated by existing providers. The
summer week uses the same small 100 m² reference plant as the synthetic case,
with air-exposed pipes following weather ambient. This differs deliberately
from the production buried-pipe boundary and is not a Solar-70 system forecast.
No prospective framework architecture is specified by this intermediate state.
