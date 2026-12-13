# D2 solar reference

Run from the repository root:

```bash
uv run --locked python examples/dynamic_solar/reference.py \
  examples/dynamic_solar/reference.yaml --variant C
```

Select A (unchanged production inverse calculation), B (certified inverse
calculation with general fallback), C (stationary prescribed-flow sampled
control), or D (dynamic collector and pipes, same sampled controller).
The validated YAML separates physical design, controller settings and scenario.
This is an isolated reference schema, not a production `enersyslab` scenario.

The small fixture holds six hourly irradiation levels at 0/300/800/450/200/0
W/m², with a 40 °C return and a 70 °C delivery requirement. A–C cap source
outlet at 120 °C. D retains thermal inventory at standstill and bypass startup;
its ideal admission valve blocks cold delivery. D has no boiling or high
temperature protection. All variants use an unlimited ideal receiver.

The bounded benchmark uses the same installation, two maximum numerical steps
(30/75 s), a separate 75 s controller period, and three deterministic fresh
runs. To add the existing local Tempelhof TRY summer week (July 1–7), provide
the prepared input paths; no data are downloaded or copied into the repository:

```bash
uv run --locked python scripts/benchmark_dynamic_solar.py \
  --weather /path/to/TRY2015_Jahr/weather.csv \
  --solar /path/to/TRY2015_Jahr/solar_south_30.csv \
  --repeats 3 --output results/dynamic-solar-repeat.json
```

Air temperature remains linearly interpolated and hourly irradiation is held.
Pipe ambient follows air in this reference. The small field and ideal receiver
are not the complete Solar-70 topology. See [interfaces](../../docs/dynamic_solar_interfaces.md)
and the [German report](../../docs/dynamic_solar_control_investigation.md).
