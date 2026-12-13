# Coupled solar A/C comparison (C2c)

C2d follow-up: the current branch resolves the baseline failures below and adds
an explicit 0.001 K algebraic group tolerance. Failure descriptions in this README
refer to the original C2c commit. See the [German C2d report](../../docs/modular_coupling_c2d.md)
for complete weeks, unchanged physical/controller inputs, conservative explicit
coupling and reproduction commands. `scripts/check_modular_coupling.py` provides
bounded `short`, `week` and `seasonal` comparisons through the same YAML builder.

This directory reuses the C2b YAML builder, without a Python reference plant.
`plant.yaml` fixes the same physical installation for both controllers:
200 m² aperture, provisional Solar-70 quadratic coefficients (0.78, 3.5, 0.015),
100 m³ / six-layer implicit TES, 50 m supply and return pipes each at
0.3 W/(m K), constant pipe ambient 20 °C. TES losses remain zero in this
bounded builder. The independent consumer requests 15 kW at 65 °C supply,
40 °C minimum return and 0.4 kg/s. Initial TES profile is 65–40 °C.
The solar receiver requires 70 °C; both controls target a further 5 K reserve,
cap the source at 95 °C and use identical 0.05–2 kg/s limits and 75 s ticks.

`scenario_template.yaml` is a validated synthetic input template, **not weather
for a yield forecast**. Offline preparation replaces its input list with existing
local Tempelhof weather for July 12–18 (fixed MEZ, abstract non-leap year).
It creates four ordinary, self-contained scenario entry points, sharing the
checked-in plant and controls. A and C differ only by their controller variant;
the 30 s check changes only the maximum communication step. No parameter tuning
or additional weather-week simulation is performed.

Run from the repository root, with the original prepared local files available:

```bash
uv run --locked --extra tes-1d python scripts/compare_solar_tes.py prepare \
  --weather-dir data/weather/schloss_tempelhof/dwd_try/prepared/TRY2015_Jahr \
  --output results/c2c/inputs
uv run --locked --extra tes-1d enersyslab validate-modular results/c2c/inputs/a_75.yaml
uv run --locked --extra tes-1d python scripts/compare_solar_tes.py run \
  --inputs results/c2c/inputs --output results/c2c/measurements.json --repeats 3
uv run --locked --extra tes-1d python scripts/compare_solar_tes.py diagnose \
  --inputs results/c2c/inputs --output results/c2c/root_diagnosis.json
uv run --locked --extra tes-1d python scripts/compare_solar_tes.py run \
  --inputs results/c2c/inputs --output results/c2c/common_prefix.json \
  --duration-s 36150 --repeats 1
```

**Known study result:** all full-week attempts fail the existing algebraic
convergence gate. The measurement command saves accepted-prefix metrics,
failure diagnostics and work counts, continues the remaining repetitions, and
returns exit status 1 when any run fails. It never silently exports a failed
week as a successful yield. The `diagnose` command probes alternative algebraic
initial guesses at those failures; it does not resume or repair a simulation.
The matched-prefix command succeeds, but covers only the first 10 h 2 min 30 s.

Each generated entry point also works with the existing CLI, reproducing the
failure (for example `enersyslab simulate-modular results/c2c/inputs/a_75.yaml
--output results/c2c/cli-a`). Full-week execution remains blocked; use the
measurement tool to retain accepted-prefix diagnostics.

Preparation preserves hourly POA means exactly. It samples the existing linearly
interpolated temperature offline at the midpoint of each 300 s held interval.
The 30 s check retains this identical input series and the same 75 s controller
ticks (therefore typical actual steps 30, 30, 15 s). Legacy south/30° POA is
used unchanged, with IAM=1. Source checksums and geometry are recorded; no
third-party weather rows are committed. Generated weather YAMLs and complete
failure inputs remain under ignored `results/`. Exported aggregate measurement
JSON omits individual source-weather samples.

Timing measures `Runtime.run()` including reset, accepted recording, light
measurement counters and conservation checks; excludes YAML loading, construction
and file export. The C1 harness's full rollback fingerprint callback is disabled
in these measurements: it retains growing full-history tuples quadratically.
Native PathSim execution and every physical acceptance gate remain enabled.
This timing therefore cannot be compared directly to the default CLI's audit
cost. Initialization outside the timer is excluded from work counts as well.

Useful solar heat is actual solar-circuit delivery to the headers (collector
heat minus both pipe losses). It includes direct load supply as well as storage
charging. TES charge/discharge are positive/negative **net actual TES port
exchanges per accepted interval**, not gross simultaneous solar/load circulation,
and do not trace the origin of heat. Consumer delivery includes initial TES
inventory. No external storage LTE estimator, ground losses, pressure solution,
pump electricity, collector inventory, dynamic warmup or complete Solar-70
routing exists in this reference.

See the [German report](../../docs/solar_tes_c2c.md) and its recorded measurements.
