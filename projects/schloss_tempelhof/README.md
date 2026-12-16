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
