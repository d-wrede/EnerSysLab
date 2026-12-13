# Storage interval interfaces for C3c.4

Implementation: `enersyslab.experiments.storage_interfaces`. All domain values
are SI. This storage-specific contract leaves the central YAML schema, builder,
controller and production runtime unchanged.

## Independent circuits and physical ports

`StorageStreams(c, T_charge, d, T_return)` is immutable. Both circuit mass flows
are nonnegative kg/s and independently commanded per store. Charge runs from
upper to lower header; discharge runs from lower to upper header. The physical
storage still has exactly `upper` and `lower`, with signed mass flow `c-d`
entering the upper port. Change either circuit rate to reverse that physical
flow; negative circuit rates are invalid. Reversing a circuit requires assigning
its new upstream temperature and routing it to the opposite header.

`streams.evaluate(junction, (upper_mean, lower_mean))` reuses
`two_header_storage` and the existing `ThermalJunction`. It returns:

- `hot.mixed_temperature_k`: actual interval-mean discharge supply;
- `cold.mixed_temperature_k`: actual interval-mean charge return;
- `charge_power_w`, `discharge_power_w`: actual circuit powers, positive for
  charge heat supplied and discharge heat delivered respectively;
- `storage_mass_flow_kg_per_s`, `storage_inlet_temperature_k`,
  `storage_power_w`: physical net boundary, with power signed into storage.

Multiply powers by actual interval duration for circuit energies. The means
supplied to this function must be the external candidate's withdrawal means,
not endpoint layer observations. Header temperatures are None at total
standstill. At `c=d>0`, heat bypasses storage through the external headers:
charge/discharge heat may be nonzero while physical port exchange is zero.
No extra storage connections, water inventory or pressure solve is introduced.

`IndependentStorageAssembly(junctions, streams, ambient_temperatures_k)`
implements the existing `AssemblyEvaluation` callable for prescribed independent
inlet temperatures. Each tuple has one entry per member in stable group order.
Interface and withdrawal vectors have two entries per member, upper then lower.
Circuit claims are ordered `(charge, -discharge)` per member, with individual
circuit residuals and an independent `member_powers_w` net claim. Existing
`IntervalCoordinator` gates them separately from physical external exchanges.
For connected plants, compose `StorageStreams.evaluate` inside the owning plant
assembly using its unknown upstream temperatures; gate both ends of each shared
exchange, as in the existing coupled-header reference. This helper does not
route flows or implement solar priority.

## Held air and state lifecycle

`HeldBoundary(net, inlet, ambient_temperature_k=None)` extends the existing
contract compatibly. None selects constant `Design.ambient_temperature_k`.
Otherwise positive finite air temperature is held through every TES substep.
`GroupBoundary.ambient_temperature_k` exposes the tuple in member order.
No equal-flow constraint exists in `GroupBoundary` or `IntervalGroup`.

`StorageEnvironment(constant, weather=None, weather_offset_s=0).at(time_s)`
queries the existing immutable `WeatherProvider` when selected. The query time
is scenario-relative committed time plus an explicit offset since January 1
00:00 MEZ. Coverage and centre-based linear temperature interpolation remain
owned by WeatherProvider. No weather preparation is added.

Sample air and circuit forcing once at the committed start of each attempted
interval, before residual iteration; build an immutable assembly for that attempt.
A retry may sample again at the same committed start. Align forcing discontinuities
with native PathSim events. Do not query weather at Newton guesses or TES internal
substep times. `ReferenceCoordinator.buffer` in the small Python example shows
this binding without adding a scheduler.

`ExternalTES.trial` forwards held air through TES-1D `StorageInputs` on a private
model/state copy. Far-ground temperature, initial soil field and loss parameters
remain separate in `Design`; there is no weather-driven soil reset. Candidate
`boundary` records the used air; the configured loss object's original air is
not a record of the last attempt. Water and ground ledgers commit only with the
existing prepare-before-install group barrier. Discard/replay leaves committed
state, configuration, numerical caches and ledgers intact; work counters can grow.

Physical `candidate.exchange` retains two signed masses and enthalpies per
member, upper then lower, with `h=cp*T_K`. It records net port transport only;
gross circuit transport belongs to the assembly. At inactive ports,
`withdrawal_means_k` contains finite observation proxies with no transported
enthalpy. Endpoint observations remain a separate quantity.

## Numerical policy and integration requirements

Use one joint `iterative` coordinator for transient-ground PTES and a small
stratified buffer. Transient ground requires explicit TES integration and stays
ineligible for `explicit-single`. Losses with no ground may use implicit TES
integration under iterative coupling. `explicit-single` remains available for
explicit members with exactly one actual internal substep on every attempt.
There is no mixed-strategy experiment, optimization or automatic fallback.
Existing temperature and energy tolerances are unchanged.

C3c.4 must implement the following in the central configuration/builder/runtime:

1. Validate per-member circuit ownership, complete header/return connections,
   one common medium/property reference, two endpoint ports, and independent
   flow bounds; do not retain the series-layout equal-net-flow assumption.
2. Bind scenario storage air to a constant or existing weather provider with
   the scenario's existing time origin; retain separate initial/far soil inputs.
3. Hold immutable inputs at native interval start and route native forcing events;
   expose physical port energies, circuit energies, means and used air separately.
4. Populate per-circuit residuals, per-store net claims and both ends of shared
   connections. Preserve the existing transactional storage group; joint atomic
   acceptance with boiler/controller candidates remains an integration task.

The executable fixture is `examples/modular_storage/independent.py`; the C3a
YAML entry remains supported with its original bounded series assembly.
