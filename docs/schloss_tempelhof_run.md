# Schloss Tempelhof TRY run — 2026-12-06

The three-day smoke run was completed before the full representative TRY2015
year. Both use the explicit assumptions in
[the project configuration and model notes](../projects/schloss_tempelhof/README.md).
These results are an uncalibrated model example, not measured plant performance.

## Annual energy results

| Quantity | MWh |
| --- | ---: |
| Useful solar thermal yield | 967.844554 |
| Biomass boiler thermal output | 1224.547220 |
| Synthetic requested heat | 2179.086270 |
| Delivered heat | 2167.044196 |
| Unmet heat | 12.042074 |
| Signed storage losses | 107.884856 |
| Change in stored energy | -82.537277 |
| Biomass fuel energy (assumed efficiency 0.85) | 1440.643788 |

POA incident irradiation was 1241.070634 kWh/m². Solar yield is the heat actually
admitted to the water circuit after collector losses and controller curtailment.
The store ends colder than it starts; its initial inventory contributes to the
annual delivery. The emitter model explicitly derates delivery if the heating
curve or enthalpy-flow requirement cannot be met, explaining nonzero unmet heat.

The storage conservation residual is **0.013671875 J**, against a tolerance of
**78013.592051729 J**. The requested/delivered/unmet residual is
**-0.002899170 J**. Both checks pass. A small balance residual establishes
conservation, not calibration or the accuracy of the assumed physical models.

The numerical comparison used `max_dt_s=900` instead of 1800 and relative
solver tolerance `1e-8` instead of `1e-7`. Annual delivered heat changed by
0.049464 MWh, solar yield by 0.025652 MWh and unmet heat by 0.000026 MWh.
All reported annual energy totals changed by less than 0.05 MWh and 0.003%.
Incident POA energy was unchanged to floating-point precision. This is a
numerical sensitivity check, not a physical validation.

## Native trace and reproducibility

Local artifacts:

- `results/schloss_tempelhof/smoke/`: three January days, 259200 s.
- `results/schloss_tempelhof/try_typical/`: primary full-year run.
- `results/schloss_tempelhof/try_typical_repeat/`: independent repeat.
- `results/schloss_tempelhof/convergence/`: tighter numerical comparison.

Each directory contains `energy_balance.json`, `manifest.json` and `ptes.csv`.
The primary run reached exactly **31536000 s**. Its native CSV contains the
initial condition plus **20177 accepted steps** (20178 rows); 24006 attempted
steps include 3829 rejected attempts from error control and event localization.
No rejected physical states appear in the CSV. Stored temperature ranges from
318.564977 K to 356.747711 K. Timings and dt remain irregular and available for
debugging. The measured PathSim integration runtime was approximately 2.85 s on
the development host; this is not a portable performance guarantee.

The repeat's energy-balance JSON and complete native CSV were **byte-identical**
to the primary run. CSV SHA-256:

```text
1866565f0291d87d2f757527f3da87533edbc8cc795bfea777d4e59a488609ed
```

Prepared weather SHA-256:

```text
edab4b0a03cc18ed07b946efebb897aba7f4c2ff76e2ec77116f58dc040b0626
```

Prepared collector-plane solar CSV SHA-256:

```text
ce2d9febe34eb6276f7a66fc8927b1b0d84f7b66e489601f046b2603940ba088
```

Each manifest preserves exact normalized input/solver settings and hashes of
original configuration, source code, lock file, prepared data and metadata.
Execution-time statistics can differ between otherwise identical repeats.
The source data, traces and manifests remain local and ignored by Git; this
public run record contains only model aggregates and reproducibility checksums.

## Checks

`uv run --locked ruff check .`, `uv run --locked ruff format --check .` and
`uv run --locked pytest` were run, together with validation and YAML execution
of the original synthetic thermal-loop example. Synthetic tests include
controller ownership, heating-curve delivery and unmet heat, offline
transposition, stale prepared-data rejection, circuit restrictions, hourly
PathSim event localization, rejected-trial recording, energy closure and reset
replay. No test requires site weather or measurements.
