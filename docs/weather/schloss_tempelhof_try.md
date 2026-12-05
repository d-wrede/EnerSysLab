# Schloss Tempelhof: DWD TRY acquisition record

Checked: **2026-12-06** (Europe/Berlin).

**Status: acquisition complete for the supplied original DAT files.** The user
provided six files in `data/weather/schloss_tempelhof/dwd_try/original/TRY_491281102057/`.
Their names and bytes were preserved. The baseline and winter scenario are
identified below; all six files were inspected and hashed. The raw directory
remains ignored by Git. Machine-readable custody, checksums and inspection
results are in [the provenance manifest](schloss_tempelhof_try.provenance.json).

The enclosing download ZIP was not supplied. Its checksum and equality of its
members against the received files cannot be checked. The checksums here
establish the baseline of the received local originals, not an independently
verified DWD server checksum.

## Location and confirmed grid

The operator gives the address as Tempelhof 3, 74594 Kreßberg
([official address](https://www.schloss-tempelhof.de/mehr/impressum/)).
The community reference at
[Wikipedia, revision 270676403](https://de.wikipedia.org/w/index.php?title=Tempelhof_(Gemeinschaft)&oldid=270676403)
is **49.12628° N, 10.206497° E**, WGS84 (EPSG:4326). This mapped reference
identifies the community; it is not a surveyed collector or plant position.

| Quantity | Value |
| --- | --- |
| Site easting / northing, EPSG:3034 | 4,014,559.793 m / 2,491,302.035 m |
| Confirmed 1 km cell centre, RW / HW | **4,014,500 m / 2,491,500 m** |
| Cell bounds in EPSG:3034 | RW [4,014,000; 4,015,000), HW [2,491,000; 2,492,000) m |
| Centre in WGS84, latitude / longitude | 49.12812418° N / 10.20565679° E |
| Projected site-to-centre distance | 206.8 m |
| Elevation in all six headers | 449 m above NN |
| RW/HW coordinate key | `40145002491500` |
| Actual supplied directory / filename key | `TRY_491281102057` / `491281102057` |
| Grid evidence | Header lines 1–4 and all 8,760 records of each of the six files |

The cell calculated on 2026-12-05 is now confirmed by the original file contents.
No separate authenticated map screenshot or portal cell ID was supplied.
The filename key is consistent with the rounded WGS84 cell centre
**49.1281° N / 10.2057° E**. The previously predicted Lambert-based filename
stems do not match these delivered names. They are retained as historical
expectations in the manifest; the files have **not** been renamed.
Use header RW/HW to identify the cell.

Reproduce the projection and cell calculation without changing dependencies
(used: pyproj 3.8.0, PROJ 9.8.1):

```bash
uv run --no-project --with pyproj==3.8.0 python - <<'PY'
from math import floor
from pyproj import Transformer

forward = Transformer.from_crs(4326, 3034, always_xy=True)
rw, hw = forward.transform(10.206497, 49.12628)
centre = tuple(floor(value / 1000) * 1000 + 500 for value in (rw, hw))
print("Site RW/HW [m]:", rw, hw)
print("Cell centre RW/HW [m]:", centre)
print("Centre longitude/latitude [deg]:",
      Transformer.from_crs(3034, 4326, always_xy=True).transform(*centre))
PY
```

`always_xy=True` uses longitude/latitude on input and RW/HW on output.

## Selected scenarios and original file checksums

All paths are relative to `/home/danie/git/EnerSysLab`. Original files are under
**`data/weather/schloss_tempelhof/dwd_try/original/TRY_491281102057/`**.

| Priority | Scenario | Original filename | Bytes |
| --- | --- | --- | --- |
| 1 | TRY2015 normal / representative baseline (`mittleres Jahr`) | `TRY2015_491281102057_Jahr.dat` | 685324 |
| 2 | TRY2015 winter-focused cold scenario (`extremer Winter`) | `TRY2015_491281102057_Wint.dat` | 685325 |

SHA-256 of **`TRY2015_491281102057_Jahr.dat`**:

```text
792e7a023d925d12605435d4be6557e799ac8acc7d6412a92c46b4cb3460d226
```

SHA-256 of **`TRY2015_491281102057_Wint.dat`**:

```text
388e9827ba7abfab7e7d3e60705d1c3c914ec888c20cd061296c7f6070f14372
```

Both headers specify the observation-based reference period **1995–2012** and
creation in **May 2016**. Both files cover a complete 365-day year. TRY2015 is
not an observed calendar year. The winter variant selects for a cold
October–March half-year. These are documented weather-scenario inputs;
executable simulation YAMLs and preprocessing are outside this acquisition task.

The other four supplied originals are retained and inventoried with SHA-256 in
the manifest: TRY2015 `Somm` and TRY2045 `Jahr`, `Somm`, `Wint`. TRY2045 headers
specify **2031–2060**, with observation, historical-control and future-model
bases. They are not selected as the first two scenarios.

## Actual format and supplied field description

Every supplied `.dat` file is **ASCII text**, not a binary format or CSV.
Strict ASCII decoding succeeds; there is no BOM or CR. All lines end in **LF**,
including the last line. Each file has **8,760 data records, 17 columns and
77 bytes per data record excluding LF**. Fields occupy fixed widths separated
by spaces. All values parse as finite numbers.

For both selected TRY2015 files, the header occupies lines **1–34**. The embedded
field description is at **lines 13–30**, column labels at **line 33**, and the
`*** ` delimiter at **line 34**. Data starts at line **35**. The TRY2045 headers
have two additional metadata lines: description at lines **15–32**, column
labels at **35**, delimiter at **36**, and data from **37**. No separate README
or field-description file was supplied.

The SHA-256 of the field-description block is identical in all six files:

```text
90e02603b39c3797b05565d9bf688d393692c449a3e860d68dc8806409ba1487
```

Its hash covers original bytes from `Reihenfolge der Parameter:` through the
`IL` description line inclusive, with LF. Each complete header also has its own
checksum in the manifest; that hash includes the delimiter line and its space.

| Field order | Meaning and source unit |
| --- | --- |
| RW, HW | EPSG:3034 coordinates [m] |
| MM, DD, HH | Month, day, hour 1–24 [MEZ] |
| t | Air temperature at 2 m [°C] |
| p | Local air pressure [hPa] |
| WR, WG | Wind direction [°], speed [m/s], at 10 m |
| N | Cloud cover [eighths] |
| x, RF | Mixing ratio [g/kg], relative humidity [%] |
| B, D | Direct horizontal and diffuse irradiance [W/m²], positive down |
| A, E | Atmospheric radiation positive down, terrestrial radiation negative up [W/m²] |
| IL | Selection-quality indicator |

The actual header declares WR `{0..360;999}`, N `{0..8;9}` and IL
`{0;1;2;3;4}`. Preserve these source-specific declarations instead of copying
handbook ranges blindly. WR=999 and N=9 occur **zero times** in all six files;
the header does not explain these exceptional codes. No blank, nonnumeric or
nonfinite data values were found. No universal numeric missing-value code was
assumed. Actual IL is constant **2** for the selected normal year and **0** for
the selected winter year. The header's format declaration contains `3i` at WR;
the observed WR field occupies three characters. Keep the original declaration
intact rather than treating it as executable parser instructions.

Every file contains each expected month/day/hour tuple exactly once in order:
**January 1, 01 MEZ through December 31, 24 MEZ**, without February 29, gaps or
duplicates. MEZ is fixed **UTC+01:00**, without daylight saving. The
[BBSR/DWD handbook, July 2017, printed pp. 6 and 10](https://www.bbsr.bund.de/BBSR/DE/forschung/programme/zb/Auftragsforschung/5EnergieKlimaBauen/2013/testreferenzjahre/try-handbuch.pdf?__blob=publicationFile&v=6)
provides the timing convention: B and D represent the **preceding hour's mean**.
B is horizontal direct irradiance, not DNI. Preserve the hourly irradiation
when providing subhourly weather later. In every supplied record B and D are
nonnegative and E is negative, consistent with the declared signs.

## Source and custody history

Official product entry:
[DWD Testreferenzjahre](https://www.dwd.de/DE/leistungen/testreferenzjahre/testreferenzjahre.html).
Source service: [DWD Klimaberatungsmodul](https://kunden.dwd.de/obt/).

- **2026-12-05:** automated access reached the DWD login page. Manual acquisition
  was documented: register or sign in, select Energie- und Bauwesen →
  Testreferenzjahre TRY, select the location/cell, then Zur Auswahlübersicht →
  Produkt herunterladen. [TRY registration](https://kunden.dwd.de/obt/register.jsp?productId=TRY)
  provides the access route.
- **2026-12-06:** the user supplied the directory above in continuation of that
  acquisition. Inspection confirmed product variants, cell, record structure
  and embedded descriptions. All six DAT files were read without modification.
- Six Windows `:Zone.Identifier` sidecars remain untouched. Their metadata
  references an enclosing archive named **`product_wgs84_20261205__225946.zip`**.
  This is supporting extraction evidence; it does not contain a DWD download
  URL or establish the archive's byte integrity. Exact download timestamp,
  timezone and final HTTP URL are unknown. File modification times and the
  timestamp-like archive name are not used as verified retrieval times.

The local reference documents from the initial research remain available:

| Reference | Local path under `data/weather/schloss_tempelhof/dwd_try/` | SHA-256 |
| --- | --- | --- |
| Official BBSR/DWD handbook, PDF 1.5, 46 pages | `reference/try-handbuch-2017.pdf` | `069204206afcb8eb8b555d8f7b49d92851114a6941324b4f18f613fbd095fda7` |
| Public DWD login response, HTML | `reference/dwd-login-2026-12-05.html` | `55d805a8594c891bc673e5e8123b4f4306b65918aacb50581791b7a73ede3249` |

To recheck the original file checksums from the repository root:

```bash
sha256sum data/weather/schloss_tempelhof/dwd_try/original/TRY_491281102057/*.dat
```

The supplied local originals, per-file checksums, source attribution and actual
format/field-description review satisfy the acquisition task. Retaining the
original ZIP would additionally allow an archive checksum and extraction
comparison. No model, configuration, data-provider or simulation interface was
changed; no original data was converted, resampled, moved or renamed.

## Offline import and runtime queries

Run from the repository root (no download or network access by the importer):

```bash
uv run --locked enersyslab import-try \
  data/weather/schloss_tempelhof/dwd_try/original/TRY_491281102057/TRY2015_491281102057_Jahr.dat \
  --output data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr
```

Repeat with the desired original and a distinct output directory for each variant.
The importer supports the supplied TRY2015 and TRY2045 headers with their
17-column order, not arbitrary historical TRY layouts. It validates all numeric
fields as finite, stable grid coordinates, valid calendar dates, HH=1..24,
chronological order, nonnegative B/D and positive absolute temperature. It requires
each of the 8760 hours exactly once, including the first and last hour. Duplicate
and missing counts include up to eight example interval-start labels. Invalid
input produces no new output. Existing output files are replaced on a valid import.

Each output directory contains:

- `weather.csv`: `interval_start_s`, `interval_end_s`, `temperature_time_s`,
  `temperature_k`, `direct_horizontal_w_per_m2`, `diffuse_horizontal_w_per_m2`.
- `metadata.json`: schema version, source path and SHA-256, full source header
  (including variant, reference period and elevation), EPSG:3034 coordinates,
  DWD attribution, handbook reference/hash, units, conversions, time and
  interpolation conventions, coverage and output CSV checksum. The recorded
  source path identifies the local input; it does not claim a download time.

Time conventions were checked against the locally retained official July 2017
handbook, **printed pages 6, 8 and 10 (PDF pages 7, 9 and 11)**:

- There are 365 days, 8760 entries, January 1 HH=1 through December 31 HH=24.
  TRY2015/2045 designate climate products, not observed calendar years.
- MEZ means fixed UTC+01:00, without daylight saving. The CSV origin is January 1
  00:00 MEZ of an abstract non-leap year; no actual year is assigned. HH=24 ends
  the labelled day and is not hour zero of that day.
- Temperature is measured/interpolated **half an hour before HH** (printed p. 8).
  Its timestamp is the interval centre. Conversion is `t + 273.15` K.
- B is direct **horizontal** irradiance (not direct normal irradiance); D is
  diffuse horizontal irradiance. Both are mean W/m² over the **preceding hour**
  (printed p. 10). Thus January 1 HH=1 covers `[0, 3600)` seconds, HH=24 covers
  `[82800, 86400)`. Their sum is global horizontal irradiance.

`enersyslab.weather.WeatherProvider.from_csv(path).at(time_s)` returns the three
SI weather quantities independently of PathSim. Temperature is linearly
interpolated between half-hour centres. The first and last half hours use constant
endpoint temperature: this is an explicit provider boundary assumption, not a DWD
measurement at midnight. Radiation is held on half-open hourly intervals; at an
exact boundary the next hour applies. Queries must lie in `[0, duration_s)`;
negative, nonfinite and final-endpoint times are errors. There is no implicit
extrapolation or cyclic repetition. Provider queries are stateless and can be made
in any order, including rejected solver trials.

The synthetic three-hour fixture in `tests/fixtures/weather/synthetic_try.dat`
requires no DWD data. `uv run --locked pytest tests/test_weather.py` checks
conversion, half-hour interpolation, day/year boundaries, malformed data,
duplicates, missing hours (including edges), CSV round trip and independent B/D
energy conservation over irregular subhour partitions. Only the Python import
function's explicit `expected_hours` parameter permits a shorter January prefix
for small fixtures; the CLI always requires a full year.

### Follow-up when weather is connected to the simulation

The current thermal-loop runtime uses constant inputs; this change adds no weather
scenario binding. Provider energy conservation does not establish solver energy
conservation across discontinuities. When the runtime first consumes weather,
add a PathSim integration regression driven by a synthetic stepped B/D profile:

- Compare integrated irradiance against `sum((B + D) * 3600)` with steps initially
  straddling an hour and with rejected adaptive trials.
- Inspect accepted steps and RK stage evaluations at the boundary, including the
  endpoint's right-continuous value; merely capping maximum dt to one hour does
  not guarantee alignment or correct stage quadrature.
- Use PathSim's scheduling/events to land on each transition and establish how
  the left interval's endpoint stage and the next interval's initial stage are
  handled. Do not shift provider timestamps by an epsilon to mask this issue.
- Define the adapter's terminal-time policy, since the provider's final endpoint
  is outside its half-open coverage, and verify conservation and tolerance
  independently of step-recording checks.
