# Tempelhof solar-70 reference scenario

This is a provisional model comparison, not a reproduction of the Solites
TRNSYS model or a calibration against measurements. Entry point:
[`tempelhof_solar_70.yaml`](../tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml).
The original operational scenarios and controls remain available unchanged.

## Pump roles and reduced heat paths

| Current component | Legacy alias | Meaning of mass flow |
| --- | --- | --- |
| `solar_pump` | unchanged | 15 kg/s upper bound and reference for charging split; active range 2.05–15 kg/s |
| `buffer_charge_pump` | `existing_pump` | 1.0927152317880795 kg/s reference for buffer share: divide by 15, about 7.285%; actual branch flow follows admitted storage flow |
| `buffer_discharge_pump` | `buffer_load_pump` | 8 kg/s upper bound for buffer discharge, limited by available heat and duty |
| `network_supply_pump` | `load_pump` | 8 kg/s design upper bound; active network circulation 0.5–8 kg/s, stopped without demand |

None of these Solar70 values prescribe constant actual circulation.
The routing controls' legacy `field_flows.new` key addresses the single
combined field. The plant loops declare the reduced assembly, rather than a
complete hydraulic pipe diagram. Solar-to-network, solar-to-buffer/PTES and
buffer/PTES-to-network transfers use ideal exchangers. The consumer exchanger
alone uses finite UA. Only the combined solar field charges the buffer;
network return, PTES and pellet boilers have no buffer charging connection.
Boilers reheat the network downstream of both store preheaters. Boiler-buffer
charging requires a separate model task with an explicit hydraulic connection
and its own charging enable.

Old component aliases remain accepted; a role cannot declare both names.
Saved native `existing_*`/`new_*` channels remain readable. New
`routing_summary.json` aliases state receiver/function directly:
`solar_buffer_charge`, `solar_ptes_charge`, `solar_direct`, `solar_network`
(all MWh). The last includes initial store heat and equals delivered minus
pellet heat. Legacy summary keys remain for existing reports.
`simulate` prints compact consumption totals and balance status; the complete
JSON checks remain in the output directory. Solar coverage divides this
network heat by requested heat, not delivered heat or collector yield.
`solar_thermal_demand_coverage_percent` stores this ratio; legacy
`solar_share_percent` keeps its delivered-heat denominator.
PV coverage requires PV consumption and electrical demand; this scenario
provides neither. Missing metrics and zero-denominator coverage are omitted.

## Active configuration: existing buffers and one combined solar field

The `tempelhof_solar_70` entry point now uses the existing
`direct_buffer_ptes` assembly and
[`controls_tempelhof_solar_70.yaml`](../tests/fixtures/tempelhof_legacy/controls_tempelhof_solar_70.yaml).
The **2 × 7.5 m³ existing buffers** are represented by one **stratified
15 m³ cylinder with five equal-height layers**. Provisional water height is
3 m; the inner diameter derived from volume and height is 2.523 m. This
replacement preserves volume and **total UA = 15 W/K**, rather than external
surface area. Ambient temperature remains 20 °C and all five layers initially
start at 50 °C, preserving initial heat inventory for comparison with the mixed
baseline. Charging enters at 3 m and exits at 0 m; discharge enters at 0 m and
exits at 3 m. These port locations and dimensions are assumptions pending
measurements. Upwind advection and water conductivity 0.6 W/(m K) are used,
without calibrated additional mixing. The two real vessels and their hydraulic
interconnection are represented by this single replacement cylinder.

Routing uses separate interval-mean bottom charging and top discharging
outlets. The five temperatures, top temperature, port temperatures and stored
energy are exported in `buffer.csv`; `restart_state.yaml` preserves the full
profile. Historical mixed-buffer results do not describe this configuration.

The existing 220 m² and new 2,800 m² gross collector areas are represented
by **one `collectors` component: 3,020 m² gross / 2,718 m² aperture**.
The shared field uses south/30° irradiation and `quadratic_collector` with
**provisional aperture-based** eta0 = 0.78, a1 = 3.5 W/(m² K),
a2 = 0.015 W/(m² K²). These are uncalibrated assumptions, not a certified
collector fit. Losses use `(Tin + Tout)/2 - Tambient`; outlet and useful heat
are solved together with `Q = m_dot cp (Tout - Tin)`. The declared reference
surface is aperture; coefficients and area must share that basis. No measured
IAM coefficient is available, so `iam_b0: null` explicitly assumes factor 1.
A future `iam_b0` enables the beam-only correction when prepared solar data
include beam/diffuse components and incidence angle (regenerate using the
regular offline solar preparation CLI; legacy total-only files assume IAM=1).
Nominal total flow is **15 kg/s**;
the combined variable-flow minimum is **2.05 kg/s**, the sum of the former
field minima. Startup and admission temperature margins are retained.

One collector operating point and one supply/return pipe pair serve direct
network delivery and both storage exchangers. The two **400 m** pipes retain
their provisional 0.3 W/(m K) and 10 °C surroundings. Direct network delivery
has priority. Remaining charging flow splits between ideal buffer and PTES
exchangers; their return streams mix before the common return pipe. The buffer
branch receives 1.092715 / 15 of charging flow, preserving its former design
share; all remaining flow serves the PTES. Both receivers must meet their
charging temperature margin at the common hot outlet. If the buffer is full,
blocks charging temperature admission or would exceed its interval energy cap,
it is bypassed and the common field is evaluated for the PTES alone. This is
an ideal exchanger reduction, without a pressure or exchanger approach model.

Buffer and PTES still preheat the network serially before pellet reheating.
For compatibility, saved `new_direct` and `new_collector` channels now refer
to the single common field; `new_charge` and `existing_charge` denote PTES
and buffer charging respectively. `existing_direct` is zero. No second
collector production is computed or credited. The separate
`tempelhof_direct_buffer` scenario retains its two-field assembly.

The current PTES retains its 10,500 m³ frustum, **ten layers**, transient-ground
parameters and **30 °C initial ground temperature**, with the far boundary at
10 °C. Initial water temperatures, top to bottom, are
**[48.4, 48.4, 48.4, 48.4, 48.4, 48.4, 48.3, 48.4, 47.8, 47.8] °C**.
Weather, demand, solver settings and heater design are retained.

Existing saved runs are unchanged. The earlier evaluated `tempelhof_solar_70`
run omitted the existing buffers and combined both fields. Its results do not
describe this extended configuration. A new annual run is required for updated
yields or solar fractions. The routed runtime exports `routing_summary.json`,
`thermal_dispatch.csv`, `buffer.csv` and separate conservation balances.
`scripts/report_tempelhof_solar_70.py` and the baseline input of
`scripts/compare_tempelhof_direct_buffer.py` remain tools for historical
single-store exports with `calendar_energy_report.json`.

### Quadratic collector acceptance

A short run uses the ordinary scenario entry point without editing its duration:

```bash
uv run --locked enersyslab simulate tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --duration 2d --output /tmp/enersyslab-quadratic-solar-70
```

The first two TRY days pass all exported energy balances, but do not admit solar
heat in this initial state. A separate three-hour synthetic CLI run using the
same combined-field plant admits 0.100 MWh directly, 0.052 MWh to the buffer and
0.678 MWh to PTES; collector/pipe closure residual is about 3.6e-6 J.
`tests/test_quadratic_collector.py` independently verifies mean-temperature curve
and enthalpy closure, zero flow, no irradiation, linear/lossless limits, IAM and
legacy-file fallback, per-field selection and reduced flow reaching its target.
These checks validate implementation, not annual yield or parameter calibration.

## Historical single-store reference and scope

The following parameter discussion and results document the earlier
single-store setup. For the active configuration, the section above and the
linked YAML files take precedence, including layer count and initial states.

Source: Solites, *Transformationsplan Schloss Tempelhof, Zwischenergebnisse*,
28 April 2025, printed slides **5, 6, 27–30**. In the supplied PDF the latter
four are PDF pages 24–27; printed slide numbers are used here. The private
presentation is intentionally not distributed. Only the numerical assumptions
needed for this requested comparison are transcribed.

- Slide 5: 1,289 MWh/a network demand based on DWD TRY2015; supply mostly
  60 °C, return roughly 45–55 °C.
- Slide 6: two 250 kW pellet boilers; the illustrated heat pump, buffer stores
  and hydraulic details are not introduced into this existing-topology run.
- Slide 27: 10,500 m³, 7.45 m water height, square inverted pyramid frustum,
  52 × 52 m top and 21 × 21 m bottom. New double-glazed flat-plate field:
  2,800 m² gross, south/30°. The 4 m horizontal extension of lid insulation
  shown there cannot be represented by this model.
- Slide 28: total 3,020 m² gross (including 220 m² existing field), collector
  yield 1,367 MWh, losses of STES plus connecting pipe 452 MWh, inventory
  increase 4 MWh, solar network injection 911 MWh, pellet heat 378 MWh,
  demand 1,289 MWh and solar fraction 70.7%.
- Slides 29–30 explicitly show the **fifth simulation year**, with a nearly
  repeating storage cycle. This scenario executes **one TRY year**, initialized
  with an approximate profile read from the beginning of slide 30. It has no
  four-year warmup and must not be labelled a fifth-year result.

## Plant and losses

The `stratified_water_1d` model now uses **TruncatedPyramidGeometry**, a square
inverted frustum with **52 m top side, 21 m bottom side and 10,500 m³ volume**.
The nominal 7.45 m water height would give 10,521.88 m³. As requested, volume
takes precedence: `h = 3*10500/(52² + 52*21 + 21²)` gives
**7.434505546377154 m**. The YAML records this height and asserts 10,500 m³;
validation derives volume from the dimensions and rejects conflicting values.
The five layers have equal height and unequal volume. Upper/lower shared
connection heights are the adjusted water height / 0 m;
solar bottom-to-top and house top-to-bottom connections, house mixing/bypass,
sampled solar pump and downstream pellet reheating retain the existing graph.

Loss assumptions are **not Solites material properties**. The active YAML
uses `transient_ground`, replacing the earlier lumped 389/400 W/K estimate.
There is no fixed total storage UA. The user-approved first-run compromise
sets `upper_side_boundary: air`: the **lid and uppermost side strip** use
**U = 0.15 W/(m² K)** against the interpolated hourly TRY outdoor temperature.
The upper strip therefore shares the lid's U-value and responds to air without
soil delay. This is an explicit near-surface approximation whose extent depends
on the number of water layers. With five layers the strip is the upper
**1.486901109 m** of water height.

| Surface | Area (m²) | Active boundary |
| --- | ---: | --- |
| Lid | 2704.000000 | TRY air, U = 0.15 W/(m² K) |
| Uppermost sloping side strip | 672.502125 | TRY air, same U, no soil delay |
| Deeper sloping sides | 1837.347320 | Transient soil |
| Floor | 441.000000 | Transient soil |

The air-exposed area is **3376.502125 m²**, with conductance
**506.475319 W/K** (405.6 W/K lid plus 100.875319 W/K upper strip). This is
only the air branch, not the combined storage loss coefficient. Side area uses
`2*(52+21)*sqrt(h² + ((52-21)/2)²) = 2509.849445 m²` at the adjusted height.
The lower **2278.347320 m²** exchange heat with the local ground temperatures.
For all sides to use soil instead, select `upper_side_boundary: ground`.

The following soil values were explicitly approved as **provisional,
uncalibrated assumptions**, because site-specific values are not available in
the cited Solites/Kübler material:

| Soil parameter | Value |
| --- | ---: |
| Conductivity | 2.0 W/(m K) |
| Density | 2000 kg/m³ |
| Specific heat | 800 J/(kg K) |
| Volumetric heat capacity | 1.6 MJ/(m³ K) |
| Wall-to-far-field distance | 10 m |
| Ground cells per active water-layer chain | 10, each 1 m thick |
| Cold-start soil temperature | 10 °C |
| Fixed far-field soil temperature | 10 °C |

Only the soil starts at 10 °C; only its far boundary stays at 10 °C. Soil cell
temperatures evolve during operation and can return heat to colder water.
The top strip has no active soil chain in the selected approximation. Lower
side segments use their local water-layer temperature; the bottom segment and
floor share a chain under the same homogeneous-material assumptions.

To initialize another year with the previous year's final water and soil
temperatures, use the exported `restart_state.yaml` together with the original
scenario:

```bash
uv run --locked enersyslab simulate tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml \
  --initial-state-from results/tempelhof_solar_70/year-1 \
  --output results/tempelhof_solar_70/year-2
```

The flag also accepts the YAML file itself and works with `validate`.
The complete water profile is top to bottom; each row of
`ground_temperatures_deg_c` belongs to the corresponding water layer, with
ground cells ordered from the wall towards the far field. Water and soil need
separate initial values because their temperatures evolve independently and
their grids have different dimensions (here 5 water cells and 5 × 10 soil
cells, including the inactive top row). Both profiles are imported together.
Time, forcing calendar, controller state and energy counters start afresh.
Layer-count errors print the saved profiles for manual interpolation.

In `ptes.csv`, `layer_0_temperature_k` through `layer_4_temperature_k` contain
the water profile in Kelvin. Ground-enabled traces additionally contain
`ground_near_wall_<index>_temperature_k`, but only `restart_state.yaml` saves
all soil cells. Older CSV traces without ground channels cannot reconstruct
a missing soil profile.

The adapter extends the pinned TES-1D RC ground formulation to map surfaces
explicitly and use half-cell resistances at water and far-field boundaries.
With 1 m cells, internal resistance is **0.5 m² K/W**, each boundary half-cell
resistance **0.25 m² K/W**, and cell heat capacity **1.6 MJ/(m² K)**. The
total heat-conduction path is exactly 10 m. Its explicit RC positivity limit
is **266666.667 s**; scenario validation checks the maximum step against it,
and the existing 75 s coupling interval is retained. Exchange uses the same
flux for the water and soil energy updates, including rejected-step rollback.

Air temperature uses the existing TRY midpoint/linear interpolation convention,
sampled at each committed interval start and held for that trial interval;
hourly irradiation treatment is unchanged. The air binding never overwrites
the soil far boundary. Each soil chain has constant surface area, with no
lateral soil coupling, groundwater advection, extra lining resistance, moisture
model, thermal bridges or connecting-pipe losses. These are limitations of the
first-run model, not claims about the construction.

For reference only, the earlier steady surface assumptions (lid 0.15 and
sides/floor 0.10 W/(m² K)) would give 700.684945 W/K; those coefficients and
the lumped 400 W/K are not used in the active transient configuration.

Effective vertical water conductivity
3.315 W/(m K), constant water density 1,000 kg/m³, cp 4,180 J/(kg K), upwind
advection and the existing TES-1D buoyancy assumptions are retained. The Solites
452 MWh includes a connecting pipe, so it is a broader loss boundary.

The initial layer temperatures, **top to bottom**, are
**54, 51.5, 50, 48.5, 47.5 °C**. These are assigned to the five equal-height
frustum layers, with larger water inventory in the warmer upper layers. They
approximate the seven plotted temperatures at the start of slide 30; they are
not a measured profile or an exact remapping of the TRNSYS geometry. Reusing the
same five temperatures does not preserve the old cylinder's initial heat
inventory. Mean temperature and inventory account for the unequal volumes.
Water inventory is
reported relative to **0 °C**; changing this energy datum does not change ΔE.

## Equivalent collector and auxiliary heater

The new 2,800 m² and existing 220 m² gross areas form one field of **3,020 m²**.
Assume aperture/gross = **0.90** for both, giving **2,718 m² aperture**. Both
are assigned south/30° in this replacement; the actual existing field geometry
and individual collector characteristics are not known from the selected slides.
The existing simple model coefficients are retained as explicit assumptions:
optical efficiency **0.78** and linear loss coefficient **3.5 W/(m² K)**,
both on aperture area. The gross-area equivalents are 0.702 and
3.15 W/(m² K). The model uses inlet water temperature in
`max(0, A_ap * (eta0*G_POA - a1*(T_in-T_air)))`; no quadratic loss, incidence
angle modifier, glycol/heat exchanger or collector thermal capacity is modeled.
These are illustrative equivalent coefficients, not a certified double-glazed
collector specification. Yield is actual admitted heat after the existing
90 °C temperature taper and temperature-compatible solar-pump admission;
uncollected potential heat is not included.

Solar nominal flow is 15 kg/s; house maximum flow is 8 kg/s with the existing
supply assembly. The current YAML selects **two separate 250 kW water-side
pellet boilers** (`boiler`, `boiler_2`) with `pellet_boiler_dynamic` and a
`pellet_cascade` controller. Provisional assumptions per unit are 75 kW minimum,
600 s startup, 18 MJ fuel per complete start, and efficiency interpolated from
0.80 at minimum to 0.88 at nominal load. Restart hysteresis is 5 kW; follower
on/off hysteresis is +10/−20 kW relative to the lead rating. These operating
parameters require manufacturer/site calibration. Boilers reheat only the
network downstream of solar and storage; they cannot charge either store.
Startup and below-minimum shortages appear as unmet heat. Pump electricity,
boiler standby loss and post-purge are absent. No heat pump is present.
See the [six-hour acceptance and per-boiler balances](../examples/pellet_cascade/README.md).
Historical annual tables below predate these dynamic-boiler parameters and
must not be treated as results of the updated configuration.

## Provisional load and temperature boundaries

The grey network-demand bars on slide 29 were read to approximately ±2 MWh:
**183, 171, 145, 107, 75, 39, 32, 32, 74, 105, 148, 177 MWh** (Jan–Dec).
Their sum is 1,288 MWh; every month is scaled by **1,289/1,288**. The aggregate
inputs and all shaping constants are stored in
[`inputs/tempelhof_solar_70.yaml`](../projects/schloss_tempelhof/inputs/tempelhof_solar_70.yaml).

Within each month, hourly weight is
`40 kW + 12 kW/K * max(15 °C - T_TRY_hour, 0)`; normalize these weights to
that month's scaled energy. This is a preliminary synthetic reconstruction;
no original hourly load series or daily occupancy schedule is inferred.
Hourly supply setpoint is **60 °C**. Return reference is
`clip(55 - max(15 - T_TRY_hour, 0)*10/27, 45, 55) °C`: warmer return in
summer, lower in cold weather, approximating the range in slide 5.
Actual supply/return remain results of house delivery, flow and boiler limits;
unmet heat is reported rather than silently increasing auxiliary capacity.

TRY temperature interpolation and irradiation treatment are unchanged: demand
uses the prepared hourly midpoint temperature offline; runtime weather
interpolates temperature and holds the hourly interval-mean plane irradiance.
The solar transposition uses the existing NOAA-midpoint/isotropic method,
site 49.12812418° N / 10.20565679° E, albedo 0.2, south/30°, fixed MEZ, no DST.
Prepared weather and original TRY metadata remain local and unmodified.
Preparation records source/config/script/data hashes alongside the load CSV.

## Reproduction and outputs

From the repository root, with the local TRY2015 prepared weather available:

```bash
uv run --locked python scripts/prepare_tempelhof_solar_70.py
uv run --locked enersyslab validate tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml
uv run --locked --extra tes-1d enersyslab simulate tests/fixtures/tempelhof_legacy/scenarios/tempelhof_solar_70.yaml --output results/tempelhof_solar_70/year-1
uv run --locked python scripts/report_tempelhof_solar_70.py results/tempelhof_solar_70/year-1
uv run --locked enersyslab plot results/tempelhof_solar_70/year-1
```

Prepared load and south/30° solar files are generated next to the local TRY
weather, under the existing Git ignore rule. Neither hourly site-derived data,
private PDF, native large traces nor generated figures are distributed.
`ptes.csv` retains actual accepted times, step sizes, layer temperatures and
cumulative energies. Component CSVs record actual interval flows, temperatures,
setpoints and powers. `calendar_energy_report.json` provides annual/monthly
energies and boundary layer profiles; `energy_balance.json` preserves the
existing storage, demand, interface and total-system acceptance tolerances.
The ground energy balance is an additional mandatory gate. Air losses,
water-to-ground transfer, ground inventory change and signed far-field loss
are separate cumulative J channels in `ptes.csv`, alongside near-wall soil
temperatures and the used air/far temperatures. The inactive top soil row
retains its initial temperature and contributes no energy. Each accepted
step records the actual interval time and size as before.

Each stratified export writes `restart_state.yaml`. Copy its `initial_state`
mapping into a schema-0.2 scenario to reuse the final water profile and the full
ground temperature matrix (plus buffer temperature for the direct/buffer
variant). Use `ground_temperatures_deg_c` instead of the uniform
`ground_temperature_deg_c`; specifying both is rejected. Matrix rows follow
water layers top-to-bottom, columns run wall-to-far-field; with the selected
air-side approximation row 0 is inactive. This warm start resets energy
counters and TRY time to zero, while preserving physical temperatures. It
does not declare cyclic convergence or resume PathSim's internal solver state.

Physical checks are exported separately. The configured maximum coupling
interval is **75 s**. Conservation alone is not spatial convergence or site
validation; the existing integrated validation suite remains a separate gate.

Admitted collector heat and **non-boiler network heat = delivered − pellet**
are reported separately. The latter is a solar-network proxy in this isolated
backup topology, but includes initial storage heat: no origin tracer proves
that every joule was collected during this particular year. Report initial/final
inventory, losses and ΔE alongside it. The comparison must not conflate admitted
collector production with useful network delivery.

## Reference run results

**Historical cylinder run with UA = 700.782861 W/K and height 7.45 m.**
The results below and the existing local `year-1` artifacts predate the geometry
and loss changes; they do not describe the current configuration. No new
simulation results are reported for the current frustum.

One TRY year from the stated initial profile; Solites reports its fifth year. All energies below are MWh.

| Quantity | This run | Solites | Difference |
| --- | ---: | ---: | ---: |
| Admitted collector heat | 877.019 | 1367.000 | -489.981 |
| Non-boiler network heat (solar proxy) | 611.811 | 911.000 | -299.189 |
| Pellet heat | 677.189 | 378.000 | +299.189 |
| Storage losses (reference includes connecting pipe) | 289.579 | 452.000 | -162.421 |
| Inventory change | -24.371 | 4.000 | -28.371 |
| Requested network heat | 1289.000 | 1289.000 | -0.000 |
| Delivered network heat | 1289.000 | — | — |
| Unmet heat | 0.000 | — | — |

Non-boiler network heat = delivered minus isolated boiler heat; includes initial PTES inventory; no solar-origin tracer.

Layer order is top to bottom; sensible water inventory uses 0 °C as datum.

- Start: layers [54.000, 51.500, 50.000, 48.500, 47.500] °C; inventory 613.241 MWh.
- End: layers [48.592, 48.592, 48.591, 48.319, 47.412] °C; inventory 588.870 MWh.

| Month | Load | Collector | Pellet | Non-boiler network | Loss | Unmet | ΔE store |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 01 | 183.142 | 30.327 | 148.155 | 34.987 | 20.541 | 0.000 | -25.201 |
| 02 | 171.133 | 27.872 | 160.936 | 10.197 | 18.121 | 0.000 | -0.446 |
| 03 | 145.113 | 119.541 | 94.978 | 50.135 | 21.354 | 0.000 | 48.052 |
| 04 | 107.083 | 127.867 | 35.511 | 71.572 | 22.100 | 0.000 | 34.195 |
| 05 | 75.058 | 158.000 | 0.644 | 74.414 | 25.314 | 0.000 | 58.272 |
| 06 | 39.030 | 112.849 | 0.000 | 39.030 | 26.214 | 0.000 | 47.604 |
| 07 | 32.025 | 99.880 | 0.000 | 32.025 | 28.580 | 0.000 | 39.275 |
| 08 | 32.025 | 76.074 | 0.000 | 32.025 | 30.243 | 0.000 | 13.806 |
| 09 | 74.057 | 68.130 | 0.000 | 74.057 | 28.374 | 0.000 | -34.302 |
| 10 | 105.082 | 24.762 | 0.000 | 105.082 | 26.587 | 0.000 | -106.907 |
| 11 | 148.115 | 14.493 | 77.287 | 70.828 | 21.659 | 0.000 | -77.995 |
| 12 | 177.137 | 17.225 | 159.679 | 17.458 | 20.492 | 0.000 | -20.725 |

Existing conservation and physical gates: **passed**.
ptes: storage residual 0.137085 J, system residual -7.72522 J, existing tolerance 46404 J.

Machine-readable monthly boundary profiles, balance details and hashes are retained in the local run directory.

The implied non-boiler share is **47.464%** of delivered heat, versus 70.7%
in Solites. The initial inventory contributes 24.371 MWh net during this run;
that contribution is much smaller than the 299.189 MWh useful-heat difference.
The first/fifth-year distinction alone therefore does not explain the gap
to the reference. The equivalent collector coefficients, temperature-compatible
charging at prescribed flow, simplified storage geometry/losses, reconstructed
load and omitted hydraulic/pipe details have not been calibrated to TRNSYS.
No parameters were tuned to force the three reference totals to match.

The run reaches exactly **31,536,000 s**, with **420,480 accepted 75 s intervals**
and no rejected attempts (420,481 native rows including initialization).
Solar pump actual running time is **727.167 h**. Absence of rejection in this
year does not replace the synthetic rollback tests. Storage mean starts at
50.300 °C and ends near 48.301 °C. All component enthalpy, house assembly,
connection and physical-limit checks pass in `physical_validation.json`.
The existing integrated operational acceptance suite has not been rerun for
this new parameter set; conservation is established, while numerical/spatial
sensitivity and field calibration remain limits on design conclusions.

Local artifacts are in `results/tempelhof_solar_70/year-1/`. The annual plot set
is in its `plots/` subdirectory. `reference_comparison.json` stores explicit
first/fifth-year labels, boundary states, reference deviations and report/input
manifest hashes. Tests use synthetic inputs only: **525 passed**, Ruff lint
and format checks pass, and the synthetic thermal-loop YAML validates and runs
with its energy balance passing.

The new field is connected through `solar_supply_pipe` (400 m) and
`solar_return_pipe` (400 m). Both use **provisional**, uncalibrated
`linear_loss_w_per_m_k: 0.3` and fixed `ambient_temperature_deg_c: 10.0`.
The stationary exponential pipe model neglects transport delay, thermal
inventory and pressure loss. Admission uses temperature **after** the supply
pipe; the return pipe changes collector inlet temperature. Direct and PTES
exchanger returns mix before the one shared return pipe.

Each run writes `solar_supply_pipe.csv` and `solar_return_pipe.csv` with
`inlet_temperature_k`, `outlet_temperature_k`, `mass_flow_kg_per_s`,
`loss_power_w` and `loss_energy_j` on accepted native times. The per-pipe
`routing_summary.json.pipes` entries contain `maximum_mass_flow_kg_per_s`,
`cumulative_loss_j` and `cumulative_loss_mwh`. These maxima describe the actual
run and duration, rather than nominal pump capacity; a short run does not
establish the annual sizing maximum. Pipe diameters remain unspecified.

### Calculated network return with an aggregate substation

Solar-70 now selects `aggregate_heat_substation` on `consumers`, keeping its
network ports, weather and hourly demand profile. Provisional exchanger design:
UA = 100 kW/K, secondary return = 35 °C, secondary capacity rate = 40 kW/K.
Primary circulation now uses a provisional 0.5–8 kg/s active range on the
existing load pump, with zero flow at zero demand. The station capacity at the
60 °C setpoint determines the smallest admissible flow. A held boiler request
covers the remaining temperature lift after solar/storage preheating; startup
and actual boiler limits determine the resulting supply and return. See
[the supply investigation and correction](solar70_supply_investigation.md).
These are uncalibrated assumptions. Actual primary return follows delivered
heat and flow; the demand CSV's old 45 °C return no longer fixes it.
`consumers.csv` exposes supply, return, flow, requested/delivered/unmet power and
finite-UA capacity. Existing routing energy channels retain their meaning.
The historical annual figures above predate this change and must be rerun
before drawing annual conclusions for this consumer model.

The original station-feedback acceptance below explicitly retains fixed
8 kg/s circulation to isolate return feedback. The variable-pump/cascade
acceptance is reproduced with `uv run --locked --extra tes-1d python
scripts/check_tempelhof_network_control.py`; its generated YAML scenarios and
traces are under `results/tempelhof_solar_70/network-control-check/`.
`consumers.csv` additionally records setpoint, temperature deficit, boiler
request and actual water heat. `routing_summary.json` separates
`unmet_heat_kwh` from `supply_below_setpoint_time_s`.

Synthetic acceptance uses the Solar-70 assembly with 48.4 °C uniform initial
PTES, a 20 °C buffer, zero solar radiation, 600 kW demand, 60 °C supply setpoint
and 75 s accepted intervals over 900 s. A fixed ideal 500 kW network boiler
is used to isolate the station feedback from generator startup dynamics.
Only secondary return changes:

| Secondary return | Primary return at first accepted interval | PTES heat | Delivered heat | Unmet heat |
| --- | ---: | ---: | ---: | ---: |
| 35 °C | 42.0574 °C | 53.0143 kWh | 150.0000 kWh | 0.0000 kWh |
| 45 °C | 48.0865 °C | 0.0000 kWh | 99.5969 kWh | 50.4031 kWh |

The higher calculated return closes the PTES discharge path through the existing
2 K admission margin. The bottom PTES layer ends at 48.2291 °C versus
48.3481 °C. Both runs pass PTES, buffer, network, system, interface and station
checks. Absolute system residuals are below 0.001 J; station enthalpy/transfer
residuals are below 1e-5 W. This demonstrates operational feedback and
conservation, without claiming annual calibration or discretization convergence.

Reproduce the synthetic YAML runs and exported evidence with:

```bash
uv run --locked pytest tests/test_substation.py --basetemp=/tmp/enersyslab-substation-acceptance
```

The integrated test generates both plant YAMLs, a scenario and small synthetic
weather/demand inputs under `test_yaml_integrated_return_ch0`, with separate
`run_35.0` and `run_45.0` output directories. It also checks repeated-run reset
and trial rollback. Independent unit cases verify a 50 kW fully served load,
a transfer-limited low supply, supply below the secondary return, and zero flow.
