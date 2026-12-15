# C4a: independent Solar-70 engineering reference configuration

The new [scenario](../projects/schloss_tempelhof/scenarios/solar_70_reference.yaml)
loads its own [plant](../projects/schloss_tempelhof/plants/solar_70_reference.yaml)
and [controls](../projects/schloss_tempelhof/controls/solar_70_reference.yaml).
These three files are the starting point for C4f integration. They use the existing
`plant-1` loader, schema 0.2 engineering units, registered components and routed
assembly. There is no runtime dependency on benchmark plant files. Existing C3
scenarios, benchmarks, acceptance evidence and numerical defaults are unchanged.

## Physical basis and assumptions

The normalized plant equals C3 variant E except for the stationary boiler
efficiencies. Both boilers retain 250 kW nominal power, 75 kW minimum power,
600 s startup and 5 kWh startup fuel energy. Setting both existing efficiency
endpoints to 0.90 produces a constant stationary efficiency throughout the
modulation range using the existing interpolation. Startup fuel remains a separate
loss; cycle efficiency including starts is therefore lower than 0.90.

The project design basis remains two pellet boilers, the aggregate 15 m³ existing
buffer, the 10,500 m³ PTES and 2,718 m² collector aperture area. This is inherited
project input, not independent verification of as-built equipment. The buffer is
`mixed_water_tank`, with UA 15 W/K and constant 20 °C surroundings. PTES geometry,
water/ground discretization, loss model, conductivity, ports and far-ground
boundary are unchanged. The two physical buffer vessels remain one mixed
inventory; stratification and vessel interconnection are not resolved.

Initial conditions are unchanged: buffer 50 °C, the inherited ten-layer PTES water
profile (48.4/48.3/47.8 °C), uniform ground 30 °C and both boilers off with no
remaining startup time. The existing scalar ground initializer replaces the
redundant uniform 10 × 10 array without changing the initial field. These are
comparison initial conditions, not a periodic steady annual state.

TRY2015 annual weather, south/30° solar preparation, heat-demand CSV, source paths
and timestamp conventions are retained. Data preparation stays offline; local
input files must be available as described in the
[project guide](../projects/schloss_tempelhof/README.md).

The constant 0.90 efficiency is the requested C4 engineering assumption, not a
measured combustion fit. Other provisional assumptions are retained: quadratic
collector coefficients and IAM=1, stationary pipe losses, prescribed flow limits,
ideal routing/exchangers, current consumer return law and current cascade policy.
The existing reduced topology preheats the network from the stores and reheats it
with boilers; it does not charge the buffer from the boilers. New hydraulics,
return characteristic, boiler control and collector characteristic are separate
C4 tasks. This configuration is not yet a calibrated Solites/TRNSYS reproduction.

## Numerical policy and interfaces

`numerical_profile: engineering` supplies the 300 s communication maximum;
there is no redundant explicit `max_dt_s`. Changing to `detailed` supplies 75 s.
The store execution group explicitly selects variant-E external PTES coupling,
`nonlinear_solver: production` and the existing strict `1e-10 K` temperature
tolerance. Network and solar tolerances, zero approximation budget, model gates,
physical limits, accepted-step recording and transactional rollback remain the
existing defaults. No runtime, assembly, solver, unit conversion or interface code
changes are needed.

[C3h.3 accuracy evidence](numerical_accuracy.md) supports 300 s for the selected
annual/monthly energy purpose, but not a local 0.1 K mixed-buffer criterion or
switching trajectories. That qualification still applies; C3 acceptance does not
certify the changed C4 physical model. Detailed 75 s remains the numerical
reference. No annual C4 simulation or new convergence claim is made here.

## Reproduction and validation

From the repository root with the locked environment and optional TES-1D installed:

```sh
uv run --locked enersyslab validate projects/schloss_tempelhof/scenarios/solar_70_reference.yaml
uv run --locked enersyslab simulate projects/schloss_tempelhof/scenarios/solar_70_reference.yaml --duration 24h --output /tmp/c4a-winter
uv run --locked pytest tests/test_c4a_reference_scenario.py
```

For an independent summer day, preserve the initial conditions and set only the
source calendar offset to the existing summer entry's `15638400 s` (July 1).
This example writes a temporary self-contained entry with resolved source paths:

```python
from pathlib import Path
import yaml
from enersyslab.modular_config import load_modular

entry = Path("projects/schloss_tempelhof/scenarios/solar_70_reference.yaml")
data = load_modular(entry).model_dump()
data["scenario"]["duration_s"] = 86400
data["scenario"]["sources"]["thermal"]["time_offset_s"] = 15638400
folder = Path("/tmp/c4a-summer")
folder.mkdir(exist_ok=True)
for section in ("plant", "controls"):
    (folder / f"{section}.yaml").write_text(yaml.safe_dump(data[section]))
(folder / "scenario.yaml").write_text(
    yaml.safe_dump(
        dict(
            modular_version="plant-1",
            plant="plant.yaml",
            controls="controls.yaml",
            scenario=data["scenario"],
        )
    )
)
```

Run `uv run --locked enersyslab simulate /tmp/c4a-summer/scenario.yaml --output
/tmp/c4a-summer/results`. These independent days are cold starts, not samples
restarted from an annual trajectory. The same procedure with the unchanged
`modular_solar_70_engineering.yaml` checks baseline executability.

Both reference and C3 days passed all model/balance gates. Each day accepted
288 intervals with no failed attempts. Reference winter delivered 6,408.164 kWh,
with 20.464 kWh unmet demand and 2,997.277 kWh pellet water heat. Reference summer
delivered 797.679 kWh, with 118.995 kWh unmet demand and 7,671.494 kWh PTES charge.
The retained unmet demand is a physical/control limitation, not a failed balance.
Maximum absolute aggregate balance residuals were 2.87e-5 J in winter and
0.00227 J in summer, within the existing scale-dependent tolerances.

Existing `numerical_comparison.work_counters` gives identical deterministic work
for C3 and C4: 288 PTES copies/advances/internal substeps and 288 analytical buffer
advances per day, with no buffer copies or extra storage integrations. Winter
uses 576 residual and 571 routing evaluations; summer uses 779 and 698. The only
physical change affects fuel bookkeeping rather than useful heat or routing.
Single CLI timings including assembly/export were 1.45/1.64 s (C4 winter/summer)
and 1.35/1.54 s (C3). These small differences on a shared machine are not a timing
regression verdict; deterministic work demonstrates no added numerical work.
No hotpath or runtime architecture changed, so a new stored performance baseline
is unnecessary.

The 11 focused tests check normalized C3 equivalence with the deliberate
stationary-efficiency change, uniform soil initialization, boiler efficiency at
four modulation points on both boilers, retained startup losses and synthetic
cold/solar routed intervals with strict balances. Full regression and lint results
are recorded in the commit handoff.

## C4f integration boundaries

Integrate subsequent physical/control changes into these three independent files,
keeping C3 benchmark paths frozen. Reuse component and assembly IDs when possible;
review capability requirements before changing topology or collector models.
Retain separate numerical settings and initial states. Reassess supply quality,
unmet heat, seasonal accuracy and eventual Solites comparability after integration;
the present smoke runs establish executability and conservation only.
