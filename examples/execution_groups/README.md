# Explicit execution groups (C2a)

Run from the repository root:

```bash
uv sync --locked --extra tes-1d
uv run --locked python examples/execution_groups/reference.py
uv run --locked --extra tes-1d python examples/execution_groups/reference.py --coupled
uv run --locked --extra tes-1d python scripts/investigate_execution_groups.py \
  --output /tmp/execution-groups-repeat.json --repeats 3
uv run --locked --extra tes-1d pytest tests/test_execution_groups.py
```

The first command compares the C1 hydraulic plant as native memoryless blocks,
a direct group, and a root group. All use the existing physical junctions,
shared component temperature laws, native mixed-tank integration, and identical
PathSim mode events at 30 s intervals. Only numerical grouping changes.
`HeaderCircuit` components can be replaced independently. The nonlinear root
strategy also supports a component without an affine analytical contract.

The second example has two six-layer TES-1D models, each with its own hot/cold
headers. A transfer circuit takes heat from the first to the second and returns
the second's cold header to the first. Its prescribed flow changes from 1 to 4
to 0 kg/s at 30 s boundaries, reversing net storage flows. The source remains
on store 1, the consumer on store 2. Four header unknowns close jointly against
both private interval responses. Only one accepted PathSim sample commits both.

The production reference composes two existing four-port production residuals
and inherits their unchanged damped Newton method. It is used for one-interval
comparisons at 0, 1, 4 and 40 kg/s transfer with explicit/substepping and implicit
TES. It does not modify the production runtime.

The benchmark also repeats the C1 single-TES separate-header example, compares
10/5/2.5/1.25 s communication intervals for the coupled plant, and forces actual
RKBS32/ESDIRK32 LTE rejections using a native decaying ODE. Accepted times/dt,
trajectories, source hashes and work counters are exported. The output must be
new. No weather or private site data is needed for these examples.

See the [investigation](../../docs/execution_groups_investigation.md) and
[proposed contract](../../docs/execution_groups_contract.md) for limitations.
