# Tempelhof: two-circuit stratified PTES

Implemented on 2026-12-06. This is a numerical model comparison with illustrative
plant parameters, not validation against site measurements. The mixed plant with
`try_mixed_comparison.yaml` is the fixed-flow baseline. Both start uniformly at **333.15 K
(60 °C)**, with 5000 m³, constant density 1000 kg/m³, cp 4180 J/(kg K),
UA 250 W/K and storage surroundings at 283.15 K.

## Run and reproduce

```bash
uv run --locked --extra tes-1d enersyslab validate \
  projects/schloss_tempelhof/scenarios/try_stratified.yaml
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/try_stratified.yaml \
  --duration-s 259200 --output results/ptes-smoke
uv run --locked --extra tes-1d python scripts/compare_ptes.py
uv run --locked --extra tes-1d python scripts/compare_ptes.py \
  --duration-s 31536000 --steps 150 75 --output results/ptes-year
```

The weather files must first be prepared as described in the project README.
The script creates explicit scenario YAML for every run, invokes the existing
`simulate` CLI, and retains accepted-step CSV, balances, manifests and CLI output.
`comparison.json` includes energy totals, solver statistics and refinement
checks. Only comparison temperatures are linearly interpolated onto a grid with
spacing equal to the smallest requested maximum interval; native traces remain
unchanged. A reference compared with itself is not convergence evidence.
The default suite needs no weather download; the optional synthetic tests use
small generated weather files. No third-party data or full traces are committed.

## Explicit physical configuration

`plant_stratified.yaml` selects `stratified_water_1d`. The first variant uses a
**cylindrical approximation**, 10 m high, 20 equal-volume layers, upwind
advection, effective conductivity 3.315 W/(m K), the library's buoyancy adjustment,
constant water properties, explicit Euler with automatic stability substeps,
and no headspace or internal heat exchanger. The loss model is
`constant_ambient`: the configured total UA is divided by total wall, lid and
floor area, and local layer temperature determines each area's loss. This gives
the same total UA as the mixed model at uniform temperature. It is not a
transient soil or calibrated PTES geometry model.

Port heights are measured above the floor:

| Circuit | Inlet height | Outlet height | Purpose |
| --- | ---: | ---: | --- |
| Solar | 10 m | 1 m | Hot injection above, lower withdrawal |
| Consumers/boiler | 0 m | 9 m | Lower return, upper supply |

These positions are explicit assumptions, not surveyed dimensions. The inlet
and outlet of different circuits deliberately occupy distinct cells to represent
separate connections rather than a common ideal hydraulic header. The pinned
TES-1D PointDiffusor maps each height to its nearest layer centre. A separate
synthetic simultaneous test uses coincident upper/lower connection cells and
checks the resulting header mixing and nonzero interface energy discrepancy.
Changing heights, layer count or flow can change that discrepancy substantially.
The initial profile is top first and must contain exactly one positive, finite
Kelvin value per layer. Initial profile is scenario state, not plant design.

## Coupling and observations

PathSim 0.32.1 owns attempted dt, events, rejection and acceptance. The adapter
inherits the transactional trial advance from the
[original probe](tes_1d_probe.md), using the pinned TES-1D 2.1.0 MIT source from
`uv.lock`. Before each trial it evaluates both circuits once at the committed
start time, using:

- **Solar collector inlet:** instantaneous layer temperature at `charge_out`
  (lower withdrawal port).
- **Boiler/consumer circuit inlet:** instantaneous layer temperature at
  `discharge_out` (upper withdrawal port). Boiler and consumers then act in the
  configured series order.
- **Solar curtailment:** instantaneous **top layer** temperature, independent
  of the lower collector inlet and of all outlet interval means.

Mass flows, resulting inlet temperatures, weather-dependent powers, demand and
ambient temperature for the circuits are held throughout the attempted interval.
The constant storage surroundings are held as well. TES-1D advances the entire
attempted dt with its own stability substeps. Every trial copies the committed
model and state; only PathSim's successful `sample` commits them and all energy
integrals. Rejection discards the candidate, including solver caches. Reset
recreates layers, model internals, energy integrals, held radiation and events.

At the next interval start, circuits again see the **new instantaneous port
layer temperatures**, not the previous interval means. There is one accepted
coupling interval of feedback delay within each held-input advance. Endpoint
publication for the recorder does not create RK stage feedback. The dummy
PathSim engine marks the block dynamic; it provides no TES error estimate.
PathSim LTE alone therefore cannot establish coupling accuracy.

CSV separates `top_temperature_k`, `charge_port_temperature_k`,
`discharge_port_temperature_k`, and `charge_outlet_mean_temperature_k` /
`discharge_outlet_mean_temperature_k`. The latter two describe the **interval
ending at the row timestamp**; at initialization they equal initial port-layer
observations. `layer_0_temperature_k` is the top layer; `temperature_k` is the
volume mean for the cylinder. TES-1D outlet means can include substep evolution
and, with shared cells, immediate inlet/outlet header mixing. They are not
instantaneous layer temperatures.

Hourly radiation changes through the existing PathSim Schedule. A step ending
at an hourly boundary uses the old radiation; the next interval uses the new
value. Trials crossing a boundary are backtracked by PathSim. No adapter clock,
second scheduler or interpolation of hourly radiation is introduced. Continuous
outdoor temperature is sampled at the interval start for the stratified path;
the mixed reference retains its existing RK stage evaluation.

## Separate conservation and interface accounting

For each accepted interval k and circuit i, TES-1D supplies the outgoing interval
mean. All energies below have units J; positive flow energy enters storage:

```text
E_port,i += dt * m_i * cp * (T_in,i - T_out_mean,i)
E_loss   += dt * Q_loss_mean
R_storage = E_stored(final) - E_stored(initial) - sum(E_port,i) + E_loss

E_circuit,charge = E_solar
E_circuit,discharge = E_boiler - E_delivered
D_i += dt * m_i * cp * (T_out_start,i - T_out_mean,i)
    = E_port,i - E_circuit,i
A_i += abs(dt * m_i * cp * (T_out_start,i - T_out_mean,i))
R_system = delta_E - E_solar - E_boiler + E_delivered + E_loss
         = R_storage + D_charge + D_discharge
```

`charge_flow_energy_j` and `discharge_flow_energy_j` are TES port energies.
`*_interface_energy_j` are the signed D_i; `*_interface_absolute_energy_j`
accumulate A_i to expose cancellation between intervals. Both circuits are
reported individually. `stored_energy_j` uses the external library's reference
at 0 °C. Demand separately checks `E_requested-E_delivered-E_unmet`.

The numerical conservation gate remains `1e-3 J + 1e-8 * scale`, where scale is
the largest absolute storage change, solar, boiler, delivered or loss energy.
`within_tolerance` reports storage and demand conservation. The separate
engineering interface gate (`interface_within_tolerance`) is:

```text
A_charge + A_discharge <= 1 kWh + 0.5% * integral(|Q_solar|+|Q_boiler|+|Q_delivered|) dt
```

Refinement acceptance relative to the finest interval requires **all** maximum
port/mean temperature differences <= **0.25 K**, and each solar, boiler, unmet,
delivered, loss and stored-change energy difference <= **0.01 MWh + 0.5%** of
the finest run's absolute energy. These are explicit exploratory engineering
tolerances for this comparison, not measurement uncertainty or universal model
accuracy. They intentionally distinguish small unmet-heat totals from large
annual throughput. Each numerical and engineering gate must be inspected;
`simulate`'s ordinary conservation status alone is not a refinement certificate.

## Synthetic acceptance evidence

`tests/test_tes_1d_coupled.py` covers charge-only, discharge-only and simultaneous
operation from `[70, 60, 50, 40] °C`, including internal stability substeps and
coincident-port header mixing. A fresh external model independently replays the
accepted intervals: layers agree within 1e-10 K and energies within 1e-6 J.
Every prefix closes the storage balance within 1e-6 J. Circuit discrepancies
are independently checked against TES port energy minus circuit energy.
The simultaneous case explicitly requires a nonzero discrepancy.

The full YAML/weather/feedback path starts with a 5000 s attempt and produces
real PathSim event rejections at hourly discontinuities. Fingerprints of the
committed model and state, clock, energies and outlet observations are identical
before/after rejected attempts; only successful samples enter the CSV. The
hourly synthetic radiation sequence 0 / 800 / 100 W/m² integrates to exactly
900 Wh/m² (1e-5 J/m² absolute tolerance), including the first accepted step after
the switch. Both standalone and full coupled reset runs are array-identical.
The original probe continues to test genuine adaptive LTE rejections separately.

## Tempelhof comparison results

All comparisons below start with the same uniform 60 °C profile.

The prescribed solar flow (15 kg/s) and consumer flow (8 kg/s) remain active
throughout, including zero-yield hours. This is inherited idealized operation,
not a solar pump switching strategy; recirculation can affect stratification.
No conclusions about practical controller superiority follow from these runs.

### First three January days

All six runs pass conservation and the refinement criteria. The held ambient
and demand explain the small delivered-energy difference between the stratified
left-endpoint approximation and the mixed RK reference.

| Model / max interval | Solar MWh | Boiler MWh | Delivered MWh | Unmet MWh | Loss MWh |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mixed / 300 s | 0 | 1.907671 | 28.557001 | 0 | 0.855190 |
| Mixed / 150 s | 0 | 1.907671 | 28.556999 | 0 | 0.855190 |
| Mixed / 75 s | 0 | 1.907671 | 28.557000 | 0 | 0.855190 |
| 1D / 300 s | 0 | 1.336831 | 28.560333 | 0 | 0.816704 |
| 1D / 150 s | 0 | 1.336892 | 28.558667 | 0 | 0.816684 |
| 1D / 75 s | 0 | 1.336923 | 28.557833 | 0 | 0.816675 |

Against 75 s, maximum 1D lower/upper port differences are respectively
**0.006582 / 0.001542 K** at 300 s and **0.002191 / 0.000513 K** at 150 s.
Largest 300/75 energy difference is stored change, **0.002622 MWh**;
boiler differs by **0.000092 MWh**. At the final 75 s timestamp the 1D lower
port is **51.879609 °C**, upper port **56.323782 °C**, volume mean
**55.170560 °C**; the mixed tank is **55.262379 °C**.

The largest absolute conservation residual over the six runs is **0.024828 J**.
Both signed and accumulated absolute interface discrepancies are **0 J** for
these particular configurations and intervals. Distinct connection cells and
one external explicit substep make the outgoing mean equal to the initial
port-layer value here. This equality is not asserted for other configurations;
the coincident-port/substepped synthetic tests explicitly exercise the difference.

These first January days have **zero admitted solar yield**: this study alone
cannot assess solar-yield refinement. The annual 150/75 s pair below additionally
checks the period with useful solar collection and curtailment.

### Full TRY year, plus 150/75 s sensitivity

| Model / max interval | Solar MWh | Boiler MWh | Delivered MWh | Unmet MWh | Loss MWh |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mixed / 150 s | 967.861349 | 1224.557975 | 2167.073737 | 12.042059 | 107.882855 |
| Mixed / 75 s | 967.863967 | 1224.558276 | 2167.076962 | 12.042061 | 107.882549 |
| 1D / 150 s | 985.263553 | 1203.984396 | 2165.729701 | 13.242712 | 106.625740 |
| 1D / 75 s | 985.364872 | 1203.964502 | 2165.809716 | 13.240581 | 106.626622 |

At 75 s, stratification changes solar yield by **+17.500905 MWh**, boiler heat
by **-20.593774 MWh**, unmet heat by **+1.198520 MWh**, and delivered heat by
**-1.267246 MWh** relative to the mixed reference. Lower boiler heat is therefore
not equivalent to improved heat service. Stored-energy change is -83.106964 MWh
(1D) versus -82.537268 MWh (mixed). Annual requested demand also differs because
1D holds the weather/demand from each interval start; the 150/75 pair exposes
this temporal approximation rather than treating it as an exact common forcing.

Both models pass annual refinement. For 1D, 150 versus 75 s changes solar yield
by **0.101319 MWh**, boiler heat by **0.019894 MWh**, unmet heat by
**0.002131 MWh**, delivered heat by **0.080015 MWh**, and losses by
**0.000882 MWh**. Maximum lower/upper port differences are
**0.005766 / 0.015150 K**; volume-mean difference is **0.003228 K**.
The mixed temperature difference is at most **0.000668 K**.

All four annual storage and demand balances pass. The largest absolute storage
residual is **0.151856 J**. Both circuits' signed and accumulated absolute
interface discrepancies remain **0 J** for this variant at both intervals,
for the explicit/disjoint-cell reason given above. Their engineering gates pass.
The annual 1D 75 s run has exactly **420480 accepted intervals**, no rejections,
and **420481 trace rows** including initialization. The 150 s run has 210240
accepted intervals. Lack of annual rejection does not replace the synthetic
rejection test. The mixed 75 s run has 420886 accepted and 572 rejected attempts.

Local artifacts are `results/ptes-3day/`, `results/ptes-annual/` (75 s), and
`results/ptes-annual-150/`. The joined machine-readable annual assessment is
`results/ptes-annual/annual_comparison_150_75.json`; the overview plot is
`results/ptes-annual/comparison.png`. Manifests retain configuration, data, source
and lock hashes. All four annual runs used identical controls hash
`95e39c5f89e7e9d2d7986e6d7ffc01584ddbf41875e5f9aeb33ecd3a15567697`
and lock hash `fa4ea2d8042e33da435324696e1f8b0a0b17560d1ae21c9123c2938dc7d1e83d`.
Their agreement was checked after concurrent workspace edits began.

The initial optional suite passed **57 tests**, Ruff lint and format checks
passed, and the synthetic thermal-loop YAML validated and simulated successfully.
The annual numbers above describe the fixed-flow comparison with the recorded
hashes, not a sampled pump-hysteresis experiment. After concurrent schema,
controller and reporting changes, all six three-day runs were repeated through
the integrated CLI: every energy-balance dictionary is exactly identical to its
original run. The parallel working tree used schema 0.2 display units, normalized
to the same canonical SI configuration.

The comparison explicitly selects `controls_ptes_comparison.yaml` for both
`try_mixed_comparison.yaml` and `try_stratified.yaml`. This preserves the
fixed-flow experiment alongside the parallel migration of the main project
scenario to schema 0.2 and sampled solar-pump hysteresis. The integrated working
tree also accepted schema 0.1 SI inputs. The comparison used the same pump
strategy for both storage models.

Verification of the integrated working tree on 2026-12-06: **99 passed** with `tes-1d`;
**85 passed, 10 skipped** in an independently copied environment with the extra
removed. Ruff lint and format checks pass. The synthetic thermal-loop YAML
validates and simulates with its balance passing. Without the extra, stratified
YAML validation still succeeds and stratified execution fails with the explicit
extra-installation hint; the mixed comparison executes successfully. Canonical
plant, initial state, inputs, solver, weather and normalized comparison controls
were checked equal to those used in the annual runs. The local native CSV hashes
and all per-run manifests remain available with the annual comparison artifact.
