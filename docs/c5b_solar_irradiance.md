# C5b: solar irradiation preprocessing and transposition

Offline comparison, 2026-12-15. Perez with SPA and five-minute quadrature is the
recommended **C5 candidate for C5c**, subject to the optical limits below. This
is an irradiation study, not validation of annual thermal production or the
Solites yield. No annual plant simulation, collector calibration, pump changes,
storage changes, hydraulic changes or empirical radiation scaling is included.

## Existing calculation and TRY conventions

DWD TRY2015 `B` is direct **horizontal** irradiance, `D` is diffuse horizontal
irradiance, and GHI is `B + D`. Values are W/m² means of the preceding MEZ hour;
HH=1 labels 00:00–01:00, HH=24 ends the labelled day. Temperature belongs to half
an hour before HH. These conventions agree with the existing importer and its
fixed UTC+01:00, no-DST calendar. Temperature interpolation remains unchanged.
See the [DWD/BBSR handbook, July 2017, sections 3.1 and 4.6](https://de.readkong.com/page/handbuch-ortsgenaue-testreferenzjahre-von-deutschland-fur-7725388)
([original PDF](https://www.bbsr.bund.de/BBSR/DE/forschung/programme/zb/Auftragsforschung/5EnergieKlimaBauen/2013/testreferenzjahre/try-handbuch.pdf?__blob=publicationFile&v=6)).

The legacy `solar.py` computes an approximate NOAA solar vector at the hourly
midpoint. Azimuth is clockwise from north. Its direct POA is
`B * max(cos(AOI), 0) / max(sin(elevation), 0.1)` for positive solar elevation,
otherwise zero. This implies DNI=`B/max(sin(elevation),0.1)`, reducing beam
irradiation below asin(0.1)=5.739°. It also discards beam in hours whose midpoint
is below the horizon, even if part of the interval is sunlit. Isotropic sky is
`D*(1+cos(tilt))/2`; ground reflection is `(B+D)*albedo*(1-cos(tilt))/2`.
The original prepared file combines sky and ground into its diffuse column.

The C4 gross area is 3,020 m². Geometry here is exactly 49.12812418° N,
10.20565679° E, tilt 30°, azimuth 180°, albedo 0.20, with no shading. The tracked
C4 plant supplies its existing tabular beam IAM and diffuse modifier 0.93.
Optical efficiency eta0 and thermal loss coefficients are not irradiation IAM
and are not applied in this comparison. Every MWh value is incident/effective
irradiation times gross area, **not useful thermal heat**.

## Implementation and independent controls

pvlib is pinned at 0.16.1 in the optional `solar-preprocessing` extra. Only the
offline module imports pvlib/Pandas. Simulation loads prepared hourly values,
with no solar-position or transposition calls in integration steps. Legacy
preparation remains the CLI/API default and needs no pvlib installation.

New preparation uses pvlib NREL SPA (`nrel_numpy`), geometric zenith and pvlib
AOI; fixed MEZ timestamps use an explicit non-leap 2001 proxy calendar. TRY2015
is a climatological composite, not observations from calendar year 2015.
Altitude=0 m and pressure=0 Pa explicitly disable refraction. Site pressure and
height are not inferred from prepared weather. Geometric projection is used
consistently for DNI and POA; this is a declared near-horizon approximation.

For N samples/hour, at `(j+0.5)*3600/N`, reconstruct one constant hourly DNI:

```
mu = mean(max(cos(zenith_j), 0))
DNI = min(B / mu, min(extraterrestrial_DNI_j)) if mu > 0 else 0
beam_POA = mean(DNI * max(cos(AOI_j), 0) * (elevation_j > 0))
residual_B = max(B - DNI * mu, 0)
```

This is a constant-DNI intrahour assumption, not recovered cloud dynamics. It
preserves supplied horizontal beam energy whenever the physical upper bound is
inactive, including partial sunrise/sunset hours. The cap is a permissive TOA
bound, not a clear-sky atmospheric model. It prevents division blow-up without
an arbitrary elevation floor. Residual B is explicitly reported, never shifted
into diffuse or restored by a balance correction. The actual TRY candidate has
zero unresolved B to reported precision. DHI is held constant within each hour;
night/twilight DHI is retained isotropically. Zero DHI is handled without calling
Perez's undefined dark-sky clearness calculation. Horizontal surfaces enforce
sky=DHI even where empirical near-horizon projection bounds would break that
identity. Ground reflection always uses measured GHI, with the same albedo.

pvlib supplies [isotropic, Hay-Davies and Perez transposition](https://pvlib-python.readthedocs.io/en/stable/reference/generated/pvlib.irradiance.get_total_irradiance.html).
Hay-Davies adds a circumsolar anisotropic contribution; Perez also represents
horizon brightening, with `allsitescomposite1990` coefficients. Extraterrestrial
irradiance and Kasten–Young relative airmass are passed explicitly. Standard
pvlib bounds inside diffuse models are retained; they are distinct from the
removed DNI cosine floor.

| Variant | Solar position | DNI | Samples/hour | Sky |
| --- | --- | --- | ---: | --- |
| legacy | NOAA | floor 0.1 | 1 | original isotropic |
| isotropic_noaa_floor | NOAA | floor 0.1 | 1 | pvlib isotropic control |
| isotropic_spa_floor | SPA | floor 0.1 | 1 | pvlib isotropic |
| isotropic_spa_cap | SPA | TOA cap | 1 | pvlib isotropic |
| isotropic | SPA | interval reconstruction, TOA cap | 12 | pvlib isotropic |
| haydavies | SPA | same | 12 | Hay-Davies |
| perez | SPA | same | 12 | Perez |
| perez_60 | SPA | same | 60 | Perez quadrature sensitivity |

## Annual results

All quantities in the following table are kWh/m². GHI is **1,135.792 kWh/m²**
(**3,430.092 MWh** for 3,020 m²) for every variant. Ground is invariant.
`Effective` uses the actual runtime IAM interface, once.

| Variant | Beam | Sky diffuse | Ground | POA | Effective | Δ POA % | Δ effective % |
| --- | --- | --- | --- | --- | --- | --- | --- |
| legacy | 702.026 | 534.794 | 15.217 | 1252.036 | 1154.665 | +0.000 | +0.000 |
| isotropic_noaa_floor | 702.026 | 534.794 | 15.217 | 1252.036 | 1154.665 | +0.000 | +0.000 |
| isotropic_spa_floor | 701.883 | 534.794 | 15.217 | 1251.893 | 1154.541 | -0.011 | -0.011 |
| isotropic_spa_cap | 704.174 | 534.794 | 15.217 | 1254.185 | 1155.761 | +0.172 | +0.095 |
| isotropic | 703.754 | 534.794 | 15.217 | 1253.764 | 1157.417 | +0.138 | +0.238 |
| haydavies | 703.754 | 572.081 | 15.217 | 1291.052 | 1192.095 | +3.116 | +3.242 |
| perez | 703.754 | 597.484 | 15.217 | 1316.455 | 1215.720 | +5.145 | +5.288 |
| perez_60 | 703.758 | 597.483 | 15.217 | 1316.458 | 1215.731 | +5.145 | +5.289 |

Field irradiation and absolute deviations to legacy (MWh):

| Variant | POA | Δ POA | Effective | Δ effective |
| --- | --- | --- | --- | --- |
| legacy | 3781.149 | +0.000 | 3487.088 | +0.000 |
| isotropic_noaa_floor | 3781.149 | +0.000 | 3487.088 | +0.000 |
| isotropic_spa_floor | 3780.716 | -0.433 | 3486.714 | -0.375 |
| isotropic_spa_cap | 3787.638 | +6.489 | 3490.399 | +3.310 |
| isotropic | 3786.369 | +5.219 | 3495.400 | +8.312 |
| haydavies | 3898.978 | +117.829 | 3600.127 | +113.039 |
| perez | 3975.695 | +194.546 | 3671.474 | +184.385 |
| perez_60 | 3975.703 | +194.553 | 3671.508 | +184.420 |

The [complete monthly/annual comparison](evidence/c5b_solar_irradiance.csv)
contains all eight variants and all six irradiation quantities, kWh/m², MWh,
and absolute/relative deviations to legacy. Month 0 denotes the annual sum.
A blank relative deviation means the reference denominator is zero. Generated
local `comparison.csv` additionally includes low-sun subsets, sampled IAM and
unresolved horizontal beam for every month and variant.

## Monthly seasonal assessment

Each variant cell is POA / effective irradiation in kWh/m². Exact component
values and all controls are in the linked CSV; MWh = kWh/m² × 3.020.

| Month | GHI | Legacy | Isotropic | Hay-Davies | Perez | Perez Δ POA % |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 30.200 | 47.587 / 43.261 | 47.886 / 43.463 | 51.701 / 47.011 | 52.598 / 47.845 | +10.53 |
| 2 | 37.614 | 47.486 / 43.659 | 47.381 / 43.566 | 50.094 / 46.090 | 51.140 / 47.062 | +7.70 |
| 3 | 94.360 | 117.696 / 108.426 | 117.178 / 108.173 | 122.782 / 113.385 | 124.796 / 115.258 | +6.03 |
| 4 | 120.664 | 130.842 / 120.876 | 130.497 / 120.791 | 133.904 / 123.959 | 136.666 / 126.527 | +4.45 |
| 5 | 175.204 | 178.050 / 164.528 | 177.747 / 164.559 | 179.581 / 166.265 | 183.055 / 169.495 | +2.81 |
| 6 | 169.874 | 165.069 / 152.434 | 165.027 / 152.651 | 165.895 / 153.458 | 169.088 / 156.428 | +2.43 |
| 7 | 159.531 | 157.164 / 145.059 | 157.305 / 145.444 | 158.589 / 146.638 | 161.700 / 149.531 | +2.89 |
| 8 | 141.422 | 147.103 / 136.361 | 147.453 / 136.851 | 150.553 / 139.734 | 154.170 / 143.098 | +4.80 |
| 9 | 102.420 | 120.467 / 111.440 | 121.139 / 112.093 | 125.496 / 116.145 | 128.058 / 118.528 | +6.30 |
| 10 | 54.205 | 68.546 / 63.058 | 69.096 / 63.496 | 73.468 / 67.562 | 74.762 / 68.766 | +9.07 |
| 11 | 31.364 | 42.191 / 38.635 | 42.699 / 39.012 | 46.064 / 42.142 | 47.345 / 43.333 | +12.22 |
| 12 | 18.934 | 29.836 / 26.929 | 30.356 / 27.318 | 32.924 / 29.706 | 33.077 / 29.848 | +10.86 |

Perez raises November–January POA by roughly 10.5–12.2%, February by 7.7%,
March by 6.0%, September by 6.3% and October by 9.1%. May–July changes are
2.4–2.9%. Largest absolute monthly increases occur in September (7.591 kWh/m²),
March (7.100) and August (7.067), so a large winter percentage does not imply a
large absolute annual contribution. Diffuse-sky treatment matters especially
on south-facing winter/shoulder surfaces; differences cannot be explained
primarily by the old low-elevation beam floor.

## Separating solar position, DNI and sky effects

Annual changes between matched pairs, kWh/m² (not all against legacy):

| Change | Δ POA | Δ effective |
| --- | --- | --- |
| pvlib isotropic control | +0.000000 | +0.000000 |
| SPA solar position | -0.143428 | -0.124085 |
| Replace DNI floor | +2.291963 | +1.220276 |
| Hourly geometry integration | -0.420249 | +1.656155 |
| Hay-Davies sky | +37.287878 | +34.677726 |
| Perez sky | +62.690768 | +58.302414 |

The isotropic control agrees to floating-point roundoff, isolating the library
change. SPA alone has a very small annual effect. Replacing the floor changes
beam POA by +2.292 kWh/m²; interval reconstruction then changes it by −0.420.
Perez's sky contribution relative to the integrated isotropic case is
+62.691 kWh/m². This dominates the final +64.419 kWh/m² POA difference.

Low sun is classified with one common SPA **midpoint** elevation for all
variants, so the diagnostic does not change membership between models. It is
not a fraction of the interval's sunlit duration. Below-horizon midpoints are
reported separately and can include partly sunlit hours.

| Subset | Hours | Legacy POA | Perez POA | Δ POA | Δ POA % | Legacy effective | Perez effective |
| --- | --- | --- | --- | --- | --- | --- | --- |
| low_sun_0_to_10_deg | 871 | 37.01932 | 41.28432 | +4.26501 | +11.521 | 30.33406 | 33.88069 |
| midpoint_below_horizon | 4361 | 0.61026 | 0.69820 | +0.08794 | +14.410 | 0.56523 | 0.60771 |

The 0–10° subset contributes 4.265 kWh/m² (6.6%) of the annual POA increase.
Legacy unresolved horizontal beam is 0.726511 kWh/m²; SPA with the same floor
leaves 0.724354, midpoint reconstruction with cap leaves 0.038349, and integrated
reconstruction resolves it within floating-point precision. These diagnostics
measure projection consistency, not a loss of measured GHI.

## IAM consistency and remaining limits

Prepared POA contains **no IAM or eta0 loss**. Sky and ground are stored
separately for analysis and summed into the existing runtime diffuse channel.
The collector applies its configured diffuse modifier to both. The runtime has
one incidence angle/hour. New files use a beam-irradiance-weighted mean of the
sample incidence angles, independent of any IAM curve. IAM at that mean angle
is an approximation to averaging beam IAM over the hour.

For Perez the runtime-compatible effective sum is **1,215.719761 kWh/m²**;
sample-by-sample application of the same IAM gives **1,214.248162 kWh/m²**.
The single-angle approximation overestimates by **1.471599 kWh/m²**, or
**4.444 MWh**, **0.1212%** of sampled effective annual irradiation. It accounts
for much of the apparent +1.656 kWh/m² effective change from midpoint to
integrated geometry; the sampled-IAM change in that pair is only +0.185 kWh/m².
These are separate temporal and optical approximation effects.

Circumsolar diffuse remains in the diffuse channel with IAM=0.93. Directional
beam IAM for the circumsolar lobe and distinct sky/ground IAM would require a
richer optical contract. No such change is hidden in this task. Hourly cloud
variation, refraction, actual horizon/shading and measured tilted irradiance are
also unavailable. Energy conservation alone does not establish transposition
accuracy. Perez is recommended because its anisotropic sky representation covers
the mechanisms missing in the baseline, not because it gives a higher yield.
Hay-Davies remains a useful simpler comparator: Perez exceeds its annual POA
by 25.403 kWh/m², showing material model uncertainty without local POA validation.

Increasing quadrature from 12 to 60 samples/hour changes Perez annual POA by
only **0.002613 kWh/m²** (0.000199%) and runtime-compatible effective irradiation
by **0.011512 kWh/m²** (0.000947%). Five-minute quadrature is sufficient for
this irradiation comparison; it is not a runtime integration tolerance or a
validation of all possible orientations and weather series.

## Reproduction and compatibility

Run from the repository root with the existing local TRY2015 prepared weather:

```bash
uv run --locked --extra solar-preprocessing python scripts/compare_solar_irradiance.py
uv run --locked enersyslab validate projects/schloss_tempelhof/scenarios/solar_70_c5.yaml
uv run --locked --extra tes-1d enersyslab simulate projects/schloss_tempelhof/scenarios/solar_70_c5.yaml --duration 24h --output /tmp/enersyslab-c5b-smoke
```

The comparison reads `projects/schloss_tempelhof/preprocessing/solar_70_c5b.yaml`.
Paths are relative to that YAML. `--config`, `--weather-csv` and `--output` allow
explicit overrides. It writes one loadable hourly CSV and provenance sidecar
per variant, plus `comparison.csv` and `comparison.json`, to the new ignored
`.../prepared/TRY2015_Jahr/c5b/` directory. Only aggregated results are tracked.
The JSON records input/config/implementation/lock hashes, pvlib version, IAM,
geometry, policies, output hashes, environment and timings. To refresh the
tracked comparison CSV, select `subset=all` and metrics `ghi`, `beam`,
`sky_diffuse`, `ground`, `poa`, `effective` from generated `comparison.csv`.

Individual CLI example (no IAM applied):

```bash
uv run --locked --extra solar-preprocessing enersyslab prepare-solar   data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr/weather.csv   --output /tmp/solar-perez.csv --model perez   --latitude-deg 49.12812418 --longitude-deg 10.20565679   --tilt-deg 30 --azimuth-deg 180 --albedo 0.20
```

Use `--model legacy` for the unchanged historical output; use `--model isotropic`
or `--model haydavies` for alternatives. Diagnostic controls are
`--solar-position {spa,noaa}`, `--dni-policy {extraterrestrial_cap,cosine_floor}`
and `--samples-per-hour N` (1–120). Legacy fixes its historical policy and ignores
these controls. New CSVs extend the existing five columns with
`sky_diffuse_w_per_m2`, `ground_reflected_w_per_m2`, `dni_w_per_m2`,
`solar_elevation_deg` and `unresolved_direct_horizontal_w_per_m2`. The elevation
is the sample mean; DNI is reconstructed for the sunlit part of the hour.
The loader validates nonnegative finite components, their sum and geometry,
while supporting both historical two-column and five-column formats.

In the original C5b investigation, the prepared C5 scenario referenced the
same plant and controls as C4, with only
a new solar source and an explicit existing 300 s maximum. Existing reference
scenarios/files and C3/C4 baselines were not regenerated or switched. The
pre-existing user edit `max_dt_s: 300` in `solar_70_reference.yaml` was retained.
The reproduced `legacy.csv` matches `solar_south_30_components.csv` byte for byte:

```
weather SHA256: edab4b0a03cc18ed07b946efebb897aba7f4c2ff76e2ec77116f58dc040b0626
legacy solar SHA256: d8c497df17acba99a0181bfd5d3a2a22090fff53e49530b67f9146ef51523cc9
```

## Runtime and verification

Python 3.13.18, pvlib 0.16.1, Linux x86-64. One complete eight-variant
comparison took **10.185 s** after imports, including repeated
preparation and both IAM evaluations. Warm full-year file preparation alone
(read weather, transpose, write CSV/checksum/metadata) took:

| Variant | Preparation seconds |
| --- | --- |
| legacy | 0.1321 |
| isotropic_noaa_floor | 0.1647 |
| isotropic_spa_floor | 0.1695 |
| isotropic_spa_cap | 0.1711 |
| isotropic | 0.5294 |
| haydavies | 0.5896 |
| perez | 0.5103 |
| perez_60 | 2.2427 |

Timings are observations, not portable performance thresholds. The 60-sample
case exists to decide whether five-minute quadrature is adequate. No runtime
numerical hotpath, scheduler or solver architecture changed.

Synthetic checks cover horizontal/tilted/vertical planes, dark hours, diffuse
only and twilight radiation, partial sunset, low-sun bounds and residuals,
fixed-MEZ midpoint timestamps over a complete calendar without DST, an independent
pvlib noon calculation, the NOAA/isotropic control, load/save compatibility,
CLI model selection and single application of IAM. The optional module tests
skip if pvlib is absent; the commands below explicitly install the extra.

```bash
uv run --locked --extra solar-preprocessing pytest tests/test_solar_preprocessing.py tests/test_weather.py -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
```

The focused suite passes **35 tests**. pvlib emits a Pandas `dayofyear`
deprecation warning; it does not affect the results. The C5 24-hour YAML smoke
run completes **288 accepted intervals** and passes all balance checks; maximum
absolute reported component energy residual is below **1.6e-10 kWh**. It is a
winter integration check, not an annual or seasonal plant performance claim.
Final verification: **1,539 tests passed** in 152.85 s (43 warnings,
including existing plotting warnings and the upstream Pandas deprecation).
`ruff check .` and `ruff format --check .` pass. Both the synthetic thermal-loop
configuration and the prepared C5 scenario validate successfully.

## Historical NOAA-midpoint transposition

The original illustrative TRY example used south-facing collectors at 40° tilt.
The description below preserves its method and assumptions, previously recorded
in the project README. Current application geometry is declared in prepared
input metadata; C5b's pvlib candidates above are separate methods.

Transposition is an **offline** step (`prepare-solar`), producing hourly
`solar.csv` plus `solar.metadata.json` with geometry, method and checksums.
Runtime rejects a modified solar file or one prepared from different weather.
DWD `B` is direct **horizontal** radiation; `D` is diffuse horizontal radiation.
Both are preceding-hour means. The time origin is January 1 00:00 fixed MEZ
(UTC+01:00, no DST), with no observed calendar year assigned to TRY2015.

The implementation evaluates the approximate
[NOAA solar-position equations](https://www.gml.noaa.gov/grad/solcalc/solareqns.PDF)
at each hour's midpoint of an abstract 365-day year. Equation of time and east
longitude convert MEZ to apparent solar time. The solar unit vector is expressed
as east/north/up; its dot product with the collector normal gives `cos(theta)`.
Azimuth is clockwise from north: the assumed 180° is south; assumed tilt
`beta=40°` is measured from horizontal.

```text
GHI = B + D
G_beam = B * max(cos(theta), 0) / max(cos(zenith), 0.1)  [sun above horizon]
G_beam = 0                                            [sun below horizon]
G_sky = D * (1 + cos(beta)) / 2
G_ground = GHI * albedo * (1 - cos(beta)) / 2
G_POA = G_beam + G_sky + G_ground
```

The [isotropic sky model](https://pvlib-python.readthedocs.io/en/stable/reference/generated/pvlib.irradiance.isotropic.html)
and [beam/sky/ground decomposition](https://pvlib-python.readthedocs.io/en/stable/reference/generated/pvlib.irradiance.get_total_irradiance.html)
are used without a pvlib runtime dependency. Assumed albedo is 0.2. The
`cos(zenith)` floor of 0.1 limits ill-conditioned low-sun reconstruction of DNI;
it intentionally reduces low-sun beam estimates. Below-horizon midpoint beam
is discarded even if the hourly mean includes sunrise/sunset radiation. Sky and
ground components remain as given. Midpoint geometry, isotropic sky and the
low-sun treatment are approximations, not measured collector-plane irradiance.

Each derived POA value is treated as an hourly mean and held over the source
hour. Horizontal input energy remains unchanged in `weather.csv`; transposition
changes incident energy by the documented orientation factors. POA incident
energy integrates exactly over irregular subhour steps, with no interpolation
of radiation across hour boundaries. Temperature is still interpolated linearly
between hourly centres, holding the first/last sample over the outer half hour.

C5d subsequently consolidates `solar_70_c5.yaml` with the C5c plant/control
pair; see [the annual comparison](c5d_solar70_reference_comparison.md).
The C5b-only settings above describe the original isolated investigation.
