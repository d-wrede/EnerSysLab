# Performance quick wins and coupling tolerance study

> Historical investigation/checkpoint; its original scope and measurements remain.
> See [current architecture](architecture.md) and [accuracy guidance](numerical_accuracy.md)
> for subsequent integration and numerical decisions.


## Scope and numerical contracts

The reference is the unchanged source captured before this task, matching
`091cb97` (including the original routing-cost benchmark). Plant physics,
controllers, routing priorities, 75 s coupling intervals, private deep copies
and PathSim integration remain unchanged. Prepared TRY windows start on
January 1, April 10 and July 1, each from the configured initial temperatures;
they are not seasonal checkpoints. Full-year validation uses evolving state.

The new scenario fields are:

```yaml
solver:
  coupling_temperature_tolerance_k: 1.0e-10
  coupling_enthalpy_tolerance_w: null
```

Both numeric tolerances must be finite and strictly positive. The enthalpy
criterion, when supplied, is an additional per-outlet limit in W:
`max(abs(m_dot * cp * (calculated_mean_outlet - guessed_outlet)))`.
The original temperature criterion remains required. This is a closure error,
not an independent check of physical conservation or the boundary contract.

The existing mandatory checks are unchanged: numerical storage/ground balances,
port/circuit signed and accumulated absolute interface discrepancies, network
and whole-system accounting, boiler fuel accounting and per-interval flow,
temperature, nonnegative-power and direct-supply limits. Routed energy checks
retain `1e-3 J + 1e-8 * energy_scale`, with their original individual scales;
substation return closure retains `1e-6 W`, and direct-supply excess retains
`1e-5 W`. No faster variant is accepted by changing those gates.

## Implementation

- Reuse the accepted Newton line-search evaluation at the following convergence
  test, including its pending buffer, routing and boiler state. Initial
  evaluations, finite-difference Jacobians and damping remain the same.
- Cache the pure network operating flow with 256 LRU entries. The key contains
  all station parameters, setpoint, cp, demand and both flow bounds.
- Publish the stratified buffer channel suffix with public array access and
  slice assignment. Prefix and suffix state selection are unchanged.
- Reuse immutable pipe instances through a 128-entry parameter-keyed cache.
  Pure caches safely survive reset; no mutable solver state is shared.
- Stop bounded solar feasibility bisections on enthalpy uncertainty rather
  than unnecessary fixed iterations. Retain the feasible endpoint and enforce
  the original admission check. The unpiped inlet-based linear collector has
  the direct solution `m_dot = Q / (cp * (T_required - T_inlet))`.

Counters measure work including rejected trials and recovered active-set
failures; reset clears them. They are separate from physical state and from
PathSim's implicit solver iteration count. Detailed cProfile evaluations are
collected in separate workers and their seconds are not production timings.

## Preliminary tolerance findings

In the solar-active July window, `1e-4`, `1e-3` and `1e-2 K` fail existing
conservation gates. Failed variants remain recorded in the measurements.
`1e-6 K` reduces residual work and passes this short window, but that alone
cannot justify changing a production default. An additional `1e-5 W` enthalpy
limit with `1e-2 K` temperature tolerance is also investigated.

Recommendation: retain the backward-compatible `1e-10 K` default and keep the
additional enthalpy gate optional. Larger tolerances require validation of the
actual scenario, including accumulated absolute interface error; conservation
and temperature trajectory agreement are reported separately.

## Reproduction

Capture the unchanged baseline before editing, or reconstruct it from the
reference commit:

```bash
mkdir -p results/quickwins-baseline
git archive 091cb97 src scripts pyproject.toml uv.lock | \
  tar -x -C results/quickwins-baseline
```

Use `benchmark_routing_costs.py` to prepare auditable one-day windows
(`--start-day 0`, `99`, `181`), retaining prepared solar data and metadata.
Then compare variants serially:

```bash
uv run --locked python scripts/benchmark_quickwins.py \
  results/quickwins-windows/summer/current/scenario.yaml \
  --baseline-source results/quickwins-baseline/src \
  --output results/quickwins-summer --repeats 3
```

Each short comparison uses three fresh unprofiled processes per variant and
one separately profiled process. `baseline` imports the captured source;
individual variants restore unrelated baseline methods inside the worker.
Source/dependency/input/configuration hashes, pass/fail gates, counters, energy
totals, switch counts, CSV hashes and layer-trajectory differences are retained.
Caching and publication must match every native CSV byte. All native traces,
input excerpts and private data remain in ignored `results/` directories.
