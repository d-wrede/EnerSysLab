# Saved-run plots

`uv run --locked enersyslab plot results/my-run` renders saved results without
loading scenario inputs, importing simulation engines, or rerunning a model.
One interactive HTML per component and `plot_manifest.json` go to
`results/my-run/plots/`; use `--output` to choose a different directory.
Plotly.js is written once as `plotly.min.js` in that directory. Copy the HTMLs
**together with this file** for offline viewing; no server or CDN is needed.
`--show` opens the HTML files in the browser. Under WSL it uses `wslview` when
available, otherwise Windows PowerShell with a Windows/UNC file path to open
the Windows default browser. An explicit `BROWSER` environment variable takes
precedence. If opening fails, one warning points to the saved files; exporting
still succeeds. Browser requests run after all files and the manifest are saved.
Select the renderer explicitly:

```bash
# Traditional Matplotlib figures, saved as PNG and displayed in windows.
uv run --locked enersyslab plot results/my-run --renderer matplotlib --show

# Interactive Plotly HTML, opened in the browser.
uv run --locked enersyslab plot results/my-run --renderer plotly --show
```

Without either flag, Plotly HTML remains the default. `--format png` and
`--format html` still select Matplotlib and Plotly respectively. Combining
`--renderer` with an incompatible `--format` is an error.

PNG export uses Matplotlib/Agg; `--show --format png` displays its figures.
Both formats use the same prepared curves and reduction options. The CSVs,
simulation manifest and energy balances remain unchanged.

## Interactive component views

Available temperatures, mass flows, powers, commands, cumulative totals, step
sizes and PTES layers appear in separate subplots with linked time zoom. Click
legend entries to hide/show curves; double-click isolates one curve. The common
hover uses a shared time cursor. Each value also shows its **native time in
seconds**, because independently selected extrema can have different timestamps.
For interval curves it shows the original completed `(start, end]` interval;
reduction may extend its displayed stair span beyond that original interval.
The title states `Reduced curves` or `Native resolution`.

PTES layers run from highest to lowest cell centre, red through neutral to blue.
Tooltips show height above bottom and temperature in °C. Legacy runs without
height metadata retain their exported numeric layer indices; no heights are
inferred. Layer curves share the same selection as their ordinary channels.

The reader and preparation live in `plotting.py`. `PreparedCurve` carries native
times or interval edges, display values, units, labels, kind, drawing style and
hover provenance. Plotly and Matplotlib only render and write those curves.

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
Right-continuous telemetry uses post steps (`hv` in Plotly); metadata with
`timing: interval_end` uses the value on its original completed interval,
including continuous observations declared with that timing.

Interval means retain native interval values and edges in a stair plot. At
least one slot is reserved for the final edge, so both the value count and edge
count respect the budget. Reducing an interval curve extends a retained value
across omitted intervals; these displayed spans are **not recomputed averages**.
Cumulative energy endpoints remain exact. Derived mean power is computed only for energy channels (J or J/m²), from
native energy differences and native dt **before** reduction, never from a
reduced energy curve. Zero-duration event rows yield NaN power, not infinity.
Energy balances are always the saved simulation balances, independent of plots.

Reduced plots cannot show every high-frequency control oscillation, short gap,
or switching event. Inspect a narrower window or use `--full-resolution` for
such details. Min/max retention describes the selected native samples, not
physical behaviour between solver samples.

## Plot manifest

`plot_manifest.json` retains the saved-run context, view limits, balance,
output `format`, `renderer`, `renderer_version`, input SHA-256 hashes, local
`assets` and output filenames. The renderer-specific `matplotlib_version` or
`plotly_version` is also included, along with `full_resolution`, the effective `max_points` (null in full resolution), and a
`curves` list. Each curve reports:

- `component`, `channel` and signal `kind`;
- `method`: `none`, `time_minmax`, `transitions`, or
  `transitions_time_minmax`;
- `source_points`: points in the complete source curve;
- `original_points`: native points in the selected window, including neighbours;
- `displayed_points`: selected native values passed to the renderer (the HTML
  stair repeats its final value at the closing edge);
- `original_edges` and `displayed_edges` for interval curves (null otherwise).

Derived power channels have an `:interval_mean` suffix. Full-resolution curves
have equal original and displayed counts. Reading a CSV once supplies all
plots for its component; computing provenance hashes streams the input files
separately without parsing them again. NumPy's CSV reader avoids constructing
Python row dictionaries for large traces. Plotly is a locked project dependency.

## Performance measurement

The benchmark separates CSV loading/validation, common preparation/reduction,
figure construction, and serialization/rendering. Total time also includes input
hashing, local JavaScript and plot-manifest output. It records file/asset sizes.
HTML is the default; pass `--format png` to measure PNG export. Run on the same
saved directory, using separate output directories:

```bash
# Before the change: extract the earlier plotting module from the base revision.
git show HEAD:src/enersyslab/plotting.py > /tmp/plotting-before.py
uv run --locked python scripts/benchmark_plotting.py \
  results/integrated-validation/annual-5layers-75s \
  --plotting-source /tmp/plotting-before.py --format png \
  --output /tmp/plots-before

# After the change: current default reduction.
uv run --locked python scripts/benchmark_plotting.py \
  results/integrated-validation/annual-5layers-75s --output /tmp/plots-after
```

Use the actual base revision in place of `HEAD` after committing the change.
The script writes timings to `<output>/benchmark.json`. Rendering uses Agg,
150 dpi and the same figure dimensions in both versions for PNG export.

### Earlier PNG baseline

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

### Plotly HTML export and browser acceptance (2026-12-07)

Measured with Python 3.13.18, Plotly 6.9.0 and NumPy 2 on the same saved
`results/integrated-validation/annual-5layers-75s` run (six components,
420,481 native rows each). No simulation was run. The updated benchmark above
reported:

| Phase | HTML export [s] |
| --- | ---: |
| CSV loading and validation | 4.67 |
| Shared preparation and reduction | 1.22 |
| Plotly figure construction | 0.26 |
| HTML serialization and saving | 0.25 |
| Total, including hashes, JavaScript and manifest | 6.74 |

Six HTML files total **28.46 MiB** (29,844,299 bytes); individual views range
from 1.54 to 12.50 MiB. The shared `plotly.min.js` adds **4.63 MiB**
(4,851,164 bytes) once per output directory. The point budget remains 8,760;
dense command transitions produce the existing explicit reduction warnings.
These are local observations with warm filesystem caches, not a portable
performance guarantee. Browser load/render time is separate from export time.

Local Chromium/Playwright checks opened the files using `file://` while blocking
HTTP(S): no network requests and no JavaScript errors occurred. The PTES view
showed heights 9, 7, 5, 3, 1 m from red to blue, with native time and °C in its
layer tooltip. A mouse drag zoomed the shared time coordinate for every subplot;
clicking the 9 m legend entry hid that curve. Unified hover exposed different
native timestamps for independently reduced extrema under the same cursor.
The saved house mixing/bypass command used `hv` stairs and reported its native
completed interval in the tooltip. A full-resolution window around its change
can be inspected with `--start-s 45000 --end-s 50000 --full-resolution`.

CLI portability tests copy both unversioned and result-1.0 fixtures, delete the
source, reject any runtime or Matplotlib imports, and still export offline HTML.
Tests compare input hashes before/after, cover windowing, native energy-derived
power, NaN gaps, right-continuous commands and interval-end observations, and
exercise both formats with explicit budgets and full resolution. The existing
Matplotlib plot tests explicitly request PNG where file output is asserted.
