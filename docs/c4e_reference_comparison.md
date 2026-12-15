# C4e: offline external reference comparison

## Scope and usage

The comparison operates on saved results. It imports no physical model, PathSim
or TES-1D runtime, runs no simulation and changes no physical/numerical settings.
The C3 acceptance data and historical report script remain unchanged.

```bash
uv run --locked enersyslab compare-reference results/solar_70_reference \
  --reference projects/schloss_tempelhof/reference_data/solites_solar_70.yaml
```

Optional `--mapping mapping.yaml` overrides the adjacent
`<reference_stem>_mapping.yaml` adapter. `--output DIRECTORY` overrides the default
`RUN/reference_comparison/`. Outputs are:

- A compact annual terminal table, including unavailable requested metrics.
- `comparison.md`: annual metrics, temperature observations, boundary notes,
  reference provenance and SHA-256 hashes of reference, mapping and saved JSON/CSV
  inputs. Hashing also streams; original result files are never rewritten.
- `comparison.csv`: annual and twelve monthly rows per metric, with explicit SI
  metric identifiers, display units, reference/simulation values, signed absolute
  deviation (`simulation - reference`), relative deviation in percent and
  percentage-point difference for percentage metrics. Empty values mean unavailable.
- `monthly.html`: standalone interactive Plotly grouped bars, with reading-error
  bars for digitized reference energies. No server/CDN connection is needed.

CSV contains boundary/availability notes on every row. Relative deviations against
zero reference values are undefined, including zero/zero. No pass/fail thresholds
or calibration are implied by this descriptive comparison.

## Separation and interfaces

`enersyslab.reference_comparison.load_comparison(run, reference, mapping=None)`
returns comparison rows, explanatory warnings, the reference document, the saved
calendar report and the selected mapping path. `compare_reference` writes the
artifacts and returns the terminal table. Both are offline result consumers.

The general vocabulary covers requested/delivered/unmet heat, collector heat
before pipes, heat after pipes, actual solar/pellet network heat, boiler generation
and fuel energy, separate/combined losses, water inventory changes, gross specific
yield, demand coverage and delivered-heat share. Additional mapped scalar metrics
can describe individual stores and temperature landmarks.

The project adapter lives beside the Solites reference, outside the simulation
kernel. Its component IDs and hydraulic interpretation describe existing **C3
common-field routed exports**, not every installation with a similarly named file.
For another topology, provide a reviewed adapter with `--mapping`.

Existing `results.read_result_json` performs saved-document unit normalization.
The result API adds `results.iter_trace(path, channels=None)`: a lazy row iterator
using the existing unit table, accepting legacy SI and portable °C/kW/kWh column
names and returning selected SI columns. No existing streaming trace reader was
present on the C3 base. Existing full-array readers are unchanged.

## Mapping contract, version 1

A mapping declares `schema_version: 1`, optional `calendar_report` (default
`calendar_energy_report.json`), `collector_layout` (`combined` or `separate`),
optional actual simulation `gross_collector_area_m2`, and `metrics`:

```yaml
schema_version: 1
collector_layout: separate
# Actual simulated gross area, never inferred from the reference/aperture area.
gross_collector_area_m2: 1000
metrics:
  collector_existing_mwh:
    report_key: field_a_mwh
    boundary: Actual field A heat before its connection pipe.
  collector_new_mwh:
    report_key: field_b_mwh
    boundary: Actual field B heat before its connection pipe.
  collector_field_yield_mwh:
    sum: {collector_existing_mwh: 1, collector_new_mwh: 1}
  solar_heat_to_network_mwh:
    boundary: Origin-resolved actual network delivery after storage.
    source_attribution: Explicit solar-origin delivery ledger includes traced initial inventory.
    traces:
      - file: origin.csv
        channel: solar_network_energy_j
  ptes_inventory_change_mwh:
    label: PTES water inventory change
    traces:
      - {file: store.csv, channel: stored_energy_j, kind: inventory}
```

`report_key` addresses a scalar inside each saved annual/month record. A `traces`
list adds explicit channels, with optional signed `factor` per source. Its kinds
are `cumulative` (default, J), `inventory` (J, signed change), `interval_mean` (W,
actual accepted interval mean), and `observation`. Channels use SI names even
when their CSV representation is kWh/kW/°C. Energy results use MWh.

Calendar values take precedence when `report_key` is provided. Missing values can
fall back to mapped traces. Otherwise missing files, columns or operands produce
unavailable results; a missing optional store is not silently assigned zero loss.
`sum` combines mapped metrics with signed factors, in dependency order; cycles
are rejected. Sums must describe compatible quantities and physical boundaries.
`boundary` describes each scope. Setting `reference_boundary_compatible: false`
keeps both values but suppresses deviations. This is appropriate for known
incompatible boundaries rather than a tolerance adjustment.

`source_attribution` is a written engineering assertion about an explicit origin
ledger or an auditable source-specific balance. It is required for solar/pellet
network delivery, solar inventory change and solar net yield. Merely providing a
counter called solar does not establish its physical provenance. Ratios inherit
the availability of actual solar network heat. This adapter does not invent a
source tracer retrospectively.

For observations, `unit` is `°C`, `MWh` (water inventory endpoints), `h` (threshold
duration), or the actual observation unit. Supported `stat` values are `start`,
`end`, `min`, `max`, `time_mean` (trapezoidal native state observations),
`interval_time_mean` (duration-weighted actual interval observations),
`hours_below` and `hours_above` (right-hand interval claim, with `threshold` in
output units). A dotted `reference_path`, such as
`temperatures.ptes.top_start_deg_c`, compares only that annual landmark.
Observations do not synthesize monthly temperature series. The stored
`mean_temperature_k` is already volume weighted spatially; arithmetic layer
averaging is not substituted.

## Physical and calendar limits

- Before-pipe collector yield, after-pipe solar admission, actual solar network
  heat and solar-origin inventory change are separate metrics.
- Boiler generation can precede pellet-origin network delivery by months. It is
  never subtracted from delivered heat to label a buffer discharge as solar.
  The C3 `routing_pellet_mwh` ledger is actual downstream network heat for that
  specific contract. Review/replace it when boilers charge stores in C4f.
- C3 exports have no origin tracer for initial water inventory. Their
  `non_boiler_network_heat_mwh` remains a separately labelled untraced proxy.
  Actual solar coverage, solar inventory change and solar net yield therefore
  remain unavailable in the supplied adapter. A source-resolved adapter may
  provide net yield as collector heat minus explicitly allocated solar losses,
  **before** solar inventory change. This diagnostic is not settled coverage.
- The reference describes an external proposed-system simulation, with monthly
  bars from year five. Saved runs can start from a different inventory. No warmup,
  storage-content correction or claim of matching hydraulic configurations is made.
- Reference annual values and digitized monthly bars are independent. The
  stated 2 MWh reading uncertainty per segment is not a statistical confidence
  interval or permission to rescale bars. Annual comparisons use the annual table.
- Common fields provide only total collector comparison. Separate fields require
  actual separate signals; area-based synthetic splitting is never performed.
  The reference's 302 kWh/m² is *network* solar heat per gross area, not gross
  collector yield. The latter reference is derived as 1367 MWh / 3020 m².
  Simulation gross area must be independently supplied: C3's aperture area alone
  cannot establish it.
- PTES losses use the water boundary, including water-to-soil heat. They differ
  from far-field soil loss. Combined losses include PTES, buffer and the solar
  pipe pair; the external connection scope is not fully specified. Inventories
  exclude soil; positive changes mean increasing stored energy.
- Temperature landmarks are graphical estimates, not full reference curves or
  exact operating limits. The C3 adapter's middle observation uses central layers
  4 and 5 of its ten-layer PTES. Threshold hours use accepted interval mean
  deficits, not reconstructed subinterval threshold crossings.
- Calendar aggregation uses the existing fixed non-leap 365-day convention and
  saved source offset (calendar report, otherwise manifest). Only a full unshifted
  year supports annual deviations. Only fully covered months support monthly
  deviations. Partial saved totals remain visible and clearly labelled.
- Cumulative energies/inventories are differenced, not integrated again.
  Linear splitting of a boundary-crossing accepted interval matches the existing
  calendar-report convention. Interval-mean power is multiplied by its actual
  accepted duration. Traces must have initial time/dt zero, finite increasing
  times and consistent durations; mapped traces/report must cover the same window.

## Validation and cost

Twenty focused tests cover exact annual/monthly balances, boundary incompatibility,
missing options, zero references, percentage points, shared/separate fields,
signed inventories and irregular calendar crossings, source-resolved delayed
pellet-buffer discharge, portable units, offsets, native temperature endpoints,
threshold hours, lazy selected-column reading, one pass per file, calendar
preference, artifacts/provenance and preservation of original inputs.

A saved C3h.3 engineering year (`/tmp/c3h3-final/engineering`, 105120 accepted
300 s intervals) was compared without rerunning it. Its PTES CSV is about 279 MiB;
all CSVs total about 376 MiB. A single unprofiled `/usr/bin/time -v` measurement
of the CLI, including imports, selected trace aggregation, hashing and all output,
took **6.46 s** with **96348 KiB maximum RSS**. This is an indicative local
end-to-end measurement, not a cross-host performance guarantee. Calendar-only
metrics avoid loading traces; remaining mapped channels share one streaming
aggregation pass per file. Hashing is an additional bounded-memory sequential
read. Runtime integration, solver work and transactional semantics are unaffected.
No annual simulation or new numerical benchmark matrix was run.

Validation: `uv run --locked ruff check .`,
`uv run --locked ruff format --check .`, and `uv run --locked pytest`
(1416 passed, 14 existing plot-budget/layout warnings). The worktree reuses the
existing ignored local weather/solar files for legacy integration tests; these
files are not included in the change. The synthetic thermal-loop YAML validates.
The 20 new comparison tests need no external weather data.

For C4f, review the project mapping against the final topology and exported
channel semantics, provide actual gross collector area, confirm the external
connection-loss boundary and add origin-resolved solar/pellet delivery and solar
inventory signals where available. Do not copy the C3 hydraulic assertions to a
boiler-buffer layout without reviewing the source balance.


## C4f adapter boundary guard

A mapping can declare `incompatible_report_keys`, a list of calendar-report
channels whose presence invalidates its physical assertions. The C3 adapter
rejects `routing_pellet_charge_mwh`, including zero-valued records: this channel
identifies the changed boiler-buffer contract, not an energy threshold. Use the
explicit [C4f adapter](../projects/schloss_tempelhof/reference_data/solites_solar_70_c4f_mapping.yaml)
for that topology. Its pooled source-allocation assumption and physical restart
limits are documented in [C4f integration](c4f_system_integration.md).
