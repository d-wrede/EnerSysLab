# C1 native PathSim architecture experiments

These three synthetic harnesses are isolated from the registered YAML builders
and Tempelhof runtime. Run from the repository root, with the locked environment:

```bash
uv run --locked python examples/pathsim_native/a_dynamic.py
uv run --locked python examples/pathsim_native/b_hydraulic.py
uv run --locked --extra tes-1d python examples/pathsim_native/c_external.py
uv run --locked --extra tes-1d pytest tests/test_pathsim_architecture.py
uv run --locked --extra tes-1d python scripts/investigate_pathsim_architecture.py \
  --output results/c1/measurements.json --repeats 3
```

The measurement destination must not exist. Set `UV_CACHE_DIR` and
`MPLCONFIGDIR` to writable directories if required by the execution environment.
All Python/JSON temperatures are K, flows kg/s, powers W, energies J and times s.
TES-1D's Celsius conversion occurs only in its experimental adapter.

- **A:** 10 litre mixed tank, 0.2 kg/s pump, 20 kW switched ideal source,
  8 kW consumer, existing hysteresis controller sampled every 10 s; 120 s run.
  Tank temperature and energy integral use native RK stages. A compact
  elimination of the memoryless chain provides a reference.
- **B:** 1 m³ mixed tank with 5 W/K loss to 293.15 K, independent prescribed
  flows, two existing `ThermalJunction` instances and a reversible net storage
  connection. The source gives a 12 K lift; the consumer returns halfway
  toward 303.15 K. A real algebraic loop connects their inlet-dependent
  responses through the hot/cold headers. A 150 s run switches at 30 s
  boundaries through charging, discharging, equal opposing flows, idle and
  charging only. The compact reference solves the same linear equations.
- **C:** 1 m³ TES-1D with six layers initially 333.15 to 303.15 K, upwind,
  0.6 W/(m K) conductivity, standard buoyancy, no ambient loss, coincident
  point connections. External headers mix once; TES receives only net flow.
  Explicit coupling verifies one internal step, then advances once. Iterative
  coupling closes interval responses with SciPy's existing `hybr` solver and
  independent energy gates. A 40/5 kg/s initial circuit pair forces real
  internal substeps at 30 s communication intervals. The implicit TES case
  uses ordinary 3/1 kg/s initial flows. Both use the same later mode schedule.

JSON retains accepted times/dt and temperature trajectories; B/C also report
interface residuals and switching times. Work counters include failed trials;
physical integrals include accepted intervals only. This is a feasibility study,
not a stable public adapter API or an accuracy approval for the coarse examples.
See [the investigation](../../docs/pathsim_architecture_investigation.md) for
lifecycle findings, measurements, dependencies and next-phase gates.
