# Saved-run plots

New simulation exports (result version 2.0) use °C, kW and kWh in CSV and
balance JSON, with matching manifest metadata. The reader also supports version
1.0 and unversioned SI files. It normalizes data to SI for analysis, then applies
the shared `enersyslab.units` presentation conversions; total energy plots use
MWh. Temperature differences remain K without a Celsius offset.

`uv run --locked enersyslab plot results/my-run` renders saved results without
loading scenario inputs, importing simulation engines, or rerunning a model.
One interactive HTML per selected diagram and `plot_manifest.json` go to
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

## Output profiles and semantic diagrams (P1)

The default `overview` selects energy supply and demand, storage inventory and
usable heat/SOC, water temperatures, solar yield/irradiance/efficiency, heat
supply and total losses. Existing native calendar reports add monthly and yearly
energy summaries and energetically weighted collector efficiency. Missing
channels omit evidence; no complete Tempelhof plant is required.

`detailed` adds component temperatures/flows, charge and discharge, exergy,
thresholds, stratification, operating states and detailed loss paths. `debug`
adds accepted steps, residuals, coupling errors, internal routing/control and
counterfactual quantities. The eight thermal diagnostic groups are integrated
rather than exported again. Actual temperatures upstream and downstream of pipes
remain distinct, as do diagnostic temperatures that mask idle samples.

```bash
enersyslab plot RUN --profile overview
enersyslab plot RUN --profile detailed --component collectors --component ptes
enersyslab plot RUN --profile debug --group numerics
# An explicit channel selection includes an original alias even in overview.
enersyslab plot RUN --component collectors --channel charge_actual_temperature_k
# Complete original component views, including aliases and technical channels.
enersyslab plot RUN --profile debug --raw-channels
```

`--component`, `--group` and `--channel` can be repeated. Channels accept either
a plain channel ID or `COMPONENT.CHANNEL`. Explicit channels bypass profile
exclusion and alias collapsing; component/group filters still apply. Group IDs
include `energy_balance`, `storage_energy`, `storage_temperatures`, `solar`,
`heat_supply`, `losses`, `storage_thresholds`, `storage_exergy`,
`storage_stratification`, `storage_exchanges`, `solar_operation`,
`component_signals`, `control_diagnostics` and `numerics`. Component-only groups
have component-prefixed output filenames. Unknown components retain generic
views, including their available raw channels, in every profile.

Both renderers receive the same diagram definitions and `PreparedCurve` values.
Plotly saves one HTML per diagram with semantic panels; Matplotlib saves one PNG
per panel. Units remain separated. Dimensionless efficiency, SOC and operating
state have distinct panels. For unsupported legacy components and explicit raw
views, the historical component grouping remains available.

The plot manifest records profile/filters, selected diagram signals, source IDs,
role, temporal meaning, priority, related group, event-preservation intent and
presentation aliases. `native_minimum_si` / `native_maximum_si` are full-coverage
native extrema before reduction, not extrema of the displayed window. Native
calendar summaries and balances remain available in the manifest even if their
curves are hidden. Monthly/yearly plots omit periods crossing the selected
window boundaries; their stored reports retain exact period coverage.

Proven routed collector outlet aliases (`charge_actual`, `direct_outlet`,
`charge_outlet`) share one curve when the canonical outlet and timing are
available. The collector outlet itself is upstream of the supply pipe and is
kept. Masked diagnostic outlets are kept. Unbranched stationary-pipe/collector
strands share a mass-flow curve only with common medium, direction, timing and
native grid; parallel or uncertain connections remain separate. Mixed-tank top, bottom and single-layer temperatures share the mean-temperature
curve when it exists; this alias rule does not apply to stratified storage.
Native step
grids are fingerprinted together with dt, so different histories remain visible.
No raw channel or saved result is removed or rewritten.

### Using native arrays without an archive

The Python preparation API accepts `ResultSource` providers. `TraceSource`
adapts component arrays or a generator of native SI `Trace` objects:

```python
from enersyslab.plot_definitions import TraceSource
from enersyslab.plotting import plot_run

source = TraceSource(
    manifest={
        "duration_s": duration_s,
        "plant": plant_metadata,
        "thermal_metrics": native_thermal_reports,
    },
    balances=native_balances,
    traces=iter(native_component_traces),
)
plot_run(
    None, source=source, output="scratch/direct-plots", profile="overview"
)
```

No CSV export is required. Native arrays must carry actual accepted times/dt and
SI channel metadata; provider iteration may release each component after its
curves have been prepared. Recreate a generator for another render invocation. The modular runtime's
`thermal_diagnostic_traces` already exposes selective `(times, dt, data,
interval_channels)` tuples after `run()`; these can be wrapped as `Trace` objects,
with `timing: interval_end` for their interval channels, and paired with
`result["thermal_metrics"]`. Missing channels remain omitted.
All statistics and exchanges must be evaluated on native intervals before plot
reduction. Solar coverage uses the shared single-source network assignment,
including initial stored heat; it stays unavailable without that evidence.
The source interface does not require keeping all raw data in RAM. The current
saved-run adapter still loads complete CSV archives; selective loading and
online/reduced providers belong to P3. P2 reduction is described below.

### P1 saved-year validation

Checked against `results/solar_70_c5/reference/year-1`, with a 500-point
presentation budget, without rerunning the year. Baseline preparation was loaded
from revision `b009826`; all profiles use the same native saved results.

| Selection | HTML files | HTML curves | PNG files | PNG curves |
| --- | ---: | ---: | ---: | ---: |
| Before P1 | 17 | 513 | 68 | 442 |
| Overview | 12 | 94 | 25 | 94 |
| Detailed | 25 | 373 | 74 | 373 |
| Debug | 28 | 430 | 85 | 430 |

Before P1, HTML appended eight diagnostic families, while PNG did not; PNG
also repeated layer curves in its general temperature figure. After P1, both
renderers share the same logical curves, including native calendar summaries.
More files in Detailed/Debug reflect finer semantic separation, rather than a
requirement to open every diagram. The new profiles resolve 5/12/20 presentation
aliases respectively. Storage charge/discharge/loss powers explicitly declared
as native derivatives of cumulative exchanges replace duplicate derived power
curves; cumulative energies themselves remain visible. Explicit channel/raw
selection restores these derived curves too. Legacy irradiance declarations of
`unit: 1` are normalized to `W/m²` while retaining their interval semantics.

Overview examples were exported as offline Plotly HTML and Matplotlib PNG.
The existing synthetic thermal-loop YAML also ran through the simulation CLI
with successful balance checks and a Detailed HTML export. No physical model,
controller, hydraulic configuration or accepted-step recording changed.

Historical P1 limitations (superseded by P2 below): the archive reader was eager, generic legacy components
retain their raw fallback, and colours remain unchanged. Current downsampling can
omit switching events when its budget is exceeded; the warnings and native
full-resolution option remain. P2 owns coordinated/event-preserving reduction;
P3 owns selective loading, export and online aggregation. The local result
inventory already exceeds its 5 GiB budget (7.638 GiB of protected references at
validation); examples were written outside `results/`, and references were kept.

## Interactive component views

Available temperatures, mass flows, powers, commands, cumulative totals, step
sizes and PTES layers appear in separate subplots with linked time zoom.
Each subplot has its own nearby legend: click an entry to hide/show a curve;
double-click isolates a curve in that legend. P2 uses **single-observation hover**:
date/time, signal name, value and unit. This avoids presenting nearest points
from different native intervals as simultaneous values. The debug profile adds
native timestamps and interval bounds. Matched axes synchronize zoom/pan;
spikes provide a local vertical cursor. Cross-panel aggregated hover is disabled.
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
uses calendar coordinates when available; cumulative energies keep their
original baseline. `--relative-time` explicitly restores simulation hours.
Without a calendar, short views automatically use seconds or minutes.

`time_reference.start_datetime` is a calendar origin; the saved
`source_time_offset_s` is added once. Abstract weather years use a labeled
synthetic 2001 reference calendar in fixed MEZ, never the TRY product year.
Calendar coordinates advance continuously with elapsed simulation seconds.
Repeated weather cycles remain 365 days; after a display leap day, weather-cycle
month boundaries can differ from display-calendar months. No artificial day is
inserted into a physical interval to realign them. Older modular archives with a saved
`scenario.sources.*.weather_csv` binding use that same abstract-year contract.
Plotly adapts ticks on zoom; Matplotlib uses automatic concise date formatting.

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

Continuous states and cumulative energies use time-based min/max on native
samples. Component channels share a coordinated selection on their existing
native grid; the extrema allowance is divided across signals before taking the
union. Component grids are never merged or interpolated. M4 would spend two
additional slots per bin on interior first/last samples: we retain global
endpoints and prioritize mandatory events instead of reducing the number of
extrema bins. No averaging is enabled.

Global extrema of each selected signal are also retained, even if a tiny
budget cannot accommodate their union. Mandatory points include both sides of missing-data boundaries, discrete
transitions, zero/sign activity edges of powers and flows, and crossings plus
excursion extrema of saved same-unit temperature/power/flow limits or setpoints.
Energy-above-threshold observations are not interpreted as limits. Crossings
are conservative display comparisons within a component, not new physical
alarms. No unrecorded transient or undeclared physical threshold is inferred.
All discrete transitions survive, including rapid chatter. Tiny budgets may be
exceeded: `budget_exceeded` records this, HTML annotations identify affected
curves, and discrete overflow warns. Dense events can approach native size;
mandatory points are never multiplied across unrelated component grids.

Interval values are drawn as separate **native interval segments**, each ending
at its actual saved end. Omitted intervals are gaps, never prolonged plateaus.
Two endpoints and one NaN separator per selected interval explain the larger
renderer vertex count. `PreparedCurve.interval_starts` and `interval_ends` are
authoritative; the legacy `x` selection envelope is retained for compatibility.
Both renderers consume the same segment arrays. Discrete endpoint observations
remain right-continuous post steps. Duplicate native timestamps retain ordering;
zero-duration energy-derived rates are undefined.

Cumulative values, derived interval powers, energy balances, calendar statistics,
coverage and efficiencies are evaluated on native data before display reduction.
Saved archives are unchanged. Static HTML zoom cannot recover omitted samples;
regenerate with `--start-s`/`--end-s` or `--full-resolution`. State lines between
selected endpoints remain visual approximations, not interpolated measurements.

## Plot manifest

`plot_manifest.json` retains the saved-run context, view limits, balance,
output `format`, `renderer`, `renderer_version`, input SHA-256 hashes, local
`assets` and output filenames. The renderer-specific `matplotlib_version` or
`plotly_version` is also included, along with `full_resolution`, the effective `max_points` (null in full resolution), and a
`curves` list. Each curve reports:

- `component`, `channel` and signal `kind`;
- `method`: `none`, `time_minmax`, `transitions`, or
  `coordinated_time_minmax`, with `_budget_exceeded` where applicable;
- `source_points`: points in the complete source curve;
- `original_points`: native points in the selected window, including neighbours;
- `displayed_points`: selected native values;
- `renderer_vertices`: including duplicated interval ends and NaN separators;
- `budget_exceeded`: mandatory selection exceeds the requested value budget;
- `original_edges` and `displayed_edges`: legacy interval selection-envelope
  counts (null otherwise); actual drawing size is `renderer_vertices`.

`display_time_reference`, `relative_time`, `hover_policy` and `static_resolution`
record the rendering contract separately from the original time reference.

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
clicking the 9 m legend entry hid that curve. The original global unified hover exposed different native timestamps for
independently reduced extrema under the same cursor. The subsequent interaction
revision limits that comparison to the hovered subplot.
The saved house mixing/bypass command used `hv` stairs and reported its native
completed interval in the tooltip. A full-resolution window around its change
can be inspected with `--start-s 45000 --end-s 50000 --full-resolution`.

CLI portability tests copy both unversioned and result-1.0 fixtures, delete the
source, reject any runtime or Matplotlib imports, and still export offline HTML.
Tests compare input hashes before/after, cover windowing, native energy-derived
power, NaN gaps, right-continuous commands and interval-end observations, and
exercise both formats with explicit budgets and full resolution. The existing
Matplotlib plot tests explicitly request PNG where file output is asserted.


## Layout and interaction concept

The initial HTML layout grouped channels by unit/kind and followed CSV discovery
order. That gave correct curves but no deliberate reading order. Its global
hover and single long legend made the component page unnecessarily crowded.
Moving a figure into a browser is not, by itself, an analytical improvement.

### Implemented component views

Panel order is now deterministic and independent of CSV column ordering:

| Order | Panel | Analytical purpose |
| --- | --- | --- |
| 1 | Process temperatures, water layers, ground temperatures | State and available temperature levels; water and soil remain separate |
| 2 | Actual mass flows and thermal powers | Transport and delivered/extracted heat, with separate physical units |
| 3 | Commands, separated by display unit | Compare controller decisions with the physical response above |
| 4 | Irradiance | Explain external solar forcing when available |
| 5 | Inventory changes and cumulative energy totals | Separate changes in stored energy from integrated throughput |
| 6 | Operating time and other available signals | Supporting evidence, retaining unknown optional channels |
| 7 | Interface diagnostics and accepted step sizes | Numerical quality, without mixing tiny residuals into operating power plots |

Temperatures, commands and energies are never put on the same numeric axis.
Water layers stay adjacent to process temperatures, ordered top to bottom.
Each panel has its own matched time axis, local unified hover and local legend.
Zooming/panning changes the time window for the entire component view; hiding
one curve affects that curve only. All panels show time ticks to avoid needing
to scroll to the bottom to read time. Native sample times and interval provenance
remain in tooltips, and hidden curves are omitted by Plotly's hover engine.
This historical layout still applies to generic/raw component HTML views.
P1 semantic views use the common panel definitions for both renderers.

### Operating-question views and further interaction work

A component page remains useful for complete inspection. For daily analysis,
complement it with curated views that combine components **only when needed to
answer the same question**. P1 now implements profile-based cross-component groups and native calendar
summaries. The richer interaction workflow below remains a proposal:

| View | Curves that should be together | Question |
| --- | --- | --- |
| Solar charging | Irradiance; collector inlet/outlet and receiving-store temperatures; pump command and actual flow; admitted/curtailed heat | Why does the solar circuit charge or stop? |
| Heating supply | House supply setpoint/actual and return; requested/delivered/unmet heat; PTES/buffer discharge and boiler heat; bypass position/flows | Is demand met, and which branch supplies it? |
| Storage | Water layers and relevant inlet/outlet temperatures; charge/discharge/loss powers; water inventory change | Does stratification remain useful while charging/discharging? |
| Ground losses | Water/near-wall temperatures; one selected soil chain and its cells; transfer, far-field loss and soil inventory change | Where does heat go, and on what timescale? |
| Energy assessment | Separate energy contributions over the selected interval, both boundary inventories and saved conservation residuals | What is the energy accounting over this period? |
| Numerical diagnostics | Accepted dt, coupling/interface errors and conservation evidence | Can the numerical result be trusted? |

Use tabs or a view selector for these questions, rather than a single page of
all available plots. Show roughly three to five related panels at once; make
solver diagnostics an explicit selectable view. Soil cell profiles need a chain
selector rather than dozens of indistinguishable curves in one hover. Missing
historical channels should omit evidence explicitly; never infer measurements.

Within one view, share the time range and a reference cursor, but keep value
popups local. Keep temperature thresholds and actual/setpoint pairs together;
keep commands adjacent to the response they drive. A later run selector could
compare the same channels across years or plant variants. Stable semantic
colours should identify the same signal across these views; height remains the
colour meaning for layer profiles. Useful future controls are a component/view
navigator, focused or detached chart views, and compact/expanded tooltip detail.
These controls must keep the existing offline saved-run contract.

### What Plotly contributes and where it is displayed

Its practical value here is synchronized inspection: zoom into a pump or bypass
change once, compare temperature, flow and heat response over that same window,
hide irrelevant curves, and read native values. HTML can also be shared with
someone who has no Python installation, together with the local JavaScript.
Separate Matplotlib windows remain useful for manually arranging figures and
for static reports; `--renderer matplotlib` remains a supported choice.

Interactive Plotly uses JavaScript in a web rendering environment. A normal
browser tab is one option, not a requirement: notebooks and supported IDE views
can display figures too, and a desktop shell could embed a WebView. A desktop
wrapper would add packaging and window-management work, not improve the curves
by itself. The current CLI deliberately exports portable offline HTML and opens
the default browser; it does not yet provide an embedded desktop viewer.
Static Plotly image output is also possible, but loses the interactive benefits.
See [Plotly display options](https://plotly.com/python/renderers/) and
[hover modes](https://plotly.com/python/hover-text-and-formatting/).


### Modular results

The regular plot command accepts newly exported modular routed Solar-70 runs and
short solar/storage/supply references. No runtime or TES dependency is loaded.
Both renderers share `load_run` and `prepare_curves`, including interval-mean
powers/flows, endpoint water/ground profiles, cumulative routing and boiler
energies, boiler modes/starts, and native dt/coupling diagnostics. The existing
`--max-points`, `--full-resolution`, time-window and renderer options apply.
Older JSON-only modular runs lack historical ground/layer observations and must
be rerun to obtain these traces; the plot command never reconstructs them.

The synthetic CLI matrix in `tests/test_result_tools_regression.py` also checks
stratified/iterative and analytical mixed/explicit saved runs. Both PNG and HTML
exports cover model-dependent channels, water/soil profiles, native irregular
times, a selected window, explicit reduction and full resolution. Input hashes
must remain unchanged through replay and plotting. Existing legacy SI/result-1.0
portability tests remain applicable; missing historical measurements are never
reconstructed. See [replay regression checks](replay.md#regression-checks-for-modular-result-tools)
for the local generation and browser commands.

## P2 saved-result validation

[Compact measurements](evidence/plotting_p2.json) use the saved C5 reference
second year, without a new annual simulation. The collector comparison selects
inlet/outlet temperature, flow, power, operating state and cumulative yield;
state/power companions and accepted dt are prepared by the same API. P1 uses
`8aedb9a` preparation, renderer **and** reduction functions. Wall times exclude
archive loading and are observations, not runtime performance gates.

| Four-day summer view | Selected native values | HTML bytes | Generation seconds |
| --- | ---: | ---: | ---: |
| P1, budget 100 | 546 | 41,050 | 0.031 |
| P2, budget 100 | 510 | 93,666 | 0.041 |
| Native resolution | 9,218 | 1,460,733 | 0.057 |

P2 needs more bytes per selected interval because it retains both real endpoints,
gap separators and provenance. The annual 100-point comparison retains 22,441
values across eight prepared curves: all 1,389 saved operating-state transition/end
points survive, along with related activity edges. This deliberate budget
overflow is recorded, unlike P1's omitted switching events. Annual semantic
storage temperatures, solar and heat supply produce six HTML files; four-day
summer and autumn windows were also generated in native and reduced resolution.

Reproduce the maintained view with:

```bash
enersyslab plot results/solar_70_c5/reference/year-2 --profile detailed \
  --component collectors --component ptes --component consumers \
  --start-s 15552000 --end-s 15897600 --max-points 100 --output /tmp/p2-summer
# Repeat with --full-resolution instead of --max-points 100.
```

The synthetic thermal-loop YAML validated and simulated with passing balances,
then produced six reduced HTML plots. The Matplotlib solar temperature plot was
visually inspected. Automated tests cover prepared values, interval endpoints,
calendar coordinates, linked Plotly axes, single-observation hover and archive
integrity. **Interactive browser acceptance remains open:** the available
Playwright service lacks its required Chrome binary. A browser hover/zoom visual
check has therefore not been claimed. Generated comparison HTMLs and PNGs are
retained locally under `/tmp/enersyslab-p2-plots`; they are not public test data.
The existing protected result inventory was already 7.638 GiB; no reference was
deleted and no new plots were added under `results/`.


## Export profiles and direct plots (P3)

Export profiles are independent of Overview/Detailed/Debug plotting profiles.
The default remains `full`. Use a fresh directory for summary/selected exports;
protected `.keep` archives cannot be overwritten by any export profile.

```bash
# Native reports + physical restart + Overview HTML, without native CSV files.
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml \
  --duration 24h --export-profile summary --plots overview --output scratch/overview

# Summary plus selected native buffer temperature, with independent Detailed plots.
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml \
  --duration 24h --export-profile selected --export-component buffer \
  --export-channel mean_temperature_k --plots detailed --output scratch/selected

# Endpoint-only CSV reduction reuses P2; native interval/power channels are refused.
uv run --locked --extra tes-1d enersyslab simulate \
  projects/schloss_tempelhof/scenarios/solar_70_c5c.yaml \
  --duration 24h --export-profile selected --export-component buffer \
  --export-channel mean_temperature_k --export-max-points 100 --output scratch/reduced
```

Configure defaults inside a modular scenario's `scenario` section (directly at
the root for the synthetic thermal-loop scenario):

```yaml
result_export:
  profile: selected
  components: [buffer]
  channels: [mean_temperature_k, stored_energy_j]
result_plots:
  profile: overview
  renderer: plotly
  components: [buffer, collectors]
  max_points: 500
```

CLI `--export-profile`, repeatable `--export-component`, `--export-group`,
`--export-channel` and `--export-max-points` override their configured fields.
Selectors intersect across dimensions. Channels use SI identities and may be
qualified (`buffer.mean_temperature_k`); export channel references also accept
portable quantity suffixes. A selected profile requires a nonempty selection.
Changing the CLI profile to full/summary clears a configured reduction budget
unless explicitly supplied. `--plots` overrides the plot profile;
`--plot-renderer` overrides its renderer and preserves other configured plot
options. Choosing a renderer alone requires an existing plot request.

Summary contains energy/calendar/thermal reports, convergence/work information,
manifest/configuration and `restart_state.yaml`; it has no detailed CSV traces.
Selected adds the requested channels. Full keeps native CSV and raw accepted
interval history. Reduced CSV is restricted to continuous/discrete endpoint
states; it records original accepted dt, native extrema, event/gap-preserving
selection and budget overflow. It cannot supply interval accounting, native
resolution or unsaved channels. `plot --full-resolution` therefore fails clearly
for a reduced archive. Missing explicitly requested components/channels also fail
with an availability error. Summary plots must be requested during simulation;
subsequent plotting needs a selected or full archive. Physical restart restores
only the existing supported physical state, independently of time-series export.

Python consumers can use `runtime.result_bundle.source()` after a common modular
run, or request independent `components`, `groups`, `channels` from that source.
Both renderers consume the same native source through P1/P2. No native CSV is
needed. The source boundary also supports a future separately sampled animation
consumer; existing animation layout/sampling/export remain unchanged.

Saved plotting projects components and CSV columns before P1/P2 preparation and
keeps one component at a time when native reports are saved. Native legacy
channel selections and the `storage_temperatures` group also use projection.
Unfiltered legacy diagnostic reconstruction may still load the full archive.
Narrow noncumulative windows use 16,384-row blocks, retain native neighbours and
scan full selected channels for extrema/grid validation. Cumulative channels use
the complete selected component grid to preserve energy-derived rates and
coverage baselines. Reports always retain their original native scope.

Profiles/direct plots cover common modular assemblies, bounded modular reference
entries and the synthetic thermal-loop runtime. Historical nonmodular weather/
routing runtimes retain full export and reject the new reduced/direct requests
explicitly. They are retained reference implementations, not a second result
pipeline to extend here. See [resource limits and measurements](performance.md#shared-result-processing-p3).
