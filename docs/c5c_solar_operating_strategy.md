# C5c: capped solar storage charging strategy

C5c extends the existing stationary collector, shared supply/return pipes and
ideal receiver exchangers. The C4 reference files remain independent. No weather
preprocessing, irradiance, IAM, collector coefficients, pipe losses, storage
geometry, heat losses, network return curve, pellet cascade or integration
settings change. The new entry is
`projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml`.

## Admission and hysteresis

For committed upper water-layer temperature `T_top`, the storage inlet must meet

```text
T_target = min(T_top + charge_difference_k, charge_target_limit_temperature_k)
T_start  = min(T_top + charge_difference_k + startup_difference_k,
               charge_target_limit_temperature_k)
```

The limit is optional. When omitted, the previous uncapped temperature request
and operating-point search remain in use. Absolute temperatures use K internally;
schema 0.2 accepts `charge_target_limit_temperature_deg_c`. The extra word
`temperature` follows the existing unit conversion contract. Differences use K.
A target is a **minimum delivered temperature after supply-pipe losses**, not a
command to clip the actual inlet to that target. Hotter charging is permitted
within physical limits.

The requested target at 2 K charge difference and a 90 °C limit is 42, 62, 77,
87, 90, 90 and 90 °C for top temperatures 40, 60, 75, 85, 88, 89 and 90 °C.
At an 86 °C limit, tops of 80, 85, 88 and 90 °C request 82, 86, 86 and 86 °C.
Startup adds 1 K *before* applying the same limit. Effective hysteresis therefore
shrinks near the limit and vanishes on the capped plateau. There is no timer,
PI controller, new sample clock or predictive integration.

The existing shared `startup_difference_k` still applies independently to the
previously active network and charging paths. In C5c it is 1 K instead of C4's
2 K: with unchanged 2 K direct margin and 60 °C network setpoint, direct solar
needs 63 °C to start and 62 °C to remain active. The storage cap never lowers
these network requirements. A separate startup parameter is unnecessary for
consistent operation; the shared setting's effect on both paths is intentional.

Charging requires a strictly positive actual enthalpy gain relative to the
storage withdrawal/return, `m_charge * cp * (T_in - T_return) > 0`. Comparing inlet
only against the upper layer would incorrectly reject useful charging of a
stratified hot-top/cold-bottom store. The existing top-inlet/bottom-outlet TES-1D
advection and conduction determine any top cooling; C5c does not mix or reorder
layers. With the optional cap configured, charging at a top exactly equal to the
storage maximum is allowed, subject to the inlet limit and positive net gain.
Without the cap the historical strict top-temperature admission remains intact.

## Flow and physical operating limits

The existing pipe-aware point evaluates the actual mixed return, return-pipe
loss, collector characteristic and supply-pipe loss. It tries maximum flow
first; when the delivered temperature is insufficient, it solves the existing
scalar temperature equation (Brent with the existing bounded feasibility fallback).
No mass-flow grid search, storage trial or global coupling iteration is added.
For simultaneous direct heat and storage charging, admission uses the larger of
the two requirements and the existing enthalpy split. Direct network delivery
retains priority. The bounded shared-field solution uses the actual mixed return,
not the colder pure-network operating point. Each storage branch must gain heat.

With the cap enabled, a lossy capped supply branch has an analytical necessary
minimum flow, for pipe ambient `T_air < T_required < T_collector_max`:

```text
m_delivery_min = UA_supply / (cp * log(
    (T_collector_max - T_air) / (T_required - T_air)))
```

Use this to restrict the existing root bracket when maximum flow fails
admission. It avoids rejecting a feasible interior interval just because the
smallest flow loses too much temperature along the pipe. A 1e-9 K feasible-side
margin and floating-point rounding keep the root bracket admissible; the existing
1e-10 K target bias and configured flow tolerance remain. When the request
equals a physical inlet limit, solve the unbounded heating branch to locate the
largest admitted flow at the end of the clipped temperature plateau. This adjustment is
opt-in with the capped strategy, preserving uncapped reference behavior.

C5c sets both routing flow bounds and pump design consistently to **1–30 kg/s**.
The pump's `mass_flow_kg_per_s` is the available design capacity; the existing
validation rejects a routing maximum above it. The operating point and shared
split use the routing bounds. There is no remaining 15 kg/s cap. The unused
solar-to-buffer design branch remains unchanged; the C4 pellet-only buffer
routing bypasses it. 30 kg/s is an exploratory capacity assumption, not a
hydraulic or electrical pump sizing result.

Four temperatures have separate meanings:

| Configuration field, schema 0.2 | Meaning | C5c |
| --- | --- | --- |
| `charge_target_limit_temperature_deg_c` | Optional cap on the minimum charging request | 90 °C |
| `maximum_temperature_deg_c` | Existing collector outlet operating limit, matching the solar controller | 90 °C |
| `maximum_charge_temperature_deg_c` | Optional maximum delivered storage inlet; independent of the minimum request | 90 °C |
| `maximum_storage_temperature_deg_c` | Optional maximum PTES water-layer temperature | 90 °C |

The inlet limit is imposed by inverting the same stationary supply-pipe law for
each candidate flow, and taking the smaller of that upstream limit and the
collector outlet maximum. It applies to shared charging and charge-only points;
network-only operation retains its independent temperature requirement. Optional
separate physical limits require the piped-field supervisor. The PTES maximum
rejects an excessive initial profile and an excessive candidate endpoint before
commit. Inlet-limited upwind charging of an initially admissible profile supplies
the ordinary protection; the endpoint gate is an invariant, not a retrospective
energy adjustment. Environmental boundaries are assumed physically admissible.

If both collector outlet maximum and charging request are 90 °C, positive supply
losses make storage admission impossible. Charging stops and reports an
unreachable requirement. No operating limit is raised. A lower configurable
request (e.g. 86 °C) leaves a feasible temperature margin.

## Power modulation and diagnostics

At an admitted operating flow, retain the unconstrained collector outlet and
its corresponding power. Thermal modulation is

```text
Q_thermal_curtailment = m * cp * max(0, T_unbounded - T_allowed_collector)
Q_collector_actual   = m * cp * (T_collector_actual - T_collector_in)
Q_collector_actual   = Q_network + Q_charge + Q_supply_loss + Q_return_loss
```

The allowed collector temperature includes an active storage-inlet limit. With
sufficient heat acceptance, maximum flow is exhausted before thermal modulation
is necessary. Direct-only demand-limited operation can reduce flow first, as in
C4; it cannot absorb arbitrary power just by increasing circulation. Residual
modulation below a thermal limit is separately recorded as sink curtailment.
The total active modulation is retained in `new_curtailed`, now zero at zero
flow. It is not a solar opportunity-loss estimate. Actual thermal curtailment,
limited heat acceptance and failed temperature admission are separate signals.
In particular, theoretical power at a stopped pump is **not** booked as lost
usable solar heat.

This is idealized rejection of otherwise available collector power. The model
does not simulate stagnation, vapor, pressure, safety hardware, pump electricity
or the destination of rejected heat. It also retains stationary pipes and the
existing quasi-steady collector. Conservation of actual exchanges is distinct
from temporal accuracy or validation against field data.

Accepted routed rows provide these `new_` diagnostics, exported without the
prefix on the collector's normal trace:

- `charge_target_temperature_k`, `charge_actual_temperature_k`,
  `charge_top_difference_k` (a difference, no Celsius offset).
- Existing `mass_flow_kg_per_s` and delivered `outlet_temperature_k`, plus
  actual upstream `collector_outlet_temperature_k` and
  `unbounded_outlet_temperature_k`.
- `thermal_curtailment_power_w`, `sink_curtailment_power_w`,
  `thermal_curtailment_active`, `mass_flow_limited`.
- `operating_mode`: 0 off, 1 direct, 2 charging, 3 both;
  `no_heat_sink`, `temperature_unreachable`.

Temperatures at zero flow or on an inactive receiver are proxies, not transported
heat. Read them together with flow and mode. Unbounded outlet is evaluated at
the actual operating flow; no-flow values are inactive proxies. The target
includes the applicable startup lift for that interval. `mass_flow_limited`
means actual common flow is at the configured maximum, not merely that the
variable-flow controller is active. Unreachable-temperature status includes weak
irradiance insufficient for admission, not only a conflicting hard limit.

The existing `routing_summary.json` gains `solar_operation`: actual maximum flow,
duration-weighted empirical operating-flow p95/p99, hours at maximum flow, hours
with thermal curtailment, thermally curtailed and sink-curtailed MWh, and pump
starts (including an initially stopped pump's first accepted running interval).
Percentiles exclude zero-flow intervals and weight by native accepted `dt_s`.
Energy uses interval power times its accepted duration. No extra trace file,
yearly simulation or per-step percentile calculation is introduced. Rejected
candidates contribute no samples or starts. A physical restart resets controller
memory and counters under the existing contract.

## Validation and reproduction

Focused synthetic tests cover the target/startup equations including 86 °C,
hot-top positive charging and top cooling in TES-1D, negative charge rejection,
weak irradiance/minimum flow, maximum flow and thermal modulation, separate inlet
limits, simultaneous direct/charging operation, lossy unreachable temperatures,
interior feasibility, conservation, rejected private trials, deterministic reset,
unit normalization, pump design validation and uncapped compatibility.

A four-sample synthetic fluctuation around the capped 86 °C admission boundary
produces two starts when the top is 85 °C (zero effective hysteresis), compared
with one retained start at an 82 °C top. This explicitly confirms the increased
switching sensitivity of the plateau; no extra dwell-time policy is introduced.
The ordinary summer window below the plateau has one start for both C4 and C5c.
It does not establish an annual switching frequency for a hot seasonal store.
The YAML CLI exports confirm a summer maximum of 22.800736 kg/s, operating p95
22.689785 kg/s and p99 22.788197 kg/s; time at the 30 kg/s limit and thermal
curtailment are zero on that day. Winter has no solar pump start. Both day
exports pass their runtime energy balances.

Final validation: **1,543 tests passed** (including 26 C5c cases), with 14
existing plotting/downsampling warnings. Ruff check and format check pass.
The synthetic thermal-loop and C5c YAML validations pass. Both one-day C5c YAML
CLI runs export successfully and pass energy balances. The stored performance
check's timing failure is qualified separately below.

### Short full-plant measurements

Independent January 1 and July 1 days use `SEASONS` from
`scripts/benchmark_modular_seasons.py`, with the C4 reference's unchanged initial
state, 300 s engineering profile and original component irradiance input. These
are independent initial problems, not a continuous seasonal trajectory or a
periodic initialization. Three serial unprofiled integration repetitions exclude
construction and export. All energy gates pass; each day accepts 288 intervals,
uses 288 external PTES advances/copies and 576 total storage advances. There is
no new integration, global iteration, failed solve or active-set retry.

| Code / configuration | Winter median s | Summer median s | Summer maximum kg/s | Summer starts |
| --- | ---: | ---: | ---: | ---: |
| Base `1a7a132`, C4 | 0.802 | 0.853 | 15.000 | 1 |
| C5c implementation, C4 settings | 0.897 | 0.860 | 15.000 | 1 |
| C5c implementation and settings | 0.735 | 0.903 | 22.801 | 1 |

For **unchanged settings**, energies and every deterministic work counter are
exactly equal before/after. Observed timing changes are +11.9% winter and +0.9%
summer. The physically identical C5c winter's 0.735 s illustrates the timing
variation; these subsecond observations are not a zero-overhead certificate.
Avoiding stopped-pump collector-potential evaluation and inactive inlet-limit
inversions keeps unnecessary diagnostic work out of the hot path.

Changed summer operation uses 576 versus 706 outer residuals, 434 versus 564
routing evaluations and 11,163 versus 11,345 solar point evaluations. Those
reductions follow different physical flow/charging operation; they are not a
new numerical algorithm. Actual collector energy is 9.775394 versus 9.715476 MWh,
direct heat 0.416834 versus 0.362465 MWh, and PTES charging 9.229756 versus
9.222373 MWh. These one-day differences are not annual yield or sizing claims.

The mandatory stored-reference command passes **configuration identity,
physical results and deterministic work** for all three cases. Its timing status
still fails overall (exit 1): winter detailed reports `regression` (+27.1%),
summer detailed `warning` (+19.9%), and summer engineering
`potential_regression` (+31.8%). No historical threshold or reference was changed.
An unchanged-base run on the same host also exits 1: +19.4%, +23.3%, +23.8%, with
summer detailed classified as a timing regression. Direct new/base integration
medians in those checks are 2.262/2.125 s, 3.095/3.185 s and 0.863/0.811 s
(+6.4%, -2.8%, +6.4%). This limits attribution to C5c; retain the stored timing
failure explicitly rather than calling that check passed. Dependency and host
identity were classified comparable by the existing tool. Subsequent source changes add one accepted diagnostic scalar, validation of
unsupported/uninitialized limit configurations, and a local unbounded-temperature
root only for clipped admission plateaus. Those plateaus are absent from these
representative windows and the uncapped stored-reference cases.

### Commands

Run from the worktree root with the locked development and TES-1D dependencies
available. This task reused the existing environment with `UV_NO_SYNC=1`,
`UV_CACHE_DIR=/tmp/uv-c5c`, `MPLCONFIGDIR=/tmp/mpl-c5c` and `PYTHONPATH=src`;
no dependency or lockfile change is needed. A fresh checkout can use normal
`uv sync --locked --extra tes-1d` first.

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
uv run --locked enersyslab validate projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml
uv run --locked enersyslab simulate \
  projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml \
  --duration 24h --output /tmp/c5c-winter-run
uv run --locked enersyslab compare-numerics \
  projects/schloss_tempelhof/benchmarks/performance.yaml \
  --performance-reference docs/performance_reference.json \
  --output /tmp/c5c-performance-check.json
```

Prepare a portable short summer entry without touching tracked configuration:

```sh
uv run --locked python - <<'PY'
from pathlib import Path
import yaml
from scripts.benchmark_modular_seasons import SEASONS
entry = Path('projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml').resolve()
data = yaml.safe_load(entry.read_text())
data['scenario']['duration_s'] = 86400
for key in ('plant', 'controls'):
    data[key] = str((entry.parent / data[key]).resolve())
for source in data['scenario']['sources'].values():
    for key in ('weather_csv', 'solar_csv', 'demand_csv'):
        source[key] = str((entry.parent / source[key]).resolve())
    source['time_offset_s'] = SEASONS['summer'] * 86400
Path('/tmp/c5c-summer.yaml').write_text(yaml.safe_dump(data))
PY
uv run --locked enersyslab simulate /tmp/c5c-summer.yaml \
  --duration 24h --output /tmp/c5c-summer-run
```

To reproduce integration-only timing and work, load either entry with
`load_modular(entry, duration_s=86400)`, build a fresh runtime three times with
`build_modular`, and time only `runtime.run()` with `time.perf_counter`.
Read `work_counters(runtime)` from `numerical_comparison`; report the median and
require repeat energies/work to match. For January use offset 0; for July use
`SEASONS['summer'] * 86400`. Repeat with `solar_70_reference.yaml`. To compare
implementation alone, import `src` extracted with `git archive 1a7a132 src` in a
separate process via `PYTHONPATH`; keep the same reference YAML, input content,
initial states and environment. The full stored-reference command also supports
this source override; point `GIT_DIR` and `GIT_WORK_TREE` at the original checkout
for its read-only revision/status observation when importing an extracted source
tree without Git metadata. Do not mix profiling or simultaneous tests into timings.

## Integration with C5b / C5d

C5c deliberately uses distinct `plants/solar_70_c5c.yaml`,
`controls/solar_70_c5c.yaml` and `scenarios/solar_70_c5c.yaml`. C5b can keep its
parallel `solar_70_c5.yaml` entry and irradiance preprocessing changes.
Integration should select one reviewed C5 plant/control pair and explicitly
select the C5b prepared irradiance source with its provenance. Do not change
irradiance while attributing C5c algorithmic overhead or one-day behavior.
Preserve the C3/C4 entries; reconcile the maintained architecture section rather
than overwriting either branch's additions. C5d owns the shared annual Solites
comparison. C5c performs no annual simulation, parameter optimization or final
pump sizing.

C5d now combines this plant/control pair with Perez in the maintained
`scenarios/solar_70_c5.yaml` entry. The C5c-only entry is retained for isolated
forcing/strategy regressions. See [the annual comparison](c5d_solar70_reference_comparison.md)
for physical restart semantics, convergence and full-year operating evidence.
