# Synthetic thermal loop

This public example contains invented parameters only. It does not describe
Schloss Tempelhof or use operational measurements or private site data.

Validate both versioned YAML files from the repository root:

```bash
uv sync --locked
uv run enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
# Alternatively:
uv run python -m enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
```

`plant.yaml` defines water properties, physical parameters and topology.
`scenarios/synthetic.yaml` defines the initial tank temperature, duration and
constant synthetic inputs. Its plant reference is relative to the scenario file.
Both files use `schema_version: '0.2'`: absolute temperatures are in
`*_deg_c` and thermal powers in `*_kw`. Legacy `0.1` files with K/W fields
remain readable. Parsing normalizes both versions to the same SI configuration.

The charging circuit is
`tank.charge_out → charge_pump → heater → tank.charge_in`.
The supply circuit is
`tank.discharge_out → load_pump → load.inlet`; the explicit return is
`load.outlet → tank.discharge_in`. Both circuits exchange water with the same
well-mixed, constant-mass tank. Prescribed flow is 0.1 kg/s in each circuit.

Synthetic design: a 1 m³ tank, 6 kW ideal heat source and 4 kW demand. The initial
tank temperature is 50 °C, ambient temperature 20 °C, and
duration 3600 s. Constant density (1000 kg/m³), specific heat (4180 J/(kg K))
and tank heat-loss conductance (2 W/K) are explicit approximations.

Input units are explicit in field names: `_s`, `_deg_c`, `_kw`, `_m3`,
`_kg_per_s`, `_kg_per_m3`, `_j_per_kg_k`, `_w_per_k`. Conversion to internal SI units happens once during validation.
All numbers must be finite; absolute temperatures in K, duration,
volume, fluid properties and flow must be positive; powers and conductance
must be nonnegative. Extra fields are rejected.

The registry in `enersyslab.config` defines model names, component kinds,
parameter/state/input schemas and required directional water ports. Their physics adapters are built from the validated topology. Validation checks
model references, scenario component references and required values, media,
outlet-to-inlet direction, exactly one connection per required port, and a
consistent prescribed flow on each closed path. Branches require future explicit
junction models. For example, validation exits with status 1 and reports:

- Removing `load.outlet → tank.discharge_in`: `Open circuit (missing supply/return
  connection); unconnected required ports: load.outlet, tank.discharge_in`.
- Renaming a port to `load.unknown`: `Unknown port 'load.unknown'`.
- Setting the heater model to `unknown`: `Unknown model 'unknown'` followed by
  the registered model names.

Successful validation exits with status 0. YAML, file and schema errors are
printed to stderr. No pressure network, stratification, pipe losses, pump
electricity or controllers are implemented here.
Configuration validation alone does not demonstrate energy conservation or
whether the required supply temperature can be maintained.


## Run and inspect the mixed tank

```bash
uv run --locked enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml --output results/thermal_loop
```

The command prints the energy balance, writes `energy_balance.json`, and writes
`tank.csv` with
`time_s,dt_s,mean_temperature_deg_c,flow_energy_kwh,loss_energy_kwh`.
The initial row is `0,0,50.0,0,0`. The remaining rows describe accepted adaptive
RKBS32 steps. `Scope()` uses its default `sampling_period=None`; the recorder
also retains the actual step size passed by PathSim. No rejected trial or solver
stage is emitted. Results are generated locally and are not source fixtures.

The storage obeys `rho*V*cp*dT/dt = sum(m_dot*cp*(T_in-T)) - UA*(T-T_ambient)`.
Each return has a matching outlet flow at tank temperature. Flow transports
enthalpy; pumps add no heat. Ideal heater and load outlets are the inlet
plus/minus their prescribed power divided by `m_dot*cp`. The load always extracts
its prescribed power; the supply-temperature requirement is a reference value,
not an enforced controller or a feasibility assertion.

Here the loop powers yield `P=2000 W` regardless of tank temperature. For
`C=rho*V*cp`, the analytical trajectory is
`T(t)=T_ambient+P/UA+(T0-T_ambient-P/UA)*exp(-UA*t/C)`.
The independent constant-inlet reference in `MixedWaterTank` also covers cases
where stream power varies with tank temperature.

At 3600 s, the default 1 m³ tank reaches **324.819375245 K**; changing only
`components.tank.parameters.volume_m3` in `plant.yaml` to `2.0` gives
**323.985047057 K**. No Python or scenario changes are needed.

The default 1 m³ run gives approximately:

| Quantity | Value |
| --- | ---: |
| Net stream energy | 7,200,000.000000 J |
| Loss energy | 222,011.476167 J |
| Stored energy change | 6,977,988.523833 J |
| Balance residual | 1.05e-7 J |
| Allowed residual | 0.073 J |

Energy integrals are additional ODE states integrated and rolled back together
with temperature. Tolerance is `0.001 J + 1e-8 * max(abs(delta_E), abs(E_flow),
abs(E_loss))`. The CLI fails if any balance exceeds it. Temperature trajectories
are independently tested against the analytical solution to 2e-6 K.

Optional scenario settings, separate from physical plant parameters:

```yaml
solver:
  initial_dt_s: 60.0
  max_dt_s: 600.0
  absolute_tolerance: 1.0e-8
  relative_tolerance: 1.0e-8
```

All options must be positive and finite. The absolute tolerance applies to K
and J state channels. The test suite also starts a faster-cooling synthetic case
(UA=2000 W/K) with a 3600 s trial and 1e-9 tolerances: the pinned version accepts
577 steps and rejects 6 trials. Plain default Scope and the dt recorder contain
exactly the same 578 times and temperatures, including the initial condition;
rejected steps restore the previously committed state. Re-run this regression
before upgrading PathSim.
