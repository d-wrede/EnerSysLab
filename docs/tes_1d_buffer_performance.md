# TES-1D buffer: native calculation versus adapter costs

Measured on 2026-12-09 using the imported TES-1D 2.1.0, PathSim 0.32.1
and Python 3.13.18. [Measurement samples and source hashes](tes_1d_buffer_benchmark.json)
are portable; the [benchmark](../scripts/benchmark_buffer_costs.py) reproduces
these synthetic, isolated measurements. No production model or controller
behavior was changed for this investigation.

## Required model subset

The existing Solar70 YAML already selects a cylinder with 15 m³ volume,
3 m water height, five water layers, total UA 15 W/K and constant room
ambient 20 °C. TES-1D uses `CylinderGeometry`, `ConstantAmbientLoss`, upwind
advection and water conductivity 0.6 W/(m K). No soil model or soil state is
created for the buffer. Charging and discharging use its four configurable
port heights. Instantaneous outlet temperatures use TES-1D's own port-to-layer
mapping; both instantaneous and interval-mean outlet temperatures, plus all
five water temperatures, are exported. There is currently no separate YAML
list of additional sensor heights independent of the ports.

## Isolated measurements

Each operation starts from the same five-layer profile [80, 70, 60, 50, 40] °C.
The simulated interval is 75 s, with constant 20 °C room air. Charging uses
1 kg/s at 90 °C; discharging returns 1 kg/s at 35 °C. Inactive circuits have
zero flow. Five alternating repetitions of 1000 operations follow a warmup
for each category. Values below are medians, in **microseconds per operation**.

| Mode | Native TES-1D step | Model deepcopy only | One adapter residual | Converged adapter attempt | Residuals per attempt |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standstill | 38.9 | 52.1 | 121.4 | 134.8 | 1 |
| Charging | 44.3 | 49.6 | 122.8 | 133.6 | 1 |
| Discharging | 44.9 | 50.4 | 124.4 | 138.2 | 1 |
| Charging and discharging | 46.2 | 49.6 | 126.3 | 1211.9 | 9 |

The native step includes copying the water state and calling
`ThermalStorage1D.step`, including its own numerical/loss/port bookkeeping.
It is not a measurement of only the five-cell equations. It reuses a warmed
benchmark-owned model; production residuals retain a private model clone.
Native and single-residual water profiles are checked for exact agreement.
The residual category includes boundary evaluation, input construction, full
model cloning, native advancement and outlet extraction. The converged attempt
includes the adapter's buffer/step/revert lifecycle and Newton iterations.
These are nested comparisons, so their times must not be added together.

One adapter residual costs about 2.7–3.1 times the native step in this test.
The clone alone costs more than the native advancement. Simultaneous opposed
flows require nine residual evaluations here: a converged attempt costs about
26 times one native step. The other three synthetic cases close with one
residual because the returned interval outlet means already match the initial
guess. These counts depend on the state, flows and timestep; they are not
universal properties of a five-layer buffer.

The isolated benchmark excludes solar and network routing, PTES and its soil,
the shared four-outlet solve, PathSim graph scheduling, recording and export.
It is not an annual-runtime estimate. The full-system investigation in
[performance_2026-12-09.md](performance_2026-12-09.md) separately finds an
average 6.08 shared residual evaluations per accepted 75 s interval in its
July window; each evaluation advances both stores and recalculates routing.
Its diagnostic buffer cloning time (0.536 s) exceeds buffer advancement
(0.470 s). These earlier diagnostic timings include instrumentation overhead
and must not be combined with the unprofiled microbenchmark as one timing run.

## Consequence

Keep imported TES-1D for the five-layer physical model. Prioritize reducing
repeated full-system evaluations and the cost of isolated trial-model clones.
A smaller observation/publication surface is another potential improvement.
Any implementation must preserve committed state on rejection, the actual
configured port mapping, interface energy conservation and numerical accuracy.
Changing layer count, circulation or coupling timestep changes the physical or
numerical problem and is a separate comparison.

## Reproduction

```bash
uv run --locked python scripts/benchmark_buffer_costs.py \
  --iterations 1000 --repeats 5 --dt-s 75 \
  --output /tmp/tes-1d-buffer-benchmark.json
```

The optional `tes-1d` dependency must already be installed; use
`uv run --locked --extra tes-1d ...` if it is absent. Run benchmarks without
concurrent simulations or tests. Timing noise and other hosts will change
absolute results.
