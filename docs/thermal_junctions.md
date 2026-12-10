# Generic thermal junction prototype

The isolated [ThermalJunction](../src/enersyslab/junctions.py) evaluates an
adiabatic, zero-volume, perfectly mixed junction with prescribed signed branch
flows. It imports no PathSim, NumPy or configuration library. The
[two-header reference](../src/enersyslab/junction_reference.py) composes two
instances of that evaluation around physical upper/lower storage connections.
Neither is registered for production execution. No production schema, routing,
solver or storage adapter changes are required by this prototype.

## Existing contracts reviewed

- `config.Water` provides density and specific heat. Plant `media` keys supply
  fluid identity; equal cp values alone do not establish compatibility.
- `config.ModelDefinition.paths` registers directed independent inlet/outlet
  pairs, including four logical storage ports. `register_model` requires unique
  names. `Plant` validates exactly one connection per required port, directed
  outlet-to-inlet compatibility, common media and prescribed-flow cycles.
- `simulation` propagates prescribed pump flows along those paths. Pump thermal
  behavior passes temperature through without heat, pressure or electrical work.
- `pipes.ThermalPipe` accepts nonnegative flow and returns temperature plus signed
  loss. Standstill temperature is a proxy, and the model has no transport delay.
  Reverse junction flow does not automatically make pipes or pumps reversible.
- `thermal.circuit_paths` rejects bypasses and branches. `house_circuit` is an
  explicitly reduced mixing/bypass assembly, not generic topology support.
- `solar_routing.route_heat` and `adapters.solar_routing.RoutedStorage` implement
  a dedicated collector/exchanger/buffer/storage assembly. Its ideal exchanger
  boundaries are not interchangeable with direct fluid mixing across media.
- `adapters.tes_1d_coupled.TwoCircuitStorage.evaluate_interval` calls TES-1D
  `StorageInputs.two_port` with charge/discharge streams and converges actual
  interval-mean withdrawals. TES-1D already mixes coincident inlets/outlets.

The prototype's `JunctionFlow` is a boundary evaluation record, not another
component registry, connection schema or durable physical port identity. Its
`name` corresponds to a future registered port name. The small structural
`ConstantThermalProperties` protocol reads the **existing** Water attributes;
callers can pass `plant.media[medium_id]` directly.

## Proposed thermal-fluid contract

| Quantity or rule | Contract |
| --- | --- |
| Identity | Existing `component.port` name and plant medium key. |
| Flow | `mass_flow_kg_per_s`, finite; positive enters the evaluated component, negative leaves. Connection peer has opposite sign. |
| Stream state | Upstream temperature in K required on every positive-flow boundary. Constant cp gives specific enthalpy `h = cp*T` in J/kg with one common reference. |
| Properties | One authoritative medium definition per ID, positive constant density in kg/m³ and cp in J/(kg K). No mixing of medium IDs, even if numerical properties agree. |
| Outlet | Calculated mixed temperature for each negative-flow branch. A supplied outlet temperature is validated but ignored: it is not an imposed downstream temperature. |
| Inlet/outlet orientation | Existing fixed inlet/outlet names retain their direction restrictions. A future explicitly reversible port may change role based on signed flow. |
| Reversal | Supported by this evaluation record. The caller must supply the newly upstream temperature when the sign becomes positive. Capabilities of all connected equipment must allow reversal. |
| Zero flow | No transported enthalpy. Valid optional temperatures are ignored. All inactive gives `mixed_temperature_k=None`, no outgoing temperatures and zero residuals. No previous temperature is retained. |
| Prescribed variables | Every branch flow and every incoming stream temperature. Missing flows, missing inlet temperatures, incompatible media or unbalanced prescribed flows are errors. |
| Calculated variables | Mixed temperature, all outgoing stream temperatures and signed balance residuals. |
| Pressure | Absent; neither imposed nor calculated. No branch resistance, pump curve or pressure continuity equation. |

A physical connection exchanges mass and upstream stream enthalpy; its two
endpoint signs must oppose. A PathSim `Connection` merely moves numeric signals.
It neither declares a physical fluid connection nor enforces these balances.
A builder must map the validated physical endpoints to ordered signals and
apply physical conservation checks separately.

A junction cannot determine a flow split. Pumps/valves or a future hydraulic
solver must supply a consistent flow on each branch. An assembly may explicitly
calculate one residual flow from prescribed independent circuits (as the storage
reference does); two unknown branches remain underdetermined. Conflicting pump
commands must fail validation rather than be averaged. `None` is not a request
to solve a missing branch. No tiny-flow cutoff or artificial thermal capacity
is introduced.

## Balance equations and numerical policy

For incoming flows `m_i > 0`, outgoing magnitudes `n_j > 0`:

```text
M_in = sum(m_i) = sum(n_j) = M_out
h_mix = sum(m_i*h_i) / M_in
T_mix = sum(m_i*T_i) / M_in               # same constant cp
T_out,j = T_mix
R_mass = sum(signed m)
R_enthalpy = sum(m_i*cp*T_i) - sum(n_j*cp*T_mix)
```

The model validates mass before mixing, then validates enthalpy independently.
It uses compensated sums and default absolute tolerances `1e-12 kg/s` and
`1e-7 W`. Both tolerances are finite and nonnegative; larger mass tolerance
alone cannot authorize an energy imbalance. Residuals are returned, never
clamped or stored as unaccounted energy. A one-sided nonzero flow fails even
inside mass tolerance. At very large throughput floating point roundoff may
require explicitly reviewed tolerances; these defaults target synthetic cases,
not all possible plant scales. Density matters to storage inventory/volume,
not mass-weighted junction mixing. Perfect mixing creates entropy, not energy.

Variable properties should extend the authoritative medium with `h(T, p)` and
its inverse, a common reference and validity bounds. Mix enthalpy, then invert
for outlet T; do not average temperatures or unrelated cp values. Pressure
must then be provided if properties require it. Mixtures of different chemical
media need composition/species conservation and are outside this prototype.

## Two physical storage connections

```text
cold header -> charge pump -> heat source -> hot header
hot header  -> discharge pump -> heat load -> cold header
hot header <-> storage.upper
cold header <-> storage.lower
```

Charge and discharge flows `c,d >= 0` are independent circuit boundaries;
`q=c-d` is the residual flow entering storage at the upper connection and
leaving at the lower one. `q<0` reverses both storage connections. This is a
kinematic balance, not a pressure solution. Let `Ts` be charge supply, `Tr` load
return and `Tu,Tl` actual storage withdrawal temperatures:

| Mode | Hot header H | Cold header C | Storage power, positive charging |
| --- | --- | --- | --- |
| `c>d` | `Ts` | `(d*Tr + (c-d)*Tl)/c` | `(c-d)*cp*(Ts-Tl)` |
| `d>c` | `(c*Ts + (d-c)*Tu)/d` | `Tr` | `(d-c)*cp*(Tr-Tu)` |
| `c=d>0` | `Ts` | `Tr` | `0` |
| `c=d=0` | undefined | undefined | `0` |

Circuit powers are `Q_charge=c*cp*(Ts-C)` and
`Q_discharge=d*cp*(H-Tr)`. They satisfy
`Q_charge-Q_discharge=Q_storage`; either circuit duty can be negative for
unusual boundary temperatures. Net flow direction alone does not guarantee
positive charging heat. Equal nonzero flows bypass storage **completely** at
both headers, even if storage and source temperatures differ. Storage can still
conduct internally, lose heat or undergo buoyancy adjustment during bypass.

For cp=4180 J/(kg K), Ts=80 °C, Tr=40 °C, Tu=60 °C, Tl=30 °C:

| c, d (kg/s) | H (°C) | C (°C) | Q_charge (kW) | Q_discharge (kW) | Q_storage (kW) |
| --- | --- | --- | --- | --- | --- |
| 3, 1 | 80 | 33.333333 | 585.2 | 167.2 | 418.0 |
| 1, 3 | 66.666667 | 40 | 167.2 | 334.4 | -167.2 |
| 2, 2 | 80 | 40 | 334.4 | 334.4 | 0 |
| 0, 0 | undefined | undefined | 0 | 0 | 0 |
| 3, 0 | 80 | 30 | 627.0 | 0 | 627.0 |
| 0, 3 | 60 | 40 | 0 | 250.8 | -250.8 |

Run the validated, synthetic boundary sequence (charge → bypass → discharge →
idle → single circuits) with:

```bash
uv run --locked python examples/thermal_junctions/reference.py \
  examples/thermal_junctions/boundaries.yaml
```

This YAML entry point evaluates held storage outlet boundaries; it is not a
storage transient simulation. The TES-1D tests below evolve storage across mode
transitions and compare actual interval energy changes.

## Comparison with actual TES-1D

Tests import the installed optional TES-1D package, pinned in `uv.lock` to
2.1.0, Git revision `870aaf25273b488cbe8723ef658f590373b6d3d8`.
The inspected implementation is `solver.py::_port_flows`,
`_compute_advection_ports`, `_port_temperatures` and the public `step` method.
This comparison calls the actual solver, rather than a copied header formula.

TES-1D aggregates all diffusor-weighted flows per node. With total local inflow
`S_in`, net local inflow `S`, weighted source temperature `T_src` and storage
outflow temperature `T_out`, an outlet at that node sees:

```text
T_header = T_src                                  if S >= 0
T_header = (S_in*T_src - S*T_out)/(S_in-S)          if S < 0
```

Thus the inlet passes to an outlet before the remaining net flow interacts with
storage. For coincident point ports at the top and bottom, this is precisely
the two external header equations. Gross charge/discharge flows reduce to the
same signed net source at each node and the same inter-node advection fluxes.
With constant cp, this also preserves the source enthalpy term.

[The automated comparison](../tests/test_junctions_tes_1d.py) uses a 1 m³,
2 m high cylinder, six layers, rho=1000 kg/m³, cp=4180 J/(kg K), conductivity
0.6 W/(m K), initially 60→30 °C top-to-bottom, identical default loss settings
and buoyancy enabled. It compares:

1. TES-1D's four gross circuit ports via `StorageInputs.two_port`.
2. An independent identical storage receiving only two net physical ports,
   with external headers reconstructed from its interval-mean withdrawal.

Both explicit/implicit solvers, upwind/TVD advection, dt=0.1/30/1200 s (including
explicit automatic substepping), reversal, equality, idle and single circuits
are covered. Tests require complete profiles to agree within `1e-11 K`, circuit
outlets within `1e-10 K`, power within `1e-7 W`, and storage inventory change
versus interval boundary heat minus loss within `1e-6 J`. These are comparison
fixture tolerances, not revised production solver tolerances.

Physical equivalence requires the same well-mixed, zero-volume header at each
connection; compatible constant fluid properties; matching upper/lower node
mappings; and no additional gross-flow-dependent entrainment, pressure effects,
port losses or heat exchange. Numerical equivalence additionally requires the
same geometry, mesh, diffusor mapping, conduction/loss/buoyancy settings, time
levels, integration scheme and internal substep partition. The tests show
agreement within these conditions, not bitwise equivalence for all settings.
Do not replace an interval-mean withdrawal with an endpoint layer observation.

A counterexample test puts simultaneous inlet/outlet pairs at **different
nodes**. Equal gross flows then exchange heat with storage; they no longer
bypass it. Distributed, overlapping or flow-/temperature-dependent diffusors
also require node-level analysis: collapsing them to two external point ports
can change source weights, mixing and buoyancy. Arbitrary four-nozzle storage
is not equivalent to a two-nozzle store with external headers.

Choose one representation per adapter:

- Keep the existing four gross ports and TES-1D's internal shared-header mixing.
- Or pass only the net upper/lower flows and temperatures to TES-1D, and mix
  external circuit returns/supplies exactly once in external junctions.

Do not apply external mixing and then feed the original gross circuits back
through shared TES nodes. That double-counts mixing. Do not disable or replace
TES buoyancy or diffusors to force agreement. Any future adapter selection must
explicitly preserve or intentionally change those model capabilities.

## Recommended YAML and integration path

The following is a **proposal**, not accepted schema 0.1/0.2. Keep the existing
component IDs, medium definitions and named `from`/`to` endpoints. Extend model
metadata with explicit reversible thermal-fluid ports instead of inventing a
parallel fluid-connection system. For reversible edges `from`/`to` specifies the
positive reference direction, rather than prohibiting negative flow.

```yaml
# Illustrative future plant fragment; do not pass to enersyslab validate.
media:
  water: {density_kg_per_m3: 1000, specific_heat_j_per_kg_k: 4180}
components:
  hot:
    kind: thermal_junction
    model: ideal_thermal_junction
    medium: water
    parameters: {ports: [charge, discharge, storage]}
  cold:
    kind: thermal_junction
    model: ideal_thermal_junction
    medium: water
    parameters: {ports: [charge, discharge, storage]}
  storage:
    kind: thermal_storage
    model: two_connection_water_1d  # future adapter capability
    medium: water
    parameters:
      volume_m3: 1
      height_m: 2
      layers: 6
      upper_height_m: 2
      lower_height_m: 0
  charge_pump:
    kind: pump
    model: prescribed_mass_flow
    medium: water
    parameters: {mass_flow_kg_per_s: 3}
  discharge_pump:
    kind: pump
    model: prescribed_mass_flow
    medium: water
    parameters: {mass_flow_kg_per_s: 1}
  source:
    kind: heat_generator
    model: ideal_heat_source
    medium: water
    parameters: {nominal_heat_power_kw: 1000}
  load:
    kind: thermal_load
    model: prescribed_heat_demand
    medium: water
    parameters: {}
connections:
  - {from: cold.charge, to: charge_pump.inlet}
  - {from: charge_pump.outlet, to: source.inlet}
  - {from: source.outlet, to: hot.charge}
  - {from: hot.discharge, to: discharge_pump.inlet}
  - {from: discharge_pump.outlet, to: load.inlet}
  - {from: load.outlet, to: cold.discharge}
  - {from: hot.storage, to: storage.upper}
  - {from: storage.lower, to: cold.storage}
```

Initial profiles, temperatures and heat inputs remain in the scenario;
controller setpoints remain in controls. A future builder should validate all
ports/medium identities, reversible capability, circuit return paths, unique
flow ownership and the rank/consistency of prescribed mass balances. Here the
two independent pump commands determine `q=c-d`; neither storage connection is
another independent flow driver. The existing cycle-only validator must be
extended deliberately before such a topology is registered.

For PathSim, wrap pure junction evaluation in a memoryless algebraic block with
explicit signal channel metadata. Publish outgoing stream temperatures and
balance diagnostics; never add a dummy ODE or silently retain a temperature at
standstill. Unsupported `None` signal values need an explicit validity channel
and a finite numerical placeholder carrying zero transported enthalpy. Record
accepted time/dt and actual integrated boundary heat using the existing recorder.
PathSim remains responsible for scheduling, integration and supported algebraic
loops. This task adds no coupling algorithm.

For TES-1D, translate K↔°C only at the adapter boundary. Preserve transactional
trial copies and accepted-step commits, retain interval-mean outlet coupling,
and retain diffusor and buoyancy behavior. A net-flow adapter should expose
withdrawal means from the net ports separately from header circuit temperatures.
A zero net flow still advances storage losses/conduction/buoyancy. Review and
test this adapter before enabling generic junctions in a production builder;
this prototype does not migrate Tempelhof routing.

## Validation and limits

[Analytical tests](../tests/test_junctions.py) cover multiple incoming/outgoing
branches, unequal temperatures, mass/enthalpy balances, standby, sign reversal,
mode transitions, missing flows/temperatures, incompatible media, duplicate
names, nonfinite values, invalid tolerances and rejected imbalances. A relaxed
mass tolerance cannot silently create heat. TES-1D tests skip explicitly if the
optional dependency is absent; install/run with the `tes-1d` extra for evidence.

```bash
uv run --locked pytest tests/test_junctions.py
uv run --locked --extra tes-1d pytest tests/test_junctions_tes_1d.py
```

There is no pressure solve, hydraulic flow distribution, pump energy, valve
characteristic, momentum, fluid compressibility, header inventory, pipe travel
time, thermal inertia, imperfect mixing or transport dynamics. Flow commands
are boundary assumptions, not proof that real pumps can realize them. Reversed
flow is local capability, not a guarantee of reversibility of the full plant.
Discontinuous flow changes are evaluated without junction memory; temporal
resolution and event handling belong to the integrating runtime.
