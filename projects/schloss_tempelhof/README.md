# Schloss Tempelhof / Solar-70

This is an **uncalibrated engineering application**, not a prediction of the
installed system. Prepared local TRY weather and synthetic demand are required;
there is no implicit download or replacement with synthetic weather.

## Current configuration entry points

Choose the scenario first. Its `plant` and `controls` references select the
corresponding files; similarly named legacy files are not alternative defaults.

| Scenario in `scenarios/` | Plant in `plants/` | Controls in `controls/` | Purpose |
| --- | --- | --- | --- |
| [solar_70_reference.yaml](scenarios/solar_70_reference.yaml) | [solar_70_reference.yaml](plants/solar_70_reference.yaml) | [solar_70_reference.yaml](controls/solar_70_reference.yaml) | C4 baseline for current comparisons; 300 s |
| [solar_70_c5.yaml](scenarios/solar_70_c5.yaml) | [solar_70_c5c.yaml](plants/solar_70_c5c.yaml) | [solar_70_c5c.yaml](controls/solar_70_c5c.yaml) | Consolidated C5 Perez and capped solar strategy; 300 s |
| [solar_70_c5c.yaml](scenarios/solar_70_c5c.yaml) | [solar_70_c5c.yaml](plants/solar_70_c5c.yaml) | [solar_70_c5c.yaml](controls/solar_70_c5c.yaml) | Separate capped storage-charging strategy and 1–30 kg/s pump capacity; 300 s |

C5 combines the offline C5b Perez input with the C5c capped charging strategy.
Both C5 entries now select active pellet-buffer charging: 15 m³, 65/75 °C
hysteresis at the 60 °C network setpoint, 80 °C charge water and a 4 kg/s
charge pump. These are investigation parameters, not optimized design values.
The controller YAML exposes the thresholds as offsets from the network setpoint.

The C5c-only entry is retained for the ongoing forcing/strategy isolation
regression. C5b-only experiments can use the C4 plant/control references in a
scratch copy of C5; the historical entry is recoverable from Git.
See [C5b](../../docs/c5b_solar_irradiance.md),
[C5c](../../docs/c5c_solar_operating_strategy.md), and the
[C5 annual comparison](../../docs/c5d_solar70_reference_comparison.md).
The 300 s annual/monthly energy acceptance does not certify local 0.1 K buffer
accuracy; the historical 300/75 s comparison differed by up to 0.374 K.
A numerical reference is not physical truth.

Supporting files have specific roles:

- `inputs/tempelhof_solar_70.yaml`: aggregate demand assumptions.
- `parameters/htheatstore_3020m2.yaml`: reusable collector parameter mapping.
- `preprocessing/solar_70_c5b.yaml`: offline irradiation comparison settings.
- `reference_data/`: external comparison values and channel mappings.
- `benchmarks/`: maintained numerical/performance regression definitions with
  deliberately frozen C3 baselines; these are not current plant entry points.

## Modular Solar-70 entry points

From the repository root, with the local input data already prepared:

```bash
uv run --locked enersyslab validate projects/schloss_tempelhof/scenarios/solar_70_reference.yaml
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/solar_70_reference.yaml \
  --duration 24h --output results/solar_70_reference/smoke
uv run --locked enersyslab plot results/solar_70_reference/smoke
uv run --locked enersyslab replay results/solar_70_reference/smoke
```

All three scenarios have annual horizons. Shorten exploratory runs explicitly;
run an entire year only to answer a concrete annual/state question. The complete
synthetic example `examples/modular_routing/scenario.yaml` needs no private data.
For offline input preparation use
[scripts/prepare_tempelhof_solar_70.py](../../scripts/prepare_tempelhof_solar_70.py),
[TRY provenance](../../docs/weather/schloss_tempelhof_try.md), and the C5b guide.
The C4 baseline also requires prepared `solar_south_30_components.csv`; see
[its preparation procedure](../../docs/c4f_system_integration.md).
Relative YAML paths resolve against the scenario file.

Physical restart uses `--initial-state-from RUN/restart_state.yaml`. It restores
compatible water/soil/buffer profiles and resets time, control memory and energy
books; it is not seamless numerical/calendar continuation. See
[architecture](../../docs/architecture.md), [results plotting](../../docs/plotting.md)
and [replay](../../docs/replay.md).

## Local storage and experiments

`projects/` contains maintained applications only. Change the appropriate
existing YAML. Retain an additional scenario only for a continuing physical or
validation question, and add its purpose to the table above. Duration/profile
experiments do not justify permanent copies of plant and controls. Put temporary
configurations and outputs together in ignored `scratch/<experiment>/`; preserve
relative input paths or use absolute local paths when copying a scenario there.
Remove disposable work after extracting the required evidence.

`results/` has a default local budget of **5 GiB**. Keep the current working run
and explicitly selected full reference archives. Inspect sizes before large runs
and before handoff; avoid timestamped copies of every attempt. Use fresh output
directories and retire the preceding disposable run after checking its successor.
Do not overwrite a retained reference.

```bash
uv run --locked python scripts/manage_results.py
uv run --locked python scripts/manage_results.py --keep solar_70_reference/year-2
uv run --locked python scripts/manage_results.py --prune solar_70_reference/smoke
# After reviewing the preview:
uv run --locked python scripts/manage_results.py --prune solar_70_reference/smoke --apply
```

`--keep` creates a persistent `.keep` marker. A marker also protects all runs
below its directory. Pruning requires explicit run paths with `manifest.json`;
protected runs, overlapping selections, root/outside paths and symlink aliases
are refused. Unknown files count toward the total but are never selected
implicitly. Nested run sizes can overlap; the total counts each ordinary file
once. `--root scratch --budget-gib 1` can inspect a separate experiment area.
The script does not schedule cleanup or enforce a filesystem quota.

Before removing a completed experiment, retain any required compact configuration
and input identity, code revision, energy/balance metrics and decision in existing
evidence/documentation. Full traces remain necessary for replay, detailed
comparisons and restart; summary files alone cannot reproduce those operations.
The large `modular_result.json` is still part of the current SI audit export and
is used by comparison tools. Do not remove individual archive files to meet the
budget or change numerical settings/accepted-step recording for disk savings.

## Historical configurations

The original mixed/stratified TRY application, direct-buffer variants and C3
migration configurations have moved to
[`tests/fixtures/tempelhof_legacy/`](../../tests/fixtures/tempelhof_legacy/).
They remain only because executable regression tests and bounded comparison
scripts use them. Four redundant scenarios were removed: use `try_stratified.yaml`
for the former `try_stratified_solar_pump.yaml`; the old C3 detailed scenario is
recoverable from Git. Seasonal comparison scripts select bounded windows without
extra permanent scenarios. Existing historical reports retain their original scope;
their recommendations do not select today's default.

Maintained performance checks retain their original physics and thresholds. See
[performance diagnostics](../../docs/performance.md), including the independent
seasonal windows in `scripts/benchmark_modular_seasons.py`. No new full-year
validation is required solely for reorganizing configuration files.

## Active buffer dispatch comparison

PTES preheat below the 60 °C network setpoint is supported with active buffer
charging. Downstream sources provide the remaining lift. Direct solar supply
and surplus PTES charging retain their existing priority and conditions.
The earlier experimental source-temperature restriction has been removed.

The matched C5 first-year comparison at 300 s uses identical inputs and initial
state. The baseline uses surplus-only charging; the corrected run uses active
charging, 65/75 °C hysteresis and 4 kg/s charge flow, with unchanged 80 °C charge
water. These are investigation parameters, not optimized design values.

| Metric | Baseline | Corrected active charging |
| --- | ---: | ---: |
| Lead/follower starts | 164 / 40 | 180 / 31 |
| Running hours per start, lead/follower | 14.09 / 16.70 | 10.83 / 26.02 |
| Fuel energy including starts, MWh | 479.91 | 481.79 |
| Assigned solar coverage, % | 66.7687 | 66.7264 |
| Buffer losses, MWh | 2.394 | 3.334 |
| Unmet demand, kWh | 13.963 | 3.830 |
| Time below supply setpoint, h | 14.67 | 0.50 |

Regenerative use is restored. Supply improves, but total starts increase from
204 to 211 and fuel energy rises by 0.39%; the original start-reduction target
is not met. The model reports fuel energy, not biomass mass. Both years pass
internal physical/conservation gates. No parameter optimization is included.
The reserve estimate cannot anticipate abrupt loss of regenerative supply.
300 s switching trajectories are not a temporal convergence certificate.
Integration times (218.27/188.43 s) were recorded under differing concurrent
local work and do not establish a speedup.

The earlier restricted run is retained as historical evidence only. It reduced
solar coverage to 58.14% and increased fuel energy to 604.16 MWh, so it cannot
isolate the effect of active charging. See the
[compact comparison evidence](../../docs/evidence/boiler_buffer_dispatch.json).

The maintained `solar_70_c5.yaml` entry now enables load-dependent boiler dispatch
in `controls/solar_70_c5c.yaml`: 60/85 kW mode thresholds, 1800 s exponential
smoothing, 600 s debounce, 70 °C proportional target and 15 kW/K gain. Low load
retains the 65/75 °C charge hysteresis and uses minimum boiler output; continuous
operation uses residual demand plus signed temperature feedback. The existing
80 °C boiler source and 4 kg/s physical charge-pump limit remain configured in
the plant/control files. Disable `load_dependent_dispatch` to recover active
hysteretic charging. Historical baseline A also used a different charge-pump
limit and therefore is not a controlled strategy-only comparison with B/C.

The matched B/C annual strategy comparison records 211 → 141 boiler starts,
481.790 → 481.217 MWh fuel energy including starts, and unchanged 3.830 kWh unmet
heat. Plant-assigned solar coverage remains 66.726%. Buffer charge/discharge
falls from 37.431/33.661 to 17.353/13.784 MWh; mean buffer temperature falls from
45.373 to 44.515 °C. These are engineering-profile (300 s) comparisons, retaining
the documented local transient-accuracy limitation. Full distributions, operating
mode hours, rejected follower-policy evidence, seasonal windows and serial
performance checks extend [the dispatch evidence](../../docs/evidence/boiler_buffer_dispatch.json).
Against historical A, C fuel energy remains 1.306 MWh (+0.272%) higher and assigned
solar coverage 0.0422 percentage points lower. The changed physical charge-flow
limit and hysteresis prevent attributing that difference solely to the dispatch
policy; improvement over A on fuel/coverage is not established by this comparison.


### Thermal diagnostic evaluation

The maintained C5 entry includes diagnostic PTES references (0 °C inventory,
10 °C exergy reference, 60/45 °C direct heat, 10–90 °C SOC) and enables network
supply/return binding for buffer direct heat. These settings do not alter physical
operation. The PTES replay group also enables the optional SOC meter. Change
`scenario.thermal_diagnostics` and `thermal_metric_display` in the existing entry
rather than creating another physical variant. All eight combined diagnostic plot
families are produced by `enersyslab plot`; native calendar diagnostics accompany
regular exports and the in-memory run result. Retained C5 year 3 can be evaluated
without another simulation using `scripts/analyze_thermal_metrics.py`; see the
[diagnostic definitions and annual evaluation](../../docs/c5d_solar70_reference_comparison.md#thermal-diagnostic-extension).
