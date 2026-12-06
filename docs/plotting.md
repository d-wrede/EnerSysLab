# Saved-run plots

`uv run --locked enersyslab plot results/my-run` renders saved results without
loading scenario inputs, importing simulation engines, or rerunning a model.
PNG files and `plot_manifest.json` go to `results/my-run/plots/`; use `--output`
to choose a different directory. The CSVs, simulation manifest and energy
balances remain unchanged.

## Time windows and automatic budgets

`--start-s` and `--end-s` select a window in seconds since the original run
origin. Selection happens **before** reduction. The original samples immediately
outside either bound are included where needed to cover crossing lines and
held intervals. No artificial boundary samples are interpolated. The time axis
still shows hours since the run origin, and cumulative energies keep their
original baseline.

The automatic maximum number of points **per curve** depends on the selected
window duration, not on the full simulation duration:

```python
if duration_s <= 31 * 86400:
    max_points = max(500, round(duration_s / 900))
else:
    max_points = min(50_000, max(2976, round(duration_s / 3600)))
```

| Selected duration | Maximum points per curve |
| --- | ---: |
| 1 day | 500 |
| 28 days | 2,688 |
| 30 days | 2,880 |
| 31 days | 2,976 |
| 60 days | 2,976 |
| 365 days | 8,760 |
| 5 × 365 days | 43,800 |
| 10 × 365 days | 50,000 |

Monthly windows therefore have a budget of **four points per hour**. Above 31
days, the 2,976-point floor avoids a drop in detail until the hourly annual
budget overtakes it. The 500-point short-window floor is an allowance, not a
required number of output points. Constant signals may need only two points.
None of these budgets creates a uniform 15-minute or hourly sampling grid.

```bash
# Inspect one month of a longer run (30 days, budget 2,880).
uv run --locked enersyslab plot results/my-run --start-s 0 --end-s 2592000

# Use every native sample in the selected window.
uv run --locked enersyslab plot results/my-run --full-resolution

# Explicitly override the automatic budget (integer from 2 to 50,000).
uv run --locked enersyslab plot results/my-run --max-points 20000
```

`--full-resolution` and `--max-points` cannot be combined. Explicit budgets
must lie between 2 and 50,000; full resolution bypasses the cap.

## Reduction and timing semantics

Continuous signals, layer temperatures, step sizes and cumulative energies use
time-based min/max selection. Each time bin contributes its actual minimum and
maximum with their original timestamps. The first and last samples survive,
and selected indices are sorted in native order. Bin counts reserve space for
endpoints so the budget is strict, including with irregular adaptive timesteps.
With very small budgets, preserving every extremum is impossible; two or three
points retain only endpoints. No averaging or synthetic values are introduced.

NaN values mark gaps. For series with NaNs, bins reserve an additional slot for
a native gap marker. Multiple short gaps inside one bin can merge. Duplicate
finite timestamps retain native row ordering; they are accepted when the
matching step size is zero. Decreasing timestamps, inconsistent dt, nonfinite
timing, or infinite signal values are rejected.

Discrete commands use the first value, all transitions and the final value
when these fit the budget. Otherwise a warning identifies the channel, switching
point count and budget, and transitions undergo time-based min/max reduction.
Right-continuous telemetry uses `steps-post`; metadata with
`timing: interval_end` uses the value on its original completed interval.

Interval means retain native interval values and edges in a stair plot. At
least one slot is reserved for the final edge, so both the value count and edge
count respect the budget. Reducing an interval curve extends a retained value
across omitted intervals; these displayed spans are **not recomputed averages**.
Cumulative energy endpoints remain exact. Derived mean power is computed from
native energy differences and native dt **before** reduction, never from a
reduced energy curve. Zero-duration event rows yield NaN power, not infinity.
Energy balances are always the saved simulation balances, independent of plots.

Reduced plots cannot show every high-frequency control oscillation, short gap,
or switching event. Inspect a narrower window or use `--full-resolution` for
such details. Min/max retention describes the selected native samples, not
physical behaviour between solver samples.

## Plot manifest

`plot_manifest.json` retains the saved-run context, view limits, balance,
Matplotlib version, input SHA-256 hashes and output filenames. It also records
`full_resolution`, the effective `max_points` (null in full resolution), and a
`curves` list. Each curve reports:

- `component`, `channel` and signal `kind`;
- `method`: `none`, `time_minmax`, `transitions`, or
  `transitions_time_minmax`;
- `source_points`: points in the complete source curve;
- `original_points`: native points in the selected window, including neighbours;
- `displayed_points`: values actually passed to Matplotlib;
- `original_edges` and `displayed_edges` for interval curves (null otherwise).

Derived power channels have an `:interval_mean` suffix. Full-resolution curves
have equal original and displayed counts. Reading a CSV once supplies all
plots for its component; computing provenance hashes streams the input files
separately without parsing them again. NumPy's CSV reader avoids constructing
Python row dictionaries for large traces. No new dependency is required.

## Performance measurement

The benchmark separates CSV loading/validation, figure construction (including
reduction), and PNG rendering. Total time also includes closing figures,
input hashing and writing the plot manifest. Run on the same saved directory,
using separate output directories:

```bash
# Before the change: extract the earlier plotting module from the base revision.
git show HEAD:src/enersyslab/plotting.py > /tmp/plotting-before.py
uv run --locked python scripts/benchmark_plotting.py \
  results/integrated-validation/annual-5layers-75s \
  --plotting-source /tmp/plotting-before.py --output /tmp/plots-before

# After the change: current default reduction.
uv run --locked python scripts/benchmark_plotting.py \
  results/integrated-validation/annual-5layers-75s --output /tmp/plots-after
```

Use the actual base revision in place of `HEAD` after committing the change.
The script writes timings to `<output>/benchmark.json`. Rendering uses Agg,
150 dpi and the same figure dimensions in both versions.

Local measurement on 2026-12-06, Python 3.13.18, NumPy 2 and Matplotlib 3.11.2:
`results/integrated-validation/annual-5layers-75s`, six components with 420,481
native samples each, approximately 475 MiB of CSV data, 34 PNG outputs.

| Phase | Before [s] | After [s] |
| --- | ---: | ---: |
| CSV loading and validation | 16.86 | 5.31 |
| Figure construction, including reduction | 626.41 | 11.41 |
| PNG rendering and saving | 112.17 | 6.27 |
| Total | 756.30 | 23.43 |

The full plotting invocation was approximately **32 times faster** in this
measurement (12 min 36 s to 23 s). Before reduction, Matplotlib construction
and rendering together took about 739 s versus 17 s for CSV loading; building
native stair paths was the dominant cost. NumPy CSV parsing also reduced
loading time. Afterwards, figure construction remains the largest measured
phase, but CSV loading is now a substantial fraction of total runtime.

The reduced annual manifest records 100 curve entries, each within the 8,760
point budget (largest value count 8,758). A separate 30-day CLI window produced
all 34 figures with a 2,880-point budget (largest value count 2,878). Saved input
SHA-256 hashes, energy balances and output filenames matched between the
before/after annual manifests. Outputs were written to separate temporary
directories; source results were preserved.

These are single local wall-clock observations in a shared development
environment, with uncontrolled filesystem/font caches; they are not portable
performance guarantees. An earlier reduced run took 23.03 s. The table uses the
final reduced run after the original run had completed.
