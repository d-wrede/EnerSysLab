# C4b: empirical network circulation

## Scope and physical assumptions

The optional strategy selects primary circulation, independently of the unchanged
counterflow epsilon-NTU exchanger. It introduces no state, integration, outer
iteration, rollback action or global numerical default. Existing configurations
retain `minimum_flow` and the existing cached minimum-flow search.

For `return_curve` or `return_signal`, requested circulation is
`demand / (cp * (supply_setpoint - return_reference))`. Positive demand clamps
circulation to the pump's active minimum/maximum; zero demand switches it off.
A nonpositive target lift commands maximum circulation and flags the invalid
lift, without division by zero or claiming the reference is feasible.
Actual heat remains limited by demand, finite UA, the fixed secondary inlet and
capacity rate, and the actual available primary supply. Actual return is always
`actual_supply - actual_heat / (actual_flow * cp)` at positive flow.

Demand modulation represents exchanger throttling/bypass at full circuit flow.
Consequently the reference can be achieved when duty and supply are sufficient,
but is not an enforced thermodynamic boundary. A clipped pump may still cover
demand by returning colder water. Pump limitation therefore does **not** imply
unmet demand. Secondary outlet is bounded by the counterflow model and fixed
secondary capacity rate; no additional secondary outlet setpoint is introduced.
No pressure network, pump electricity, transport losses or thermal inventory is
added. Calibration and the observed network temperatures are not validation of
these provisional engineering parameters.

## YAML interface

Add these fields to the existing `aggregate_heat_substation.parameters` in a
schema 0.2 plant, retaining its existing physical/demand parameters:

```yaml
flow_strategy: return_curve
outdoor_temperatures_deg_c: [-12, 0, 10, 20]
return_temperatures_deg_c: [45, 47, 49, 52]
```

The load pump must have `minimum_mass_flow_kg_per_s` and
`maximum_mass_flow_kg_per_s`. No shared reference YAML is changed. The curve has
at least two finite positive absolute temperatures in canonical K, strictly
increasing outdoor coordinates and matching lengths. Interpolation is linear;
values outside the domain use constant endpoint values. Values above are
engineering assumptions, not measurements or generic Python constants.

Alternatively use `flow_strategy: return_signal` and omit both point arrays.
`DemandHour.return_temperature_k` already supplies the prepared profile's
reference in SI with hourly validity and coverage validation. It can be passed
as `return_reference_temperature_k` to `route_substation_network`. A missing
signal fails explicitly; a supplied signal with curve/minimum-flow strategy
fails explicitly. There is no fallback between competing sources.

## Python and diagnostic interface

`circulation_command(parameters, supply, cp, demand, low, high, *, outdoor=None,
return_reference=None)` is a pure SI function returning an immutable
`CirculationCommand`. Use validated canonical component parameters. It reports
reference, requested and bounded flow, pump limitation and invalid target lift.

`route_substation_network` uses ambient temperature for the curve and retains
the existing physical return balance. Its rate dictionary exposes:

| Signal | Rate key |
| --- | --- |
| Reference return | `network_return_reference_temperature_k` |
| Actual return | `network_return_temperature_k` |
| Supply target / actual | `network_supply_setpoint_temperature_k` / `network_supply_temperature_k` |
| Requested / actual circulation | `network_requested_mass_flow_kg_per_s` / `network_mass_flow_kg_per_s` |
| Transfer capacity / actual duty | `network_capacity_power_w` / `network_delivered_power_w` |
| Unmet demand | `network_unmet_power_w` |
| Pump clipping | `network_pump_limited` |
| Invalid target lift | `network_invalid_temperature_lift` |
| Insufficient actual supply | `network_supply_deficit_temperature_k` (a difference in K) |

New diagnostics are emitted only for the new strategies. Capacity is evaluated
at actual supply, not the empirical reference. Pump clipping, supply deficit,
and finite-UA capacity must be considered separately; several can coexist.

## C4f integration boundary

The routed composition and `RoutingSupervisor` are wired here. For
`return_signal`, the supervisor consumes `RoutingRequirements.return_temperature_k`,
already populated from the prepared demand profile by the existing routed
assembly. C4f must publish the additional rate diagnostics through its
observation/result channel mapping.
The existing `NetworkObservation` schema is unchanged. The bounded standalone
`heat-supply-1` composition and other legacy house layouts still use their
existing minimum-flow strategy; do not select the new policy in those layouts
until their forcing/diagnostic adapters are wired. No boiler cascade or solar
control equations are changed.

Use strict 300 s engineering and 75 s detailed settings during C4f assessment;
this stationary component itself has no timestep parameter. The strategy needs
one direct division and bounded interpolation rather than up to 60 conductance
search evaluations per uncached operating point. Existing network coupling
iterations remain necessary and unchanged. Whole-plant speedup is not inferred
from this reduction.

## Verification

The full `uv run --locked pytest` run passed 1410 tests; the final focused
network-return and supervisor run passed 50 tests, including the added signal
forwarding test. Ruff check and format check passed. The synthetic thermal-loop
YAML validated and its CLI simulation passed all balance checks. Tests cover
100 kW at 60/50 °C (2.392 kg/s), 250 kW at 60/45 °C (3.987 kg/s), 500 kW
with an 8 kg/s pump cap, zero duty, insufficient supply, finite UA, curve bounds,
source exclusivity, configuration validation and unchanged minimum-flow behavior.
A deterministic guard forbids invoking the minimum-flow search for the new policy.

The existing three-case stored performance check passed with identical physical
results, configuration hashes and deterministic work. Final isolated integration
medians were 1.621 s winter/detailed, 2.571 s summer/detailed and 0.607 s
summer/engineering (respectively -8.9%, -0.4%, -7.4% versus the stored reference).
An earlier run concurrent with pytest reported +12.9% in summer/detailed; this
warning did not repeat without concurrent tests. These are backward-compatibility
checks of the unchanged C3 scenarios, not a measured plant speedup from activating
the empirical strategy. No reference limits or benchmark inputs were changed;
no annual run was performed.
