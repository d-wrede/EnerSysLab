# Numerical methods and physical coupling

**Scope:** Transferable engineering decisions through C3h.2 (2026-12-14).
[Architecture](architecture.md) defines the common contracts;
[numerical accuracy](numerical_accuracy.md) defines how to evaluate a choice.
Descriptions of experimental alternatives are not claims of current production
support. Historical findings remain in the linked investigations.

## 1. Separate the problems before selecting a solver

An energy-system model combines several distinct problems:

| Problem | Examples | Appropriate first choice |
| --- | --- | --- |
| Instantaneous physics | Mixing, ideal heat exchanger, stationary pipe | Analytical/direct evaluation |
| Instantaneous feedback | Return temperature, finite-UA heat station | Direct elimination if possible, otherwise bounded root solve |
| Local control | Pump flow, source permission, setpoint | Explicit sampled decision or justified equilibrium control |
| Dynamic state | Storage temperature, ground, boiler startup | Native ODE, analytical state transition or external integrator |
| External interval consistency | Withdrawal means depend on trial state | Explicit conservative exchange if eligible; otherwise iterative closure |
| Scheduling and acceptance | Held inputs, events, rejected attempts | PathSim |

A physical component is not a numerical execution group. An external storage's
internal integration method is not its external coupling strategy. Increasing
model detail need not require the entire plant to be reevaluated for every
internal solver stage. Avoid nesting a scalar operating-point solve inside a
network solve inside an external storage solve unless the dependencies actually
require it.

## 2. Thermal junctions: instantaneous mixing is not storage dynamics

For compatible constant-property water streams, with incoming mass flows positive,

```
sum(m_dot_signed) = 0
sum(m_dot_in * h_in) = sum(m_dot_out * h_out)
T_mix = sum(m_dot_in * T_in) / sum(m_dot_in)
```

The temperature expression assumes common constant cp and a common enthalpy
reference. With variable properties, mix enthalpy rather than temperature. A
junction has no thermal inventory. At standstill, temperature is undefined as a
transported stream; a finite numerical proxy must be marked invalid for transport.
Flow ownership and connection constraints must be explicit; no pressure solve is
implied by mass balance.

### Two physical storage nozzles, two logical circuits

Let C be positive charging circulation and D positive discharging circulation;
`T_hot` is the hot charge inlet and `T_cold` the cold discharge inlet. For
coincident point connections at the upper and lower storage nodes, common
constant cp, and the same numerical interval semantics, set `b = min(C,D)`.

```
q_net = C - D
T_charge_out    = (b*T_cold + (C-b)*T_bottom) / C  # C > 0
T_discharge_out = (b*T_hot  + (D-b)*T_top)    / D  # D > 0
```

Here the storage contribution is the relevant withdrawal mean, or an initial
observation only when it is also the correct discrete withdrawal value. If
C>D, the store charges with net C-D; if D>C, it discharges with net D-C. At
C=D the circuits bypass the store through the headers. The instantaneous
feedback remains even as dt approaches zero. A lossless closed bypass with
positive net heat input and no heat sink has no finite steady solution; a tighter
solver or smaller interval does not repair this physical algebraic problem.

Do not pass gross circuit flows into a storage that already receives the external
net flow and thereby mix twice. Track gross useful circuit energy separately
from signed physical port mass/enthalpy. External header reduction is equivalent
to the tested internal TES mixing only under its specific geometry, point-port,
medium, solver and substep assumptions. Different nozzle heights, diffuser
weights, variable properties or active exchanger ports need their own evidence.
See [thermal junctions](thermal_junctions.md) and [TES coupling](tes_coupling_investigation.md).

## 3. External storage coupling strategies

### Iterative interval coupling

Given committed state x_n and held inputs w_n, form a guess z for the relevant
withdrawal temperatures. Compute the stationary assembly and controller candidate,
then privately advance each storage over dt. Its actual withdrawal means z_actual
form the residual `r(z) = z_actual - z`. Solve until the chosen convergence
criterion and independent physical exchange checks pass. Install the already
converged candidate on PathSim acceptance; do not advance it again unnecessarily.

This supports outlet-dependent sources/loads, changing internal withdrawal means,
substeps and implicit integration where the adapter is valid. Its cost is repeated
routing, model copies, storage advances and potentially nested solver work. A
small, fast-changing buffer can force repeated evaluation of a much larger PTES.

The established production Newton implementation is a bounded specialized recipe,
not a new general solver: check the initial candidate, use stationary initialization
and a direct substitution where useful, finite differences of 1e-4 K, up to 40
convergence checks and six damping factors 1 through 1/32. The C3f modular path
uses `nonlinear_solver: production`; `hybr` remains available, with `xtol=1e-10`
and separate residual acceptance. Keep the final physical candidate, reuse pure
identical routing only within its valid attempt and active set. Preserve rollback
and independent balances. Solver success is not a physical acceptance criterion.

### Explicit external interval coupling

```
committed state x_n -> instantaneous headers / assembly -> held boundary u_n
                    -> private storage advance Phi(x_n, u_n, dt)
                    -> independent exchange checks -> accepted x_(n+1)
```

Only the current storage observation is used to establish the dynamic boundary
for the interval; the new physical state is used at the next communication
interval. Instantaneous mixing and network feedback must still be solved. Thus
explicit external coupling does not mean "no algebraic solver anywhere".

This is **conservatively exact for the discrete exchange** when the storage's
actual interval withdrawal means match those used by the assembly. It is not
proof of accurate continuous-time dynamics. With the tested TES-1D explicit
upwind single internal step and constant flows/cp, the withdrawing storage
portion is based on the initial layer state; instantaneous header mixing must be
included. A large PTES is often a good candidate because its state changes
slowly, but size alone is not an eligibility criterion.

C3f added `strategy: explicit` with `nonlinear_solver: production` for the routed
mixed-buffer layout, including transient ground. One PTES advance per interval
is sufficient in all C3f/C3g tested windows, including 900 s. The older
`explicit-single` fixture's exclusion of ground was an implementation capability
restriction, not a physical prohibition. Do not confuse these two named paths.

Multiple internal steps or implicit integration can change the actual withdrawal
mean. The current explicit routed strategy checks the actual response and fails
if strict exchange closure is violated. Use the existing `iterative` strategy
when necessary. There is no automatic switching or hidden correction. C3g.1 added an explicit
opt-in interface power budget; strict zero-budget operation remains the default.
Its measured errors and exact allowance are described in
[accuracy](numerical_accuracy.md#3-conservation-coupling-errors-and-consistent-tolerances). Multiple substeps are not disabled simply
to achieve a cheaper outer solve.

### Other approaches investigated

| Strategy | Benefit | Limitation / decision |
| --- | --- | --- |
| Hold layer temperatures without headers | One advance | Wrong instantaneous circuit mixing; can fail even at very small dt. Do not use as a general conservative coupling. |
| Solve instantaneous headers then advance once | Removes repeated TES work | Valid only when actual withdrawal means match and independent gates pass. |
| Fixed two/three predictor-corrector trials | Bounded work | No guaranteed closure; failed conservation in tested cases. Not an approved replacement. |
| Anderson / generic `hybr` | Established root methods | Convergence/work depends on physical feedback and active sets; generic solver not inherently faster. |
| Ideal prescribed-temperature reservoir | Use actual model exchange directly | Valid only where source/sink genuinely has this physical boundary behavior; cannot relabel a fixed load or solar yield. |
| Approximate explicit/iterative coupling with budget | Potentially less work | C3g.1 opt-in power budget; requires justified, measured interface errors. Strict reference retained. See accuracy guide. |

Task A's synthetic simultaneous 300 s case illustrates the difference: Newton
176 advances and 30.39 ms; header-only 16 advances and 7.30 ms, matching the
reference to roundoff. Naive held layers used 16 advances but produced a maximum
accumulated absolute interface error of 3.091e9 J. This is why the latter is not
an acceptable optimization. Across the wider cases, verified header-only closure
was conditional, not universal. See the [original experiment](tes_coupling_investigation.md).

## 4. Internal TES integration and stability

Evidence refers to TES-1D 2.1.0 at locked source revision
`870aaf25273b488cbe8723ef658f590373b6d3d8`; re-audit on upgrades.

- Explicit Euler (production upwind) evaluates outflow from start-of-substep
  profiles, with immediate same-cell mixing where applicable. Equal-length
  substeps return averaged outlets. Implicit Euler returns the numerical end
  profile before buoyancy adjustment. The endpoint observation is not generally
  the reported withdrawal mean. Inlet port observations are not prescribed inlet
  temperatures.
- Automatic water substeps follow advection CFL (0.9 limit in the audited code)
  and combined stability constraints for conduction, heat exchangers and
  headspace. `max_stable_dt` is an approximate advection diagnostic, not an exact
  count; the private `_required_substeps` is version-sensitive. Disabling
  automatic substeps can merely warn on instability; conservation is not a
  stability guarantee. Explicit wall/ground exchange requires its own bound,
  including with an implicit water scheme.
- With constant flow and cp, actual integrated exchange can be expressed using
  the corresponding discrete mean: `E = dt*m_dot*cp*(T_in-T_out_mean)`.
  Variable flow/properties require the actual enthalpy integral. TES variable
  property approximations have additional model-specific limitations.
- Transient ground owns a separate physical state and far-field condition; held
  weather air is not the soil boundary. Water-to-soil exchange must use the same
  physical flux in both inventories. A water balance alone is insufficient. The
  tested Solar-70 ground positivity limit is about 266667 s, not a universal
  ground-model limit. Stability, coupling closure and temporal accuracy are
  independent requirements.

An engineering estimate of the exchanged fraction of a cell during an interval
is `abs(q_net)*dt/(rho*V_cell)`. It helps identify fast-changing small layers.
Use actual unequal cell volumes in a frustum; do not infer safety from total
volume or gross circuit flow. It is neither the complete stability condition nor
a guaranteed temporal error estimate.

## 5. Model fidelity: mixed versus stratified storage

A fully mixed constant-volume tank can be integrated analytically for held
powers. For C=rho*V*cp, `C*dT/dt = Q_net-UA*(T-T_amb)`. If UA>0 and ambient and
power are constant, `T_end = T_eq + (T_start-T_eq)*exp(-UA*dt/C)`, where
`T_eq=T_amb+Q_net/UA`; if UA=0 use `T_end=T_start+Q_net*dt/C`. Compute loss and
exchange consistently with that transition. The generic fluid-stream mixed
tank can also solve its held mass-flow/inlet-temperature equation analytically.

The routed C3f mixed buffer specifically uses held ideal-exchanger powers and
`MixedWaterTank.constant_power_temperature`, with zero net water mass exchange
at that adapter. Recorded gross exchanger circulation is not storage port mass.
This differs physically from a one-layer TES-1D tank. Stratified TES resolves
layer temperatures, transport and buoyancy; it supports useful hot/cold regions
at equal overall inventory. A two-layer reduced model is a possible future
alternative, not implemented as part of this migration.

Compare model choices at the same volume, heat capacity, total UA and initial
energy (volume-weighted mean for constant density/cp), with matched controls and
forcing. Report physical differences separately from numerical error. C3f's
summer-day mixed-buffer choice reduced buffer charge by 29.4% and discharge by
35.4%, with higher PTES discharge (0.216 to 0.464 MWh) and equal network delivery.
Earlier experiments also found a large difference in switching counts. Do not
choose a mixed buffer merely because it runs faster when stratification matters
to the decision. For 15 m3 and cp=4180 J/(kg K), heat capacity is about 17.4 kWh/K;
500 kW net heat for 900 s changes the mean by about 7.2 K ignoring loss. Analytical
integration does not make a controller with a 900 s sample period equally fast.

## 6. PathSim integration and transactions

Verified at PathSim 0.32.1 (see [C1 lifecycle](pathsim_architecture_investigation.md)):

| Hook | Correct role for an external interval |
| --- | --- |
| `buffer(dt)` | Freeze beginning boundary, clear old candidates; no accepted advance |
| `update(t)` | Pure observation/instantaneous calculation, possibly repeated at stages and rollback |
| `solve(t,dt)` | Native implicit stage solve; not acceptance of external interval |
| `step(t,dt)` | First relevant stage prepares private interval; subsequent stages reuse candidate |
| `sample(t,dt)` | After acceptance checks, prepare/install all accepted participants; initial sample no-op |
| `revert()` | Explicitly discard candidates; arbitrary custom Python state is not restored automatically |

Native `ODE` states and integrated energies use consistent stages. Native
instantaneous algebraic loops do not own external held interval context or LTE.
A dummy dynamic engine used for external dispatch is not a TES integrator or
error estimator. One shared PathSim simulation owns time, events and rejection.

Known discontinuities use one native indexed `ScheduleList` per input action,
including the sorted union of hourly source changes and irregular routed input
epochs. Periodic controller clocks retain `Schedule`; a coincident input change
does not add a duplicate controller tick. `input_events` deactivates the list
on final resolution: PathSim 0.32.1 otherwise estimates the exhausted list's last
time until its next detection, causing a spurious minimum step with adaptive
ODEs. Native reset reactivates and clears the resolved-time index. Rejection
never advances that index before resolution. No numerical settings change.

An accepted interval holds the old input through its end; the new input belongs
to the next interval. Temperature interpolation, source/calendar offsets,
interval-mean hourly solar/demand, controller actions, simultaneous events and
transactional acceptance remain unchanged. Communication maxima need not divide
an hour. Regression tests compare exact histories and work with the previous
individual-event implementation, including a real adaptive rejection and native
event localization with anticipation disabled only in the test.
Private candidates own model/state/cache graphs, actual endpoint and exchange;
commit only the matching generation/owner after all members prepare successfully.
Keep accepted histories out of trial copying. Retain proven full-copy behavior
unless alias, cache and rollback tests demonstrate a smaller safe clone.

In C1 a native instantaneous loop was about 57x slower than its compact reference
on a small fixture. C2a's explicit analytical group reduced the overhead (about
42.6x faster than its native loop in that later benchmark); a grouped root solve
also improved it. These are fixture-specific measurements, not general PathSim
performance rankings. Conversely, external storage iteration is not made
unnecessary merely by using a native graph. Use direct analytical calculations
when the particular physical equations permit, and established solvers otherwise.

## 7. Solar physics, operating point and control

The stationary collector solves useful heat and outlet temperature jointly. A
native quadratic mean-fluid model uses

```
Q = A * max(0, eta0*G_eff - a1*(T_mean-Ta) - a2*(T_mean-Ta)**2)
T_mean = (T_in+T_out)/2
Q = m_dot*cp*(T_out-T_in)
```

Use a consistent aperture/gross area reference, coefficients and IAM convention.
The native prescribed-flow quadratic solution is analytical (subject to its
implemented curtailment/validity branches). A stationary pipe uses
`T_out = T_amb + (T_in-T_amb)*exp(-UA/(m_dot*cp))`; signed loss equals the enthalpy
change. These models contain no thermal inventory, transport delay, pressure
curve or real stagnation state. At zero flow, do not fabricate transported heat.

An inverse solar operating-point solve selects a feasible flow for a temperature
requirement. Without pipe losses the target-flow inversion can be analytical:
`m_target=Q_at_target/(cp*(T_target-T_return))`. With lossy pipes, the delivered
temperature may have an interior feasible interval even when both endpoint flows
fail. Task D demonstrated such a real model counterexample (about 0.323 kg/s,
26.97 kW at the target, while the production endpoint test returned off). A
numerical root is not a proof of global feasibility. Use validated brackets,
physical admission on the feasible side and actual delivered power checks.
D2 proved a bounded concavity property in reciprocal flow for restricted native
quadratic/common-ambient conditions, not universal unimodality. General search
can be much slower and finite sampling cannot guarantee all narrow islands.

Distinguish stationary prescribed-flow physics, inverse equilibrium control,
sampled feedforward/PI and a supervisor's receiver allocation. A real sampled
controller uses measured temperatures and holds commands until the next sample;
it cannot know future interval-mean temperatures. A forward/PI design can avoid
inverse searching but changes control behavior. A dynamic collector/pipe model
adds thermal inventory, startup bypass, heat capacity and transport delay; a
single mixed collector's loss temperature differs from the native arithmetic
mean unless deliberately matched. Do not attribute all yield differences to
inertia. These alternatives remain experimental unless separately integrated.

D2's small July-week test at 75 s: stationary production A 5.871 s / 1753.723 kWh,
improved search B 16.422 s / 1753.723 kWh, sampled stationary C 5.007 s /
1685.667 kWh, dynamic D 11.159 s / 1249.460 kWh. At 30 s C was slower than A.
This was a 100 m2 unlimited-receiver fixture, not full Solar-70. C2c/C2d's
coupled tests did not show a reliable performance advantage of sampled C.
Retain the production control strategy for C3; do not adopt alternatives merely
because they are faster in a microbenchmark. See [Task D](solar_operating_point_investigation.md)
and [D2](dynamic_solar_control_investigation.md).

## 8. Routed plant and discontinuities

The migrated Solar-70 uses the existing common-field strategy: direct network
heat first, remaining storage charge split according to the design-flow share
and receiver constraints, with buffer bypass when inadmissible. It is not a
strictly sequential buffer-first/PTES-second charging policy. Network preheating
uses buffer then PTES; the pellet cascade reheats downstream, with actual
startup-limited heat and finite-UA station delivery. Distinguish requested,
delivered and unmet demand. Neither initial inventory nor non-boiler delivery
is automatically solar production of the current period.

Temperature and capacity admission can be discontinuous. A mathematical root
may not exist for a particular active set. Use physical branch checks, suitable
initialization, bounded retries and explicit infeasibility diagnostics; do not
accept an unphysical root. The existing recovery closes a problematic solar
charging branch and tries again. Track its use because solver failure must not
silently become a control strategy. The C3d annual runs had different fallback
counts and resulting switching behavior despite closely matched energies. C3f
eliminated such fallbacks in its measured windows, not in every possible plant.

### Solver tolerance findings and possible predictors

C3g.1 measured the outer temperature criterion together with actual interface
errors; relaxing temperature convergence alone can still fail strict energy
acceptance. Coordinated 1e-4 K / 10 W settings reduced summer Newton work, while
explicit coupling still requires one PTES advance per interval. Looser solar
Brent flow localization caused more feasibility fallbacks and total evaluations;
retain the strict 1e-13 kg/s criterion. Network bisection work fell in winter but
whole-run gains were inconclusive; it saved no summer work. C3g.2 found step size
the dominant saving and recommends strict engineering for routine Solar-70 use.
See [native evidence and decisions](numerical_accuracy.md#9-current-evidence-and-regression-gates-through-c3h2).

A physical or grey-box predictor could later improve initial guesses for iterative
TES coupling. It is not implemented. Any such predictor must retain original
physical candidates, state isolation, independent admission and conservation.

## 9. Method selection checklist

1. Select model fidelity for the physical question (e.g. stratification, delay,
   heat service or cycling). Keep model choice independent of step/tolerance.
2. Identify state owners and instantaneous dependencies. Eliminate analytically
   solvable loops; avoid repeated whole-plant evaluation where only one dependency
   changes.
3. For each external store, check actual port semantics, internal steps, geometry
   and ground bounds. Prefer conservative explicit external coupling if eligible.
   Otherwise retain the iterative reference.
4. Use held commands and input events consistently. Choose a communication
   interval based on relevant state/control timescales and compare against a finer
   configuration; do not assume energy conservation proves temporal accuracy.
5. Measure actual work and compare physical output, runtime and robustness using
   [the accuracy protocol](numerical_accuracy.md). Change tolerances only where
   evidence demonstrates a benefit and the corresponding exchange is acceptable.
