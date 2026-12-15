# Tempelhof: two solar fields, direct supply and existing buffer

The second executable variant builds on [Task 1](tempelhof_solar_70.md):
[`tempelhof_direct_buffer.yaml`](../tests/fixtures/tempelhof_legacy/scenarios/tempelhof_direct_buffer.yaml).
It compares **direct solar supply and the existing buffer together**. It does
not isolate the contribution of either change. The Solites comparison reference
is **70.7%**, from fifth-year operation; these runs cover the first TRY year.

The `tempelhof_solar_70` entry point uses the single combined-field variant
with the existing buffer, retaining its current ten-layer PTES and initial
temperatures. This `tempelhof_direct_buffer` entry point retains two fields. Statements below about
identical Task-1 boundaries and the comparison commands describe the historical
single-store baseline; use saved matching baseline artifacts for that comparison.

## Plant and control assumptions

### Current variable-flow configuration (2026-12-07)

`tempelhof_direct_buffer` now uses **ten PTES layers**. Its scenario embeds
the complete water and 10 × 10 soil profiles from
`results/tempelhof_solar_70/year-5/restart_state.yaml`, without interpolation
or resetting the soil. The 15 m³ buffer retains its separate 50 °C initial
condition. The older five-layer initialization and fixed-flow results below
describe the historical comparison, not this new starting point.

Each field has configurable `routing.field_flows` bounds: existing
**0.15–1.092715 kg/s**, new **1.9–13.907285 kg/s**. These provisional minima
are control assumptions, not measured pump limits. Maximum bounds may not exceed
the plant's pump capacities. Omitting a field's bounds retains legacy fixed
flow. For the linear collector model, the highest feasible flow is
`min(maximum_flow, Q / (cp * (required_temperature - return_temperature)))`.
If that is below minimum flow, the path is unavailable. The 90 °C cap still
applies. This model has no collector inertia, pump electricity or hydraulic
pressure solution; reducing flow does not change its inlet-based efficiency.

Direct delivery takes priority while demand remains, with at least **2 K**
above network supply. Remaining field area can charge only its assigned store:
existing field → buffer, new field → PTES. Charging requires **5 K** above
the receiving temperature, including the PTES upper injection layer. A running
path uses these base margins; a stopped path requires an additional **2 K**
startup reserve. Both paths share the field pump's selected flow per area;
direct operation fixes the flow when both paths run. Unused field fractions
are curtailed/bypassed in the ideal parallel exchanger reduction. Thus the
reported full-field flow command stays within its bounds whenever enabled.
Mode state commits only with an accepted PathSim interval, and resets on a
fresh simulation. The outlet observations are model-based potential values,
not physical sensor readings from a stopped field.

`solar_control.csv` records the full-field flow command, each active mode's
full-field equivalent flow and potential outlet temperature. Values at an
accepted endpoint describe the preceding interval; initial commands are zero.
`thermal_dispatch.csv` continues to provide interval-mean heat powers.

Reproduce the short synthetic acceptance run through the YAML CLI:

```bash
uv run --locked --extra tes-1d python scripts/check_tempelhof_solar_control.py
```

The five-hour run retains the current PTES water/soil state and uses explicit
synthetic 20 °C air, 60/45 °C network boundaries, 100 kW demand in hours 1, 2
and 5, and irradiance `[800, 250, 250, 140, 0] W/m²`. It writes its executable
scenario and `check.json` under
`results/tempelhof_direct_buffer/control-check/`.
At 250 W/m² with demand, existing-field flow falls to **0.300 kg/s** and
new-field flow to **3.411–3.812 kg/s**. Together they still deliver
**100 kWh directly in that hour**. Without demand at 250 W/m², the buffer
receives **17.287 kWh** and PTES **249.455 kWh**. At 140 W/m² both charging
paths and pumps remain off. The complete system residual is **0.0012 J**
against a **63.28 J** tolerance; all water, soil, network and interface gates
pass. This is a control and conservation check, not an annual comparison or
an assessment of temporal/spatial accuracy.

### Historical fixed-flow setup

The PTES design, initial five-layer profile, 500 kW water-side pellet rating,
weather, south/30° irradiation, hourly reconstructed load and supply/return
boundaries are identical to Task 1. Both variants now use the same transient
soil model and **U = 0.15 W/(m² K) against TRY air for lid plus top side strip**;
see the [loss assumptions](tempelhof_solar_70.md#plant-and-losses). The fixed
PTES UA has been removed. Soil starts at 10 °C and its far boundary stays at
10 °C; air uses the weather binding.
Gross collector area is retained: existing
220 m² and new 2,800 m², separately modeled at 0.90 aperture/gross, hence
**198 and 2,520 m² aperture**. Both fields retain eta0=0.78 and
linear loss coefficient 3.5 W/(m² K). Nominal 15 kg/s collector flow is split
in proportion to gross area (1.092715 / 13.907285 kg/s). Different historical
field orientation or collector coefficients are not inferred.

The existing **15 m³** buffer uses the existing `MixedWaterTank` model, with
water density 1,000 kg/m³ and cp 4,180 J/(kg K). Assumed UA is **15 W/K**,
surroundings **20 °C**, initial temperature **50 °C**. These are uncalibrated
assumptions, separate from the PTES's air and transient soil boundaries. Buffer and PTES
storage branches each permit up to 8 kg/s discharge. The buffer's additional
initial heat inventory is reported separately from collected heat.

The plant selects the dedicated `solar_routing: direct_buffer_ptes` valve and
heat-exchanger assembly. Its declared water loops identify each field's storage
receiver and each storage discharge branch. The assembly adds ideal network
heat exchangers and bypasses: it is a reduced hydraulic topology with explicit
branch roles, not a pressure or general junction solver. Constant-property water,
zero exchanger approach temperature, no collector inertia, no pipe losses and
no pump electricity remain idealizations. There is no heat pump.

[`controls_tempelhof_direct_buffer.yaml`](../tests/fixtures/tempelhof_legacy/controls_tempelhof_direct_buffer.yaml)
owns the routing assumptions:

| Assumption | Configured value |
| --- | ---: |
| Collector outlet above network supply for direct delivery | 2 K |
| Collector outlet above receiving storage temperature for charging | 5 K |
| Storage outlet above its current network return for discharge | 2 K |
| Collector/storage solar admission limit | 90 °C |
| Maximum pellet supply temperature | 80 °C |

Absolute temperatures in schema 0.2 use °C; runtime values use K. Temperature
differences use K. Storage design and losses belong to plant YAML; initial
states, surroundings and forcing belong to scenario YAML.

## Dispatch and physical reduction

1. Existing field supplies current demand directly if its potential outlet
   reaches the network setpoint plus the direct margin. Its available remainder
   can charge only the buffer, subject to the receiving temperature difference.
2. New field supplies only demand left after existing-field direct heat. Its
   available remainder can charge only the PTES, subject to the upper receiving
   layer's temperature difference. The sum of both direct powers never exceeds
   demand. Below direct-supply temperature, both fields may still charge their
   colder storage. Unsuitable or excess collector power is curtailed.
3. After direct delivery, the remaining network branch passes the buffer
   exchanger, then the PTES exchanger, then the pellet reheater. A storage below
   supply temperature may preheat return water; the available temperature lift
   and remaining network flow limit its power. The second exchanger sees the
   already warmed return. Equal-temperature stores cannot supply the same
   temperature lift twice. The pellet heater supplies remaining power up to its
   rating, only on the network side. Any shortfall is explicit unmet demand.

Direct operation is evaluated from network return, storage charging from the
respective storage withdrawal. Both modes share field area and proportional
flow: a direct allocation fraction `f = Q_direct/Q_direct_full_field` leaves
only `1-f` for charging at the storage operating point. Thus no full field is
credited twice and a hot buffer cannot block network-direct operation. This
assumes ideal parallel collector/exchanger branches without mixing penalties.
Each zero-capacity potential outlet follows the existing linear collector
model at nominal flow per area and is capped at 90 °C. Ideal exchangers
redistribute admitted power. The PTES upper charge inlet is at least 5 K above
the receiving layer and its flow is capped at nominal solar flow.
This variant uses continuous ideal valve admission, replacing Task 1's sampled
solar-pump switching as part of the combined hydraulic/control change. It does
not claim an independent measured sensor temperature when the field is off.

PathSim owns intervals and hourly events. Irradiation and hourly demand are
held without interpolating hourly irradiation; outdoor temperature is evaluated
at each interval start. The configured maximum interval is **75 s**. TES-1D
retains its own stability substeps and conservative solved outlet coupling.
Buffer controller observations use the committed interval-start state, and
available interval energy caps charging/discharging. The mixed model's exact
constant-power/UA solution advances its temperature. Buffer state, PTES state
and all heat integrals commit together only after an accepted PathSim interval.
Rejected trials discard both candidates. Refinement is still required to assess
this held-control approximation; conservation alone is not temporal accuracy.

## Reproduction

Use the prepared Task-1 weather and load; preparation is shared:

```bash
uv run --locked python scripts/prepare_tempelhof_solar_70.py
uv run --locked enersyslab validate tests/fixtures/tempelhof_legacy/scenarios/tempelhof_direct_buffer.yaml
uv run --locked --extra tes-1d enersyslab simulate tests/fixtures/tempelhof_legacy/scenarios/tempelhof_direct_buffer.yaml --output results/tempelhof_direct_buffer/final-year-1
uv run --locked python scripts/compare_tempelhof_direct_buffer.py results/tempelhof_solar_70/year-1 results/tempelhof_direct_buffer/final-year-1
```

The comparison rejects differing weather/solar/load hashes, PTES designs,
initial profiles, durations, failed energy gates or differing integrated loads.
It writes `comparison.json`, `comparison.md` and `ptes_comparison.png` with
annual non-boiler network heat, pellet heat, solar share, PTES inventory/losses
and temperature trajectories. A Task-1 saved run may be reused when those
checks pass. No private source data or large generated traces are added to Git.

The second variant exports:

- `ptes.csv`: accepted times/dt, all PTES layers, mean/port temperatures,
  storage/interface accounting, buffer temperature and all routed heat integrals.
- `buffer.csv`: temperature and separate charge, discharge and loss integrals.
- `thermal_dispatch.csv`: accepted-interval mean W for existing/new direct heat,
  existing/new storage charging, buffer/PTES discharge, pellet, demand,
  delivered/unmet heat, losses and curtailment. The initial row has zero powers.
- `routing_summary.json`: separated annual MWh, PTES initial/final profiles and
  temperature extrema, buffer inventory change and non-boiler network share.
- `energy_balance.json`: buffer, PTES, network and whole-system conservation;
  accumulated absolute PTES interface error; per-interval direct-demand cap and
  nonnegative-power gates. Failed gates cause a nonzero simulation CLI exit.
- `manifest.json`: normalized configuration and original input/source/lock hashes.

Numerical conservation tolerance is **1e-3 J + 1e-8 × energy scale**. This is
separate from model accuracy. The direct-cap/nonnegative gates allow 1e-5 W for
subtracting large cumulative floating-point energies. Solar network heat is
reported as delivered minus pellet heat, including initial storage inventory;
there is no solar-origin tracer. A higher share is not proof of fifth-year
cyclic operation or validation against Solites.

## Synthetic acceptance

`tests/test_solar_routing.py` checks direct priority and the combined load cap,
charging below network temperature, buffer-before-PTES discharge, temperature
limits, serial preheating, pellet-only supply with cold storage and no sun,
separate storage/system balances and deterministic reset. A full YAML run uses
hourly radiation events and genuine PathSim backtracking to verify that rejected
trials preserve both stores and cumulative heat. Fixtures use synthetic data.

## Executed annual comparison (2026-12-06)

**Historical comparison with PTES UA = 700.782861 W/K in both variants.**
Both used cylinders of height 7.45 m. The annual results below predate the
change to frustum geometry and transient ground losses. Both annual runs must be repeated
before reporting results for the current configurations.

The Task-1 saved annual run was reused after verifying identical weather,
solar and demand hashes, PTES design/initial profile and duration. The second
variant completed 31,536,000 s with 420,480 accepted 75 s intervals. Both
supply **1,289.000 MWh** with **zero unmet heat**. Both pass their conservation
gates. No parameters were adjusted to force agreement with 70.7%.

| Quantity | Task 1 | Direct + buffer | Difference |
| --- | ---: | ---: | ---: |
| Non-pellet network heat / MWh | 611.811 | 587.221 | −24.590 |
| Pellet heat / MWh | 677.189 | 701.779 | +24.590 |
| Non-pellet share / % | 47.464 | 45.556 | −1.908 percentage points |
| PTES losses / MWh | 289.579 | 285.532 | −4.046 |
| PTES inventory change / MWh | −24.371 | −22.277 | +2.094 |

**Solites reference: 70.7%.** The new variant is 25.144 percentage points
below this reference. The joint topology/control change does not improve the
solar-network share in this model. Separate field operating points, prescribed
collector flow, temperature-compatible upper charging and changed admission
jointly affect admitted production; this is not an isolated buffer benefit.
The model remains uncalibrated, with a first-year inventory boundary rather
than Solites's fifth-year cycle.

| Separate heat path | MWh |
| --- | ---: |
| Existing-field direct network heat | 60.263 |
| New-field direct network heat | 19.363 |
| Existing-field buffer charging | 37.178 |
| New-field PTES charging | 737.978 |
| Buffer discharge to network | 32.872 |
| PTES discharge to network | 474.723 |
| Pellet heat to network | 701.779 |
| Buffer losses | 4.472 |

Buffer inventory changes by −0.166 MWh (50.000 → 40.478 °C).
Direct plus stored network heat equals the reported 587.221 MWh solar proxy;
solar provenance is not tracked through either initial inventory.

The final PTES profile, top to bottom, changes from Task 1's
**[48.592, 48.592, 48.591, 48.319, 47.412] °C** to
**[49.232, 49.232, 48.935, 48.174, 46.791] °C**.
The new variant's mean ranges from **47.623 to 67.488 °C** during the year.
Its end-of-year mean is 48.473 °C, versus Task 1's 48.301 °C. These boundary
values accompany the full mean/top/bottom trajectory plot in
`results/tempelhof_direct_buffer/comparison/ptes_comparison.png`.

An additional full year at 150 s passes all conservation gates. Against 75 s,
all separated heat/inventory differences pass **0.01 MWh + 0.5% of the fine
result**; the largest difference is PTES charging, **0.063709 MWh**. Maximum
PTES layer difference is **0.005088 K** and buffer difference **0.066085 K**,
both below **0.25 K**, using linear interpolation onto fine accepted times.
This supports temporal resolution of this comparison, while spatial sensitivity
and calibration against the real installation remain open. The local numerical
assessment is `results/tempelhof_direct_buffer/refinement_150_75.json`;
`refinement-150.yaml` records the coarser executable entry point.

Verification: **536 tests passed**, Ruff lint and format checks passed. Both
project scenarios and the synthetic thermal-loop YAML validate. The synthetic
thermal-loop and the second variant execute through the YAML CLI with passing
balances; the second variant's ordinary plot CLI also succeeds.
