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
Both files require `schema_version: '0.1'`; other versions are rejected.

The charging circuit is
`tank.charge_out → charge_pump → heater → tank.charge_in`.
The supply circuit is
`tank.discharge_out → load_pump → load.inlet`; the explicit return is
`load.outlet → tank.discharge_in`. Both circuits exchange water with the same
well-mixed, constant-mass tank. Prescribed flow is 0.1 kg/s in each circuit.

Synthetic design: a 1 m³ tank, 6 kW ideal heat source and 4 kW demand. The initial
tank temperature is 323.15 K (50 °C), ambient temperature 293.15 K (20 °C), and
duration 3600 s. Constant density (1000 kg/m³), specific heat (4180 J/(kg K))
and tank heat-loss conductance (2 W/K) are explicit approximations.

Units are fixed SI units encoded in field names: `_s`, `_k`, `_w`, `_m3`,
`_kg_per_s`, `_kg_per_m3`, `_j_per_kg_k`, `_w_per_k`. There is no implicit
conversion from °C or kW. All numbers must be finite; temperatures, duration,
volume, fluid properties and flow must be positive; powers and conductance
must be nonnegative. Extra fields are rejected.

The registry in `enersyslab.config` defines model names, component kinds,
parameter/state/input schemas and required directional water ports. These are
configuration contracts; they do not yet implement physics. Validation checks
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
electricity, controllers or numerical simulation are implemented here.
Configuration validation alone does not demonstrate energy conservation or
whether the required supply temperature can be maintained.
