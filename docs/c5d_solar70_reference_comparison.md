# C5d: consolidated Solar-70 reference comparison

**Result:** year 3 meets all proposed water/soil/coverage convergence criteria.
Solar demand coverage is **72.995%**, **+2.295 percentage points** versus Solites;
collector heat is **1452.140 MWh** (+6.23%). Annual heat quantity is covered,
while supply-temperature shortfalls and summer stratification differences remain.

## Scope and reproducibility

This experiment combines the reviewed C5b offline Perez irradiation with the
C5c capped solar charging strategy. It does not calibrate the plant against
Solites. The maintained entry is
[`solar_70_c5.yaml`](../projects/schloss_tempelhof/scenarios/solar_70_c5.yaml),
using `plants/solar_70_c5c.yaml` and `controls/solar_70_c5c.yaml`.
The C5c-only entry remains an isolated forcing/strategy regression; C3 and C4
are unchanged. Source revision: `6b3175c3c56cdb0af791b370d608be41caf26f18`,
integration branch `main`; the C5d integration commit follows this source revision.

The initial archive is `results/solar_70_reference/year-2`. Its normalized plant
and controls equal the current C4 reference in full. Its name alone does not
establish convergence or prove the number of preceding annual integrations.
The archived water profile (ten cells), full soil profile (10 × 10 cells), and
mixed-buffer temperature are imported with `load_modular(initial_state_from=…)`.
The storage geometry, heat capacities, soil network, and physical state layout
are identical in C4 and C5. No state projection, inventory correction, or
artificial ground initialization is used. Physical boiler state is reset under
the existing restart contract, rather than pretending to restore it.

At every year boundary, time and forcing return to January 1 of the same
365-day TRY. Solar routing latches, pellet cascade memory, minimum-time ages,
boiler mode/startup progress, starts/running counters, integration state,
energy ledgers and pooled origin labels reset. Both boilers start off; their
off timers initially satisfy the configured 600 s minimum. Water/soil/buffer
physical temperatures persist. Consequently, this is a physical annual restart,
not seamless controller continuation. A January startup transient remains part
of each year's measured result. The primary plant-assigned source fraction
does not depend on reset pooled labels.

Reproduction from the repository root, using the existing locked environment
with TES-1D installed:

```sh
export UV_CACHE_DIR=/tmp/uv-cache
export MPLCONFIGDIR=/tmp/c5d-mpl
# --no-sync reuses the already installed locked dependencies; a fresh checkout
# should first use uv sync --locked --extra tes-1d.
uv run --locked --no-sync enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
uv run --locked --no-sync enersyslab validate projects/schloss_tempelhof/scenarios/solar_70_c5.yaml
uv run --locked --no-sync python scripts/manage_results.py
uv run --locked --no-sync python scripts/compare_c5d.py \
  --output results/solar_70_c5/reference \
  --initial-state-from results/solar_70_reference/year-2/restart_state.yaml
```

The output must be new; the driver refuses an existing root. It runs at most
five full years and stops earlier only when all four proposed criteria pass.
`spinup.json` records water/soil energy drift, maximum cell-temperature changes,
coverage and its year-to-year change, collector/pellet heat, storage loss,
integration/export durations and native archive sizes. Per-year
`measurement.json` also retains all available deterministic work counters,
resolved numerical settings, physical gates and signed/absolute coupling errors.
No existing archive is overwritten or deleted. `.keep` protects the new root.
There is no existing reduced export mode in `export_routed`; all native accepted
rows remain in each archive. Intermediate years generate no replay or plot.
Only the last complete year is used for the detailed comparison.

## Resolved physics, forcing and numerical settings

The common collector is 3020 m² **gross**. Its C4 coefficients remain
eta0 = 0.745, a1 = 2.067 W/(m² K), a2 = 0.009 W/(m² K²), tabular beam IAM,
and diffuse IAM = 0.93. Both 400 m solar pipes retain 0.3 W/(m K).
PTES geometry/layers/losses, 15 m³ buffer, pellet-only buffer charging, both
250/75 kW boilers, 90% efficiency, 600 s startup, 5 kWh startup fuel, load,
network return curve, 60 °C supply requirement, pump limits and hydraulic
connections remain C4. The only plant-design difference is solar pump capacity.

Solar charging requires 2 K above the committed upper layer plus an additional
1 K for startup, with the minimum request capped at 90 °C. Flow bounds and pump
capacity are 1–30 kg/s. Collector outlet, PTES inlet and PTES water limits are
all 90 °C. The cap is a minimum-temperature request; it does not force the
actual inlet to equal that request. Positive pipe losses make a 90 °C delivered
request unreachable with a 90 °C collector outlet limit. No limits are raised.

The actual source is
`data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr/c5b/perez.csv`:
SHA-256 `8a331ed9a542a52c6528c1ab5ea5e0127f01dd7aa4e2cd09b11c0009704fe343`.
Its metadata declares SPA/Perez `allsitescomposite1990`, twelve quadrature
samples/hour, south/30°, albedo 0.20, fixed MEZ, non-leap 2001 proxy,
extraterrestrial DNI cap and **no IAM**. The weather hash is
`edab4b0a03cc18ed07b946efebb897aba7f4c2ff76e2ec77116f58dc040b0626`;
the unchanged demand hash is
`530dbc12be737d3a0bc87fb2ae009a9443116d29102988ada7582a3ca89fbf7a`.
Hourly irradiation is held as interval-mean flux. The runtime collector applies
IAM once and multiplies by gross area once. Offline analysis calls that same
IAM function; it does not feed its effective irradiation back into simulation.
Beam-weighted hourly incidence and common diffuse IAM retain C5b's optical
approximations, including circumsolar diffuse treatment.

Engineering max step is 300 s with explicit PTES coupling, `1e-10 K`
closure/algebraic temperature tolerance, `1e-6 W` network tolerance,
`1e-13 kg/s` solar-flow tolerance, zero interface approximation budget,
PathSim abs/rel `1e-8`, and conservation `1e-3 J + 1e-8 × reference energy`.
These settings are exported per year. The known 300 s limitation for local
buffer temperature/switching accuracy remains; see C4g and C5c. No runtime,
solver or component physics is changed by C5d.

## Accounting and diagnostic definitions

The validated physical layout charges the PTES only from the solar field;
pellet surplus charges only the separate buffer. Primary useful solar heat is
**actual direct solar delivery + actual PTES-to-network delivery**, divided by
full demanded heat, including unmet demand. Solar charge is not delivery.
Pellet coverage analogously counts direct pellet plus buffer delivery, while
boiler generation includes buffer charging. This plant assignment includes
initial store heat; water/soil drift is therefore reported beside coverage.
The pooled-origin allocation remains a secondary diagnostic.

PTES water loss comprises heat to air and heat transferred to soil. Soil
inventory change and outer far-boundary release are separate; water-to-soil
transfer must not be added again to far release. Combined water-side storage
and solar-connection losses include PTES water loss, buffer loss and both solar
pipes. Solites' connection length convention, buffer inclusion and precise
outer boundary are unknown. Matching that numerical aggregate cannot prove
matching loss mechanisms.

Thermal and sink curtailment use accepted diagnostic powers >1e-6 W;
energy is power × actual accepted dt. Days are distinct fixed-MEZ calendar days
with at least one such interval. Failed admission is separately identified by
`temperature_unreachable`; low irradiation is not counted as stagnation.
The optional **potential-stagnation screen** requires POA ≥200 W/m²,
stopped solar circulation and `no_heat_sink`. A separate hot-store screen
requires top ≥85 °C, POA ≥200 W/m² and no PTES charge. These explicit screening
thresholds do not establish thermodynamically available useful heat. A hard
request conflict requires failed admission and target ≥90 °C; remaining cases
cannot be uniquely partitioned into weak irradiance versus pipe/flow limits
without counterfactual operating-point calculations. No fictitious lost energy
is assigned to a stopped pump. Actual boiling, vapor formation, pressure and
physical collector stagnation are outside this stationary model. The reported
50%-scenario ten-day sizing statement is not a verified Solar-70 requirement.

Monthly energy is the difference of native cumulative accepted exchanges at
month boundaries. Temperature minima/maxima include the bounding endpoints;
means are duration-weighted accepted endpoint observations; month-end values
are separately named. Solites provides monthly energy bars with approximately
2 MWh reading uncertainty per segment, and only approximate temperature
landmarks (start top/bottom 54/48 °C, peak 86/68 °C), **no monthly PTES
charge/discharge or temperature time series**. Such missing values remain
unavailable. The bar series and annual table are independent and are not scaled
to force closure. The load's Solites monthly normalization is a model input,
not independent validation.

The first invocation completed and exported year 1, then stopped on a driver
summary-key mismatch. After correcting that bookkeeping code, continuation used:

```sh
uv run --locked --no-sync python scripts/compare_c5d.py --resume \
  --output results/solar_70_c5/reference \
  --initial-state-from results/solar_70_reference/year-2/restart_state.yaml
```

Resume validates the saved normalized configuration against the requested
configuration before reusing a complete year. The initial comparison guard was
also corrected to normalize JSON lists and model tuples before comparison.
Neither correction changes physical integration; year 1 was not repeated.
The script does not resume a partially integrated year.

The C4 archive was evaluated without modifying it:

```sh
uv run --locked --no-sync enersyslab compare-reference \
  results/solar_70_reference/year-2 \
  --reference projects/schloss_tempelhof/reference_data/solites_solar_70.yaml \
  --mapping projects/schloss_tempelhof/reference_data/solites_solar_70_c4f_mapping.yaml \
  --output results/solar_70_c5/reference/c4-comparison
uv run --locked --no-sync enersyslab simulate \
  projects/schloss_tempelhof/scenarios/solar_70_c5.yaml \
  --duration 24h --output results/solar_70_c5/smoke
uv run --locked --no-sync ruff check .
uv run --locked --no-sync ruff format --check .
uv run --locked --no-sync pytest
```

The CLI smoke run uses configured initial temperatures, rather than the annual
C4 restart; all its balance checks pass. Ruff and format checks pass. The full
test suite passes **1573 tests** with 43 warnings: 14 plotting warnings and
29 pvlib/Pandas deprecation warnings. The final focused solar-strategy suite
also passes all **27 cases** (3.39 s); final Ruff/format and diff checks pass.
Full-suite duration was 263.14 s; tests overlapped
year 1. Its integration/export times therefore are not isolated performance
measurements. Subsequent timings also remain single-host observations.
No numerical hot path or runtime architecture changed, so no additional
performance matrix or repeated annual timing study was introduced.

## Convergence and retained result

| C5 year | Solar / demand % | Δ water MWh | Max water Δ K | Δ soil MWh | Max soil Δ K | Δ coverage pp |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 69.661 | 35.125052 | 5.880056 | 26.271095 | 5.838980 | — |
| 2 | 72.942 | 0.504200 | 0.074160 | 0.929503 | 0.129726 | 3.281138 |
| 3 | 72.995 | -0.056374 | 0.009379 | 0.009836 | 0.008582 | 0.053618 |

Year 3 passes all four proposed criteria: |Δ water| <1 MWh,
max |Δ water layer| <0.1 K, |Δ soil| <1 MWh, and year-to-year coverage change
<0.1 percentage points. The run stops after three years, below the five-year
ceiling. Both water and the modeled soil network are practically periodic by
these criteria. This is conditional on the specified annual controller reset,
not proof of continuous multi-year controller periodicity or physical validation.
The final buffer changes by −0.001621 MWh. From year 2 to 3, PTES water losses
change by −0.460 MWh, collector heat by −0.317 MWh and pellet generation by
−0.730 MWh. No inventory or balance was corrected.

The retained final archive is `results/solar_70_c5/reference/year-3`. Compact native
summaries, initial compatibility checks, source hashes and all three years of
work/gates are in [the evidence JSON](evidence/solar70_c5d_comparison.json).
The initial C4 restart SHA-256 is
`3253bfb7ad5e281dd2561a33bc8f294451678d3f43a2c17a2ee381eecd87c063`.
The source fingerprints taken before integration and the final analysis-script
fingerprints are kept separately because bookkeeping fixes followed year 1.

## Annual energy and Solites comparison

C4 below is the compatible saved `results/solar_70_reference/year-2` period,
re-evaluated with the same C4f mapping. Its small water drift does not establish
all four convergence criteria because preceding coverage/soil history is not
available in that archive. C4 and final C5 are therefore different annual
state trajectories. Solites' annual table remains authoritative; its monthly
bars refer to simulation year 5. All energy entries below are MWh unless the
unit states otherwise. A dash means no supported reference value.

| Metric | Unit | Solites | C4 saved | C5 year 3 | Δ C5−Solites | Relative Δ |
| --- | --- | --- | --- | --- | --- | --- |
| Heat demand | MWh | 1289.000 | 1289.000 | 1289.000 | 0.000 | 0.000 % |
| Delivered heat | MWh | — | 1288.994 | 1289.000 | — | — |
| Unmet heat | MWh | — | 0.006 | 0.000 | — | — |
| Solar / demand | % | 70.700 | 64.583 | 72.995 | 2.295 pp | — |
| Pellet / demand | % | 29.300 | 35.417 | 27.005 | -2.295 pp | — |
| Collector before pipes | MWh | 1367.000 | 1309.233 | 1452.140 | 85.140 | 6.228 % |
| Specific gross collector yield | kWh/m² | 452.649 | 433.521 | 480.841 | 28.192 | 6.228 % |
| Solar heat in network | MWh | 911.000 | 832.473 | 940.911 | 29.911 | 3.283 % |
| Pellet heat in network | MWh | 378.000 | 456.521 | 348.089 | -29.911 | -7.913 % |
| Storage and connection losses | MWh | 452.000 | 479.255 | 513.860 | 61.860 | 13.686 % |
| Combined storage inventory change | MWh | 4.000 | -0.019 | -0.058 | -4.058 | -101.450 % |
| Solar after pipes | MWh | — | 1288.208 | 1425.315 | — | — |
| supply_pipe_losses_mwh | MWh | — | 12.460 | 15.096 | — | — |
| return_pipe_losses_mwh | MWh | — | 8.566 | 11.729 | — | — |
| solar direct | MWh | — | 131.381 | 159.807 | — | — |
| ptes charge | MWh | — | 1156.827 | 1265.507 | — | — |
| ptes discharge | MWh | — | 701.092 | 781.103 | — | — |
| PTES losses | MWh | — | 455.737 | 484.460 | — | — |
| PTES water inventory change | MWh | — | -0.002 | -0.056 | — | — |
| pellet buffer charge | MWh | — | 9.534 | 12.314 | — | — |
| pellet buffer discharge | MWh | — | 7.058 | 9.742 | — | — |
| Buffer losses | MWh | — | 2.493 | 2.574 | — | — |
| Buffer water inventory change | MWh | — | -0.017 | -0.002 | — | — |
| Pellet heat generation | MWh | — | 458.997 | 350.661 | — | — |
| Pellet fuel energy | MWh | — | 510.849 | 390.479 | — | — |

The specific **gross collector** reference 452.649 kWh/m² is derived only from
the published 1367 MWh / 3020 m². It differs from the published 302 kWh/m²
**useful solar network** metric. C5 gives 480.841 and 311.560 kWh/m² respectively.
The 73.00% primary coverage is 2.295 percentage points above Solites' rounded
70.7%, and 8.413 points above the saved C4 period. Those comparisons do not
quantify separate C5b/C5c contributions.

C5 POA is **1316.455 kWh/m² a** (3975.695 MWh over the gross field),
after IAM **1215.720 kWh/m² a** (3671.473 MWh over the field).
Actual collector heat divided by gross POA energy gives **36.525%** annual
thermal utilization (39.552% relative to IAM-effective irradiation).
These irradiation/utilization metrics have no supported Solites counterpart.

PTES water loss **484.460 MWh** separates into **241.134 MWh to air** and
**243.326 MWh to soil**. Soil retains **0.009836 MWh** and releases
**243.316 MWh** at its far boundary. Thus actual PTES outer-boundary release is
484.450 MWh; subtracting soil accumulation does not alter the water-side balance.
The annual comparison's 513.860 MWh aggregate additionally includes both solar
pipes and 2.574 MWh pellet-buffer loss. The precise corresponding Solites
boundary is unknown. Its +13.686% discrepancy is a descriptive aggregate,
not proof that the PTES loss coefficients are wrong.

The physical solar-only boundary closes directly:
1452.140 collector −26.826 pipes −484.460 PTES water loss
−(−0.056374 PTES water inventory change) = **940.911 MWh useful solar**.
The buffer belongs to pellet accounting and must not be subtracted again from
solar heat. Actual PTES charging equals solar charging in every year; pellet
charging is entirely the buffer branch (12.314 MWh in year 3). The primary
source-assignment prerequisite is satisfied by both topology and accepted flows.
The retained `measurement.json` runtime `energies_j.solar_network` key contains
pooled-origin diagnostics; use the explicit direct+PTES numerator or exported
plant-assigned `routing_summary.json`/C4f comparison for the primary fraction.
No pooled unknown delivery is added to the already complete primary assignment.

## Monthly energy, storage trajectory and reference limits

| Month | Collector Solites MWh | C4 MWh | C5 MWh | Δ MWh | Δ % |
| --- | --- | --- | --- | --- | --- |
| 1 | 42 | 36.731 | 43.554 | 1.554 | 3.699 |
| 2 | 54 | 36.340 | 43.136 | -10.864 | -20.118 |
| 3 | 154 | 144.114 | 160.247 | 6.247 | 4.057 |
| 4 | 178 | 167.796 | 184.275 | 6.275 | 3.525 |
| 5 | 247 | 240.935 | 259.289 | 12.289 | 4.975 |
| 6 | 212 | 200.368 | 213.127 | 1.127 | 0.532 |
| 7 | 144 | 166.849 | 186.773 | 42.773 | 29.704 |
| 8 | 102 | 111.855 | 141.524 | 39.524 | 38.749 |
| 9 | 114 | 106.181 | 96.005 | -17.995 | -15.785 |
| 10 | 66 | 53.266 | 66.790 | 0.790 | 1.197 |
| 11 | 33 | 25.873 | 34.775 | 1.775 | 5.378 |
| 12 | 23 | 18.924 | 22.645 | -0.355 | -1.542 |

The next table compares demand and pellet generation against the digitized bars;
Solites pellet bar accounting has no independently documented buffer split.
PTES charge/discharge and water-side losses have no separate Solites series.

| Month | Demand Solites / C5 MWh | Pellet Solites / C5 MWh | PTES charge MWh | PTES discharge MWh | PTES water loss MWh |
| --- | --- | --- | --- | --- | --- |
| 1 | 183 / 183.142 | 147 / 110.137 | 26.437 | 57.098 | 13.220 |
| 2 | 171 / 171.133 | 144 / 146.840 | 29.060 | 11.147 | 17.301 |
| 3 | 145 / 145.113 | 56 / 66.963 | 132.882 | 53.645 | 27.156 |
| 4 | 107 / 107.083 | 12 / 18.888 | 163.885 | 70.522 | 34.321 |
| 5 | 75 / 75.058 | 0 / 0.081 | 235.446 | 54.902 | 54.618 |
| 6 | 39 / 39.030 | 0 / 0.000 | 197.171 | 27.051 | 62.879 |
| 7 | 32 / 32.025 | 0 / 0.000 | 174.219 | 23.348 | 70.888 |
| 8 | 32 / 32.025 | 0 / 0.000 | 136.711 | 30.268 | 70.934 |
| 9 | 74 / 74.057 | 0 / 0.000 | 78.372 | 59.373 | 55.850 |
| 10 | 105 / 105.082 | 0 / 0.000 | 53.914 | 93.927 | 42.070 |
| 11 | 148 / 148.115 | 0 / 0.000 | 22.961 | 137.320 | 23.179 |
| 12 | 177 / 177.137 | 23 / 7.752 | 14.450 | 162.503 | 12.044 |

For the available total-loss and inventory-change bars, the C4f comparison
also retains monthly Solites/model values in `comparison.csv` and `monthly.html`.
They use the annual table's combined water-storage/solar-pipe boundary, with the
same external-boundary qualification; they are not isolated PTES loss values.

| Month | PTES top end °C | Bottom end °C | Mean end °C | Mean temperature average °C | Inventory end MWh | Δ water MWh |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 48.452 | 45.840 | 47.520 | 48.995 | 579.345 | -43.880 |
| 2 | 48.906 | 46.027 | 47.570 | 47.566 | 579.957 | 0.611 |
| 3 | 57.174 | 47.673 | 51.842 | 49.534 | 632.037 | 52.081 |
| 4 | 60.587 | 51.123 | 56.685 | 53.421 | 691.080 | 59.043 |
| 5 | 70.219 | 60.840 | 67.014 | 62.013 | 817.006 | 125.926 |
| 6 | 78.963 | 70.756 | 75.810 | 71.176 | 924.249 | 107.242 |
| 7 | 85.109 | 77.678 | 82.370 | 79.050 | 1004.231 | 79.983 |
| 8 | 86.988 | 81.314 | 85.283 | 84.318 | 1039.740 | 35.509 |
| 9 | 83.653 | 68.607 | 82.260 | 83.553 | 1002.889 | -36.851 |
| 10 | 79.185 | 53.319 | 75.528 | 79.369 | 920.807 | -82.083 |
| 11 | 71.856 | 48.300 | 64.246 | 70.800 | 783.268 | -137.539 |
| 12 | 55.506 | 46.843 | 51.114 | 57.924 | 623.170 | -160.098 |

October–March collector heat sums to **371.146 MWh** versus **372 MWh** from
the Solites bars (−0.23%). That close aggregate conceals February −20.1%,
January +3.7% and March +4.1%. Spring March–May is +24.811 MWh, while autumn
September–November is −15.429 MWh. The largest positive departures are July
+42.773 MWh (+29.7%) and August +39.524 MWh (+38.7%); September is −17.995 MWh
(−15.8%). These exceed the approximate 2 MWh/segment reading uncertainty.
The annual +6.23% collector difference therefore does not imply matching
seasonal timing. The reference winter-half sum is an independent sum of bars,
not an annual-table decomposition.

Maximum PTES top is **87.560 °C**, versus approximate Solites 86 °C;
maximum bottom is **82.124 °C**, versus about 68 °C. These are independent
extrema, not temperatures necessarily reached at the same instant. The large
bottom discrepancy is more significant than graphical reading precision can
plausibly explain, without identifying its cause. Top minimum is 47.784 °C,
bottom minimum 45.682 °C. Mean water temperature reaches 85.369 °C.
The top peaks at day 232.708 (August 21); water inventory peaks at day 242.667
(August 31). Inventory minimum occurs at day 35.469 (February 5).
There is no unique physically defined “empty” threshold for this stratified
water model. The deepest seasonal inventory depletion occurs in early February;
substantial seasonal discharge continues October–December. No Solites peak date
or full temperature series is available to compare timing quantitatively.

Year-start top/bottom are 55.515/46.843 °C, versus graphical Solites 54/48 °C.
Top-minus-bottom spans 1.873–26.643 K, duration-weighted mean 10.911 K.
PTES entry-minus-committed-top during charging spans 2.000–15.216 K,
mean 3.684 K. Thus actual charging frequently exceeds the minimum requested
lift. The maximum state remains below the 90 °C physical limit in every cell.

## Solar operation and potential stagnation conditions

| Metric | Unit | C5 year 3 |
| --- | --- | --- |
| Maximum flow | kg/s | 30 |
| Operating mean flow | kg/s | 13.159 |
| Operating p95 / p99 flow | kg/s | 30.000 / 30.000 |
| Pump operating hours | h | 2007.000 |
| Pump starts | count | 329 |
| Hours at maximum flow | h | 245.417 |
| Maximum actual collector outlet | °C | 90.000 |
| Maximum actual PTES entry | °C | 89.923 |
| Maximum top PTES layer | °C | 87.560 |

| Diagnostic | Hours | Calendar days | Energy MWh |
| --- | --- | --- | --- |
| Thermal curtailment | 90.917 | 27 | 23.341 |
| Sink-limited curtailment | 165.417 | 76 | 14.419 |
| No heat sink flag, complete refusal | 0.000 | 0 | — |
| Failed temperature admission | 2545.000 | 365 | — |
| Failed admission with POA ≥200 W/m² | 182.083 | 106 | — |
| Target capped at 90 °C | 79.417 | 10 | — |
| Failed admission with 90 °C target | 38.500 | 9 | — |
| Top ≥85 °C, POA ≥200, no charge | 163.333 | 45 | — |
| Strong irradiation, stopped, no heat sink | 0.000 | 0 | — |
| Strong irradiation with modeled rejected power | 166.833 | 79 | — |

Total modeled active curtailment is **37.760 MWh**: 23.341 MWh thermal plus
14.419 MWh limited acceptance. Calendar-day counts overlap and must not be added.
The strong-irradiation excess-power screen requires POA ≥200 W/m² and either
curtailment power >1e-6 W; it identifies 79 days needing idealized rejection of
some available power. Its 166.833 h are screening intervals, not downtime.
The completely refused-sink flag is zero because positive network demand remains
throughout this scenario; its implementation requires zero demand as well as
no permitted storage sink. Hence zero days under the narrow stopped/no-sink
screen **does not demonstrate absence of potential stagnation conditions**.
Partial sink limitation and incompatible temperature requirements remain visible.
The hot-store/no-charge screen spans July 31–September 25; its longest
continuous episode is 11 h from August 7, 07:00 MEZ. The 90 °C failed-target
screen spans August 4–31; its longest episode is 14 h from August 22, 05:00 MEZ.
These are accepted-interval diagnostic windows in the 2001 proxy calendar,
not real plant outage dates.

Of 2545 h failed admission, 2362.917 h have POA <200 W/m². These predominantly
low-irradiance intervals are not stagnation events. The 38.5 h with a 90 °C
minimum request have a necessary conflict with the collector limit and positive
supply-pipe loss. Other failed intervals cannot be uniquely attributed to
irradiance versus flow/pipe constraints from these saved flags alone.
The target cap activates already for startup near top=87 °C, because
2 K charge lift +1 K startup lift reaches 90 °C. It need not imply a 90 °C
water layer. This explains capped-target hours despite a top maximum <88 °C.

Thirty kg/s is sufficient to realize the modeled scenario and provide all annual
heat, but **it is not a nonbinding field-flow limit**: p95/p99 equal the maximum,
and 245.417 h operate there (12.23% of pump hours). The retained rejected thermal
energy also shows that this capacity does not absorb all unconstrained model
power. These signals alone do not quantify recoverable heat from a larger pump:
limited sinks, pipe-aware charging temperature and collector limits may remain.
No hydraulic/electrical pump sizing or parameter adjustment was performed.
During operation, the mean flow rises across POA bins <200 / 200–400 /
400–600 / ≥600 W/m² from **1.497 / 3.439 / 10.727 / 23.378 kg/s**.
Corresponding mean actual PTES entry temperatures during charging are
**55.190 / 72.978 / 74.445 / 75.080 °C**. These conditional, duration-weighted
statistics describe the joint irradiance/state/control trajectory; they are
not a causal pump-characteristic fit. The charging-only relation is retained
in `flow.html`; thinned display points do not replace native weighted statistics.
There is no defensible count of **physical stagnation days** in this model,
and no ten-day outage or artificial yield reduction was imposed.

## Supply, conservation and numerical work

Year-3 unmet demand is 4.73e-10 kWh (3.67e-14% of demand), numerical roundoff;
there are **zero hours** with unmet power >1e-6 W. All 1289 MWh are delivered.
The 73.00% fraction is therefore not materially inflated by a supply deficit.
Temperature quality is separate: **7.833 h** remain below the 60 °C requirement,
with maximum deficit **12.180 K**, despite energetically covered heat.
Network return spans **35.722–52.000 °C**, mean **48.984 °C**; individual
startup returns fall below the configured steady reference-return curve.
Maximum network flow is **6.889 kg/s**, with **0 h** at the 8 kg/s pump limit.
The two boilers start **161 / 10** times and run **2191.167 / 355.000 h**.
Their actual water heat is **323.706 / 26.956 MWh**, fuel energy
**360.478 / 30.001 MWh**. Boiler generation is distinct from pellet network heat.

All eleven available water-system, fuel-system, demand, boiler-fuel, storage,
port/circuit and ground gates pass in all three years. Year 3's largest absolute
balance residual is **1.178 J**; the ground residual is **−0.002808 J**.
Signed coupling discrepancy is **−0.226962 J**, cumulatively absolute
**0.256485 J**, sum of circuitwise absolute discrepancies **0.247183 J**.
These are retained independently without correction. Each accepted step is
300 s; no PathSim interval is rejected. Local solver/active-set retries are
reported separately and must not be confused with accepted energy or solver
interval rejection. Conservation is not evidence of physical or temporal truth.

| Year | Integration s | Export s | Intervals | Residuals | Routing evaluations | Solar evaluations | Local retries | Archive MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 347.257 | 54.902 | 105120 | 220852 | 208862 | 2941655 | 44 | 415.741 |
| 2 | 208.439 | 32.043 | 105120 | 219691 | 212487 | 2886760 | 29 | 416.674 |
| 3 | 186.287 | 33.149 | 105120 | 219401 | 212245 | 2877873 | 19 | 416.695 |

Every year has 105120 PTES copies/advances/internal substeps and 105120
analytical buffer advances with zero buffer copies. Final-year Newton updates /
Jacobian evaluations are 2305 / 2324. All available remaining work counters and
resolved numerical settings are in the evidence. Timing differences between
years include different states/operating trajectories and host load; the first
also overlapped tests. They do not establish an implementation speedup/regression.

Native annual exports total about **1.220 GiB**; the complete new retained root
including analytical HTML is about **1.24 GiB**. Together with the existing
2.282 GiB protected `results/` archive, retained results stay below the default
5 GiB budget; no exception is needed. Native traces and restarts remain complete.
No existing result or generated simulation file was deleted, overwritten or
committed. Generated HTML/CSV and large archives stay outside Git.

## Assessment and next evidence needs

The consolidated scenario reaches practically periodic water **and modeled soil**
with 72.995% plant-assigned solar coverage after three C5 years. It is close to
Solites in annual useful solar heat (+3.28%), but annual collector output is
+6.23%, total loss accounting +13.69%, and monthly summer yield/bottom storage
temperature differ substantially. Thus agreement in coverage does not validate
seasonal stratification or the underlying loss/irradiation model.

**Demonstrated mechanisms:** accepted collector/pipe/store exchanges explain the
C5 annual solar balance; water/soil drift is negligible by the chosen criteria.
The maximum solar flow binds; idealized power curtailment and a capped-temperature
startup conflict occur. Heat quantity is fully supplied while temperature
shortfalls remain. Monthly demand agreement is imposed by input normalization.
No conservation error or missing annual heat is needed to explain these results.

**Plausible hypotheses, not quantified causes:** Perez/DNI and hourly IAM
approximations can affect seasonal collector opportunity; the changed solar
operating point changes return temperatures and collector efficiency. Different
collector field composition (Solites 220+2800 m² versus one equivalent field),
hydraulic priorities, flow/lift strategy, PTES geometry and layer-volume mapping,
loss boundaries and soil modeling can affect lower-layer warming, losses and
pellet displacement. The existing outputs do not isolate any one of these as
the cause of the 14 K bottom-peak difference.

**Currently unidentifiable:** exact Solites hydraulic routing, pipe-length
convention, buffer loss inclusion, controller/pump curves, layer-wise state and
continuous temperature history, detailed optical parameters, and real stagnation
behavior. The unprovided 17.04.2025 50%-scenario statement supplies no validated
70%-scenario stagnation acceptance limit. The available Solites reference is a
proposed-system simulation, not measurements.

The most useful next work is to obtain Solites' layer/time-series and explicit
loss/hydraulic/control boundaries, then compare a few matching seasonal windows.
A separate bounded factorial comparison (C4 forcing/strategy, Perez only,
strategy only, combined) from identical water/soil initial states could isolate
interactions before further annual work. A few saved hot intervals could test
whether more flow could recover heat within actual hydraulic/pump constraints;
this requires a separate physical design question, not fitting the 70.7% target.
For control development, investigate reserve/staging temperature shortfalls with
75 s and a matched finer check, retaining C4's known 300 s local-buffer limitation.
No current evidence justifies changing collector coefficients, storage losses,
load, operating strategy or adding stagnation physics in this task.

A common C5 trajectory **cannot uniquely attribute numerical changes to C5b
versus C5c**. Nor does the C4/C5 table isolate those effects from annual state
trajectories. No counterfactual calibration or automatic optimization was used.

The final analytical outputs can be reproduced without another simulation:

```sh
uv run --locked --no-sync python scripts/analyze_c5d.py   results/solar_70_c5/reference/year-3   --evidence docs/evidence/solar70_c5d_comparison.json
```

This produces `results/solar_70_c5/reference/analysis.json`, `operation.html` (monthly
energies, means/extrema/endpoints and inventory), and `flow.html`. The existing
C4f comparison additionally produces `year-3/reference_comparison/comparison.csv`,
`comparison.md` and `monthly.html`, including supported monthly reference bars.
The annual driver calls the same `compare_reference` implementation as the CLI.

## Local archive relocation

After the simulation and analysis, all reference and smoke-run files were moved
into the main checkout under `results/solar_70_c5/`. SHA-256 verification of
every file before and after the move confirmed byte-identical native archives.
The root `.keep` protects both reference and smoke outputs. Original paths inside
saved manifests, provenance and spin-up records remain historical execution
metadata; no native archive was rewritten. `results/solar_70_c5/reference` is
the current location of the original `/tmp/c5d-reference`, and
`results/solar_70_c5/smoke` replaces `/tmp/c5d-cli-smoke`.
Reproduction commands above use the current layout; choose a fresh output
directory for another simulation, since retained archives must not be overwritten.

## Thermal diagnostic extension

The shared diagnostic implementation observes accepted states and exchanges only.
It changes neither physical models nor hydraulic/control decisions. The new
storage-limit signal records an already evaluated admission predicate. It is not
a new interlock. Legacy archives cannot retrospectively supply that missing cause.

### Calculation and timing contract

`thermal_metrics.py` calculates states in SI, `thermal_reporting.py` binds the
existing exchanges and reduces native intervals, and `runtime_thermal.py` supplies
both the in-memory run result and reusable export arrays. `run()["thermal_metrics"]`
contains `components` (references, actual layer volumes, final diagnostic states)
and `calendar` (whole-run `annual`, individual `years`, and `months`, each with
component and aggregate summaries). No CSV export is necessary to obtain these
summaries. Accepted-step recording is still mandatory. The viewer performs only
presentation and unit conversion. Saved-result readers use the same calculation
and metadata when upgrading older archives; they never modify the archive.

For layer capacities `c_i = rho cp V_i`, all storage diagnostics use actual masses:

| Diagnostic | Definition / SI unit |
| --- | --- |
| Thermal inventory | `sum(c_i (T_i-T_ref))`, J |
| Direct heat | `sum(c_i (T_i-T_return))` for `T_i >= T_supply`, J |
| Threshold heat | `sum(c_i max(T_i-threshold,0))`, J |
| Threshold volume / fraction | `sum(V_i)` over qualifying layers / total volume, m³ / 1 |
| Exergy | `sum(c_i (T_i-T0-T0 log(T_i/T0)))`, J; absolute Kelvin |
| Stratification exergy advantage | Exergy minus uniform-store exergy at the same weighted mean, J |
| Temperature mean / heterogeneity | Mass-weighted mean and standard deviation, K |
| Spread / inversions | Top minus bottom, K; count of warmer lower neighbors |
| Thermal SOC | `(T_mean-T_min)/(T_max-T_min)`, 1; not clipped |
| Remaining capacity | `sum(c_i max(T_max-T_i,0))`, J |
| Storage efficiency | `E_discharge/(E_charge - delta_inventory)`, 1 |

Direct heat and capacity assume ideal stratification and hydraulic access; they
are not forecasts of recoverable heat under the current physical connections.
Threshold heat is distinct from direct heat. Heterogeneity is not a stability
measure: inversions remain explicit. Energy and exergy references are constant by
default. The energy reference changes inventory, not its change over a period.

Volume order is top to bottom. Live runtimes provide their actual model volume
arrays and save them in metadata. Old cylinder exports use equal layer volumes;
old truncated-pyramid exports use the exact integral of the squared linearly
varying side length. This agrees with TES-1D node volumes for the reference plant.
Material properties come from each component's configured medium. The calculation
accepts variable supply/return arrays; YAML may bind them to a thermal-load
component's recorded supply setpoint and return observations. The configured
constant reference is used only at the initial sample without a network interval.

Charge/discharge channels use accepted circuit exchanges, not commands or
independent endpoint-power quadrature. Loss paths retain their existing signs:
PTES air loss and water-to-ground transfer sum to water loss. Far-ground rejection
and soil inventory describe subsequent soil accounting and must not be added as
another water loss. The remaining signed and cumulative absolute coupling errors
use actual upper/lower model port exchanges minus the accepted net circuit claim.
The diagnostic water-balance residual is recorded separately, with no correction. Storage efficiency is
undefined without positive discharge and positive inventory-adjusted input, with
missing exchanges, or with net environmental gains/inconsistent balances; the
report records a reason. Pure discharge can have a meaningful inventory-adjusted
efficiency, while charging-only periods have no discharge efficiency.

Calendar edges difference cumulative interval exchanges, including partial native
intervals. Endpoint means use piecewise-linear state observations; interval means
retain their held timing, and inversion counts remain discrete. State statistics
carry `statistic_kind: state_summary`, so portable kWh/°C conversion applies to
initial/final/extreme/mean values as well as their names. Missing statistics are
null. Fractions stay fractions in results and display as percentages. Combined
energy efficiencies use summed numerators/denominators. Component pump/state hours
sum component-hours; suspected days use the union of affected calendar days.
Storage extensive state sums become unavailable when the relevant reference
settings differ, while component summaries remain available.

### Solar diagnostics and cause availability

Native collector efficiency is actual thermal collector interval power divided
by `reference_area_m2 * POA`; zero POA has undefined efficiency. Period efficiency
is gross collector energy divided by incident energy. Useful solar heat at the
plant connection and supply/return pipe losses are separate cumulative exchanges.
Their ratio to incident energy is system utilization. Specific yield uses the same
area basis as collector parameters. The reference C5 field uses 3,020 m² gross.
Independent collector components receive separate diagnostics and a combined
energy-ratio report. C5's equivalent field cannot be split retrospectively into
old/new-field yields; a proportional area split would invent operating histories.

The exclusive state channel distinguishes active heat supply, no irradiation,
unreachable required temperature, no heat sink, recorded storage limit, plant
limit and other recorded control interruptions. Missing diagnostic evidence
remains unavailable. Active production takes priority in the displayed state;
independent cause flags also record curtailment during operation. Flags are
screened during positive irradiation; a hot store at night is not solar
curtailment. The existing unreachable flag includes low-irradiance admission
failures; its hours do not prove that a lower charging target would recover heat.

Stagnation remains a suspicion screen: POA >= 200 W/m², no flow, and available
recorded no-sink or storage-limit evidence. Without cause evidence at an eligible
interval, the screen is unavailable. A suspicion day is a fixed-MEZ calendar day
with positive overlap of a flagged interval; midnight-crossing intervals can count
two days. This is not a stagnation physics model or a comprehensive risk estimate.
Unrecorded storage/plant-limit causes in an older archive are null, not zero.
No counterfactual low-temperature yield is implemented: without matched optical
forcing and an explicit operating assumption it would not be a recoverable-yield
estimate. This was an optional extension, and no new hydraulic strategy is added.

### Configuration, plots and replay

The existing maintained C5 entry includes diagnostic references and a buffer
network binding. For schema 0.2 use Celsius field names; schema 0.1/in-memory
contracts use Kelvin. Thresholds explicitly remain Kelvin:

```yaml
scenario:
  # Alongside existing scenario fields.
  schema_version: '0.2'
  thermal_diagnostics:
    ptes:
      reference_temperature_deg_c: 0.0
      ambient_temperature_deg_c: 10.0
      supply_temperature_deg_c: 60.0
      return_temperature_deg_c: 45.0
      minimum_temperature_deg_c: 10.0
      maximum_temperature_deg_c: 90.0
      thresholds_k: [283.15, 313.15, 333.15, 353.15]
    buffer:
      network_component: consumers
  thermal_metric_display:
    ptes: [diagnostic_stored_energy_j, direct_energy_j, exergy_energy_j,
           temperature_standard_deviation_k, thermal_soc_fraction, soc_bar]
    buffer: [thermal_soc_fraction, direct_energy_j]
```

Defaults are 0 °C inventory reference, 10 °C exergy reference, 60/45 °C direct
heat, 10–90 °C SOC, and thresholds 10/40/60/80 °C. Threshold channels use zero-based
indices into the saved list. `thermal_metric_display` selects component channels;
`[]` hides a group. `soc_bar` enables a compact SOC meter. Browser controls toggle
all metrics, individual groups and individual channels. PTES default energy and
exergy are MWh; buffer direct heat is kWh. Solar groups show efficiency, actual
heat, POA, inlet/outlet temperatures and an explicit operating-state label.
No-flow collector temperatures are unavailable because the stationary collector
has no physical stagnation-temperature state. Existing water-layer labels remain.
Additional selected metrics scroll within their bounded component panel rather
than overwriting pipes or other labels. The existing layout supports its bounded
plant and two collector groups; it is not an arbitrary plant-layout generator.

The regular Plotly command writes eight combined diagnostic families: collector
efficiency/irradiation/temperatures, solar yield/required charging temperature,
operating states/causes, total/direct inventory, threshold energy/volume, exergy
and advantage, heterogeneity/spread/inversions, and charge/discharge/loss paths.
Each physical unit gets a synchronized subplot with the existing curve selection
and downsampling machinery. Kelvin differences keep Kelvin (no Celsius offset).
Totals, efficiencies and hours always come from native intervals. Replay bins use
energy-weighted collector efficiency and preserve native discrete transitions.
No redundant physical calculation or embedded time-series panels are added to the
viewer. Existing channels remain available for a future synchronized timeline.

```sh
uv run --locked python scripts/analyze_thermal_metrics.py   results/solar_70_c5/reference/year-3 --output scratch/thermal_diagnostics_year3
uv run --locked enersyslab plot results/solar_70_c5/reference/year-3   --output scratch/thermal_diagnostics_plots --max-points 3000
uv run --locked enersyslab replay RUN --output scratch/thermal_replay.html
```

The analysis output directory must be fresh. It includes a linked overview,
eight combined plots, monthly plots, shared native metrics and compact provenance.
The existing calendar energy report also contains `thermal_diagnostics`. Protected
reference CSVs/manifests are never rewritten by this evaluation.

### Retained C5 year-3 evaluation

The existing equilibrated third reference year is reused; no annual integration
or operating strategy is changed. Its archive predates diagnostic configuration,
so this evaluation explicitly uses the default constant references above, including
60/45 °C direct heat for both stores. Future maintained C5 runs bind the buffer to
the actual recorded network temperatures instead. The old/new-field split and a
storage-limit flag remain unavailable in this archive.

Annual collector heat is 1,452.140 MWh (480.841 kWh/m²), collector efficiency
36.525%, connection heat 1,425.315 MWh, connection utilization 35.851%, and pipe
loss 26.826 MWh (15.096 supply, 11.729 return). Pump time is 2,007 h. Exclusive
states total 8,760 h: 2,007 h active, 4,208 h without irradiation, 2,545 h at an
unreachable admission temperature, and zero recorded no-sink hours. The plant
thermal-curtailment flag is active for 90.917 h, including productive intervals;
these hours must not be added to the exclusive state totals. The available
stagnation screen flags 0 h and 0 days. Neither result proves absence of other
stagnation risks or a counterfactual recoverable yield.

PTES receives 1,265.507 MWh and discharges 781.103 MWh, loses 484.460 MWh, and
changes inventory by -0.056 MWh. The inventory-adjusted discharge efficiency is
61.720%. Water losses split into 241.134 MWh to air and 243.326 MWh to ground;
far-ground rejection is 243.316 MWh, with the remaining ground balance in soil
inventory. The buffer receives 12.314 MWh, discharges 9.742 MWh, loses 2.574 MWh,
and changes inventory by -0.001621 MWh; its adjusted efficiency is 79.102%.

All inventory/exergy/capacity columns below are month-end states in MWh;
collector heat and PTES losses are monthly exchanges. Sigma is mass-weighted K.

| Month | Collector η [%] | Collector heat | PTES energy | Direct heat | Exergy | Sigma [K] | Remaining to 90 °C | PTES loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 27.42 | 43.55 | 579.35 | 0.00 | 27.88 | 0.83 | 517.90 | 13.22 |
| 2 | 27.93 | 43.14 | 579.96 | 0.00 | 27.96 | 0.90 | 517.29 | 17.30 |
| 3 | 42.52 | 160.25 | 632.04 | 0.00 | 34.52 | 3.31 | 465.21 | 27.16 |
| 4 | 44.65 | 184.28 | 691.08 | 34.26 | 42.46 | 2.90 | 406.17 | 34.32 |
| 5 | 46.90 | 259.29 | 817.01 | 268.38 | 61.91 | 2.56 | 280.24 | 54.62 |
| 6 | 41.74 | 213.13 | 924.25 | 375.62 | 81.00 | 2.38 | 173.00 | 62.88 |
| 7 | 38.25 | 186.77 | 1004.23 | 455.61 | 96.66 | 2.00 | 93.02 | 70.89 |
| 8 | 30.40 | 141.52 | 1039.74 | 491.12 | 103.97 | 1.37 | 57.51 | 70.93 |
| 9 | 24.82 | 96.01 | 1002.89 | 454.26 | 96.47 | 3.13 | 94.36 | 55.85 |
| 10 | 29.58 | 66.79 | 920.81 | 360.18 | 80.91 | 6.61 | 176.44 | 42.07 |
| 11 | 24.32 | 34.77 | 783.27 | 205.46 | 57.29 | 8.14 | 313.98 | 23.18 |
| 12 | 22.67 | 22.65 | 623.17 | 0.00 | 33.38 | 3.22 | 474.08 | 12.04 |

The maximum inventory during August–October is 1,040.796 MWh, with at most
492.171 MWh directly usable at 60/45 °C. Minimum remaining capacity is 56.454 MWh.
From August 1 to October 31, heterogeneity changes from 2.00 to 6.61 K, top/bottom
spread from 7.43 to 25.87 K, and stratification exergy advantage from 0.055 to
0.638 MWh. High late-summer energy coincides with weak heterogeneity and high
losses; through autumn useful heat and total inventory fall while the layer
spread grows. Annual operating-duration-weighted correlation of efficiency with
the previous-interval PTES top temperature is -0.1671. This is observational
covariance, not a causal isolation of storage temperature from irradiance and
other operating conditions. The large gap between total and direct heat, and
later loss of direct capability despite substantial stored energy, provides a
quantitative baseline for future alternative charging studies.

At year end PTES energy is 623.170 MWh relative to 0 °C, direct heat is 0 MWh,
exergy 33.383 MWh relative to 10 °C, stratification advantage 0.170 MWh, SOC
51.39%, and remaining capacity 474.080 MWh. Existing no-supply-temperature and
300 s transient-accuracy limitations remain as documented earlier; conservation
and this diagnostic extension do not establish hydraulic recoverability or
physical calibration.

### Validation, overhead and retained artifacts

The partial sink-curtailment flag adds information beyond a completely missing
heat sink: it is active for 165.417 h while the old no-sink flag is zero. The
maximum-flow flag is active for 245.417 h. Neither flag is an additional exclusive
interruption state; productive intervals can carry either flag. Collector
interval-temperature averages cover available flowing intervals, not a nighttime
proxy. The new actual-port coupling counters preserve signed cancellation and
cumulatively absolute mismatch separately from the water-inventory residual.

The full Python release run passes 1,636 tests (43 warnings), followed by 31
analytical checks including two added final cases. Ruff check and format check,
the viewer build, four viewer test files, and both Chromium diagnostic cases pass.
The browser checks exercise the one-day C5 film and the complete third-year film,
including seeking, missing data, per-metric/group/global visibility and the SOC
meter. Summer and autumn screenshots were inspected. Both synthetic thermal-loop
and maintained C5 YAML validate. A one-day C5 YAML run commits 288 intervals and
passes its balance gates; its existing startup supply deficit remains visible.
No physical or numerical settings, reference tolerances or recorded accepted
steps were relaxed.

The three deterministic performance cases preserve all assessed physical results
and work counts. Timing is **not a clean stored-reference pass**: the final
historical comparison returns exit 1, including a confirmed summer-detailed
regression. All measurements and statuses are retained, without raising limits.
A separate unmodified `2e6e3e2` source checkout, using the same interpreter,
inputs and independent seasonal windows on the current host, also runs slower
than the historical reference. This comparison helps separate diagnostic cost
from shared-host timing changes; it is not a hardware-independent guarantee.

| Case | Current integration median [s] | Historical change | Unmodified base on current host [s] | Change versus base | Historical status |
| --- | ---: | ---: | ---: | ---: | --- |
| Winter detailed | 2.178 | +22.4% | 2.002 | +8.8% | potential_regression |
| Summer detailed | 3.125 | +21.0% | 3.015 | +3.6% | regression |
| Summer engineering | 0.801 | +22.3% | 0.743 | +7.8% | potential_regression |

A focused profile of the one-day maintained C5 run measured 0.024 s for diagnostic
extraction and reduction before the final repeated-period cache optimization.
Period reuse avoids recalculating the same whole-run/year/month interval. This
is postprocessing cost, not additional physical solver work. Further optimization
should use full-plant measurements and preserve diagnostic coverage.

For the same retained short smoke input, the rewritten shared CSV traces grow
from 1,157,677 to 1,409,841 bytes (+21.8%, including existing source-accounting
enrichment). The matched short replay grows from 409,160 to 456,798 bytes (+11.6%).
Three in-process replay exports give medians 0.225 s for the unmodified base and
0.227 s for the extension (+1.2%); these short measurements do not predict annual
runtime. The viewer bundle grows from 255,457 to 260,855 bytes (+2.1%).
The complete retained year-3 replay grows from 73,708,604 to 88,973,062 bytes
(+20.7%) and took 51.5 s to generate in one observation. Its existing ground and
water histories remain included; no accepted records were suppressed to save
space. The separate analysis folder is approximately 9 MB with a shared local
Plotly asset. Timing and byte measurements are local observations, not new gates.

Current artifacts are protected under `results/thermal_diagnostics/`:
`thermal_metrics.html` links monthly and all eight combined plots;
`thermal_metrics.json` contains the complete native diagnostic report;
`thermal_metrics_replay.html` is the annual film; `smoke/` retains the validated
one-day native run and smaller film. `thermal_metrics_animation.png`,
`animation_summer.png` and `animation_autumn.png` show the component overlays.
Performance, size, timing, validation and source/configuration fingerprints are
retained alongside them. The result inventory is 4.916 GiB against the 5 GiB
budget. Disposable intermediate runs are removed after extracting this evidence.
The compact [diagnostic evidence](evidence/solar70_thermal_diagnostics.json)
retains annual/monthly values, assumptions and validation in the repository.
