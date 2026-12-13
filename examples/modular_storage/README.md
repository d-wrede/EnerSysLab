# Coupled modular thermal stores

Run the small synthetic reference with the existing modular entry points:

```bash
uv run --locked --extra tes-1d enersyslab validate-modular examples/modular_storage/coupled.yaml
uv run --locked --extra tes-1d enersyslab simulate-modular examples/modular_storage/coupled.yaml --output /tmp/modular-storage
```

The existing two headers mix solar supply and load return. Their storage branch
contains a 10 m³ truncated-pyramid TES followed by a 0.15 m³ cylindrical buffer:
`hot.storage → tes.upper`, `tes.lower → buffer.upper`,
`buffer.lower → cold.storage`. Both physical connections are bidirectional;
charging flows towards the cold header, discharging towards the hot header.
The internal connection carries one shared mass/enthalpy exchange. There is no
hydraulic pressure calculation or Solar-70 routing policy.

The 90 s scenario charges both stores for 30 s, stops circulation for 15 s, then
discharges both for 45 s. The large store uses the existing transient-ground
adapter with lid loss; the small buffer uses the existing constant-ambient loss.
All numbers in this reference are synthetic. Solar-70 design files are unchanged.

`tes_1d_storage` selects the existing stratified TES construction through an
upper/lower port view. Parameters reuse the production `stratified_water_1d`
contract, plus `solver` (default `explicit`). Charge and discharge heights must
coincide with top/bottom endpoints. Geometry, volume, layers, losses and water
initial profiles are independent for each store. Scenario `storage_inputs` owns
constant ambient and, for transient ground, far-ground temperatures. Initial
state supplies exactly one uniform `ground_temperature_deg_c` or a rectangular
`ground_temperatures_deg_c` profile (water layers × ground cells).

`layout.buffer` is optional. When supplied, the interval group's ordered members
must be `[layout.storage, layout.buffer]`; one group owns their common acceptance.
The default example uses `iterative`, allowing explicit internal TES substeps.
`explicit-single` applies to the complete group, requires both TES solvers to be
explicit, excludes transient ground, and rejects any actual internal substeps.
Mixed coupling strategies are not supported. Choose the shared iterative method
if either member is ineligible; there is no automatic fallback.

Results retain accepted times and actual dt, and add member water inventories,
port/loss energies, temperature histories and final profiles under `storages`.
Transient-ground results include air loss, water-to-ground transfer, ground
inventory change and far-boundary exchange. Public JSON uses °C and kWh; Python
results use K and J. See [the C3a report](../../docs/modular_storage_c3a.md).
