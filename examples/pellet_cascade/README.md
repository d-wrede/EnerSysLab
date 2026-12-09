# Dynamic pellet cascade acceptance

Run the six-hour synthetic YAML scenario (requires the `tes-1d` extra):

```sh
uv run --locked --extra tes-1d enersyslab simulate examples/pellet_cascade/scenario.yaml --output results/pellet_cascade_acceptance
```

All weather and demand inputs are synthetic. Irradiation is zero; the cold
10 m³ PTES and 15 m³ solar buffer cannot serve the load. Boiler design and
controller parameters match the provisional Tempelhof assumptions: two 250 kW
water-side boilers, 75 kW minimum each, 600 s startup, 18 MJ (5 kWh) startup
fuel, efficiency 0.80 at minimum and 0.88 at nominal load. These are assumptions,
not measured or manufacturer-certified operating data.

| Hour | Demand (kW) | Expected behavior |
| --- | ---: | --- |
| 0–1 | 150 | Lead starts for 10 minutes, then runs alone |
| 1–2 | 400 | Follower starts; both subsequently run |
| 2–3 | 240 | Both remain enabled by staging hysteresis |
| 3–4 | 20 | Both shut down below minimum stable output |
| 4–5 | 150 | Lead restarts |
| 5–6 | 0 | Both off |

Follower on/off thresholds are 260/230 kW residual load; lead restart is
80 kW and shutdown below 75 kW. At 240 kW the follower supplies 75 kW and the
lead 165 kW. Commands apply to the following accepted interval; initial samples
show the cold/off initial condition. Startup completion is split exactly inside
an interval. Native CSV `mode` values are 0 off, 1 starting, 2 running.

Results at 75 s maximum step:

| Boiler | Starts | Running time (h) | Useful heat (kWh) | Fuel energy (kWh) | Start losses (kWh) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `boiler` | 2 | 3.666667 | 665 | 789.910128 | 10 |
| `boiler_2` | 1 | 1.833333 | 200 | 248.578767 | 5 |

`boiler.csv` and `boiler_2.csv` expose native accepted times/dt and separate
cumulative kWh quantities and power in kW; `routing_summary.json.boilers` contains totals.
Fuel includes startup losses and load-dependent combustion losses.
`energy_balance.json` gates each boiler's fuel balance and verifies summed
water heat against network pellet heat. Observed maximum boiler fuel residual
is below 0.000004 J, and network/system residuals are zero in this scenario.

Requested heat is 960 kWh; useful heat is 865 kWh and unmet heat is 95 kWh:
75 kWh during starts plus 20 kWh below stable minimum load. The solar buffer
has no boiler charging connection. This controller therefore shuts down at low
load rather than inventing a heat sink or silently modulating below minimum.
No fuel mass is inferred without a configured lower heating value.
