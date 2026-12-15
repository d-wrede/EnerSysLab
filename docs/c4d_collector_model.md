# C4d stationary collector optics

## Reference and scope

The assumed representative large-area collector is Arcon-Sunmark HTHEATstore
35/10. Tschopp et al., *Data in Brief* 48 (2023), 109224,
[Tables 2–3 and Table 3 footnote](https://pmc.ncbi.nlm.nih.gov/articles/PMC10293986/pdf/)
provide the technical reference (the article spells the model “THHEATstore”).
Table 3 gives 13.57 m² gross module area, beam-normal efficiency 0.745,
loss coefficients 2.067 W/(m² K) and 0.009 W/(m² K²), diffuse IAM 0.930,
and identical longitudinal/transverse IAM samples from 10° through 90°.
The normalized 0° point is 1. The table separately gives hemispherical
optical efficiency 0.737, derived as `eta_0_beam * (0.85 + 0.15 * K_d)`.
That value must **not** replace beam-normal efficiency when applying separate
beam/diffuse modifiers. The field uses gross-area coefficients and gross area.
There is no evidence that the Solites reference simulation used this collector.

The reusable [parameter mapping](../projects/schloss_tempelhof/parameters/htheatstore_3020m2.yaml)
is intended for the `parameters` of an existing `quadratic_collector` component.
It describes an equivalent 3020 m² gross field (not an integer module layout).
For C4f, prepare solar forcing with south azimuth 180° and tilt 30°, assume no
external shading, and connect one common collector circuit. Location, albedo,
medium/cp, pump-flow limits and hydraulic connections remain assembly/scenario
choices. The mapping is not a standalone plant or a new YAML include mechanism.
C3 plants, prepared files, tolerances, benchmarks and acceptance data are unchanged.

## Parameters and equations

Existing `reference_area_m2`, `reference_area_basis`, `eta_0`, `a1_w_per_m2_k`,
`a2_w_per_m2_k2`, and optional `iam_b0` remain supported. New fields:

| Field | Meaning |
| --- | --- |
| `iam_table` | Optional ordered `[angle_deg, factor]` pairs, linearly interpolated; endpoints (0, 1) and (90, 0), finite factors in [0, 1], strictly increasing angles. Mutually exclusive with `iam_b0`. |
| `iam_diffuse` | Finite factor in [0, 1], default 1; shared by sky and reflected ground. |

For front-side beam, the selected table or existing b0 law determines `Kb`.
Grazing/rear beam has zero factor when a beam IAM law is configured. Without a
beam law, its historical factor 1 is preserved. No IAM preserves total irradiance
exactly. Existing b0 with total-only forcing retains its legacy factor-1 fallback.
New table/diffuse corrections require prepared radiation components and raise an
error for positive total-only input; no runtime reconstruction is attempted.
Stopped or dark collectors still return zero transported heat immediately.

```text
G_effective = Kb(theta) * G_beam + iam_diffuse * (G_sky + G_ground)
Q = A * [eta_0 * G_effective - a1*(Tm-Ta) - a2*(Tm-Ta)^2]
Tm = (Tin + Tout)/2
Q = mass_flow * cp * (Tout-Tin)
```

The existing stable analytical positive heating root is retained, with zero
useful output when losses exceed available radiation. Area and all dimensional
coefficients must refer to the same declared surface (`gross`, `aperture` or
`absorber`). There is no implicit area correction. For an explicitly known
conversion from A to A', multiply **all three** efficiency/loss coefficients by
A/A'; IAM factors stay unchanged. Basis labels alone cannot verify provenance.

## Forcing, cost and physical limits

Existing offline NOAA midpoint/isotropic transposition already provides POA beam,
combined sky/ground diffuse and incidence angle. Existing hourly interval means,
source hashes and timestamps remain intact. The diffuse split needs no new file
column because the same modifier is used for sky and ground. A bounded 4096-entry
LRU cache stores pure effective irradiance keyed by radiation and immutable curve
values. Temperature/flow/residual trials reuse it; no solar geometry or repeated
IAM interpolation occurs on cache hits. Native piped feasibility computes effective
irradiance once before its scalar search. No integration, model copies, physical
state or rollback lifecycle is added. NativeCollector snapshots nested table data.

A single incidence-angle curve uses the reference's equal directional samples
as a scalar engineering approximation; no separate biaxial product is applied.
Hourly midpoint geometry, isotropic diffuse radiation and shared ground IAM limit
angular fidelity. No wind dependence, thermal capacity, shading, stagnation,
reverse cooling, hydraulic pressure, glycol-property dynamics or yield calibration
is added. These model/input uncertainties remain distinct from 300 s versus 75 s
numerical error. C4f must regenerate legacy total-only solar forcing, connect the
parameter set, choose medium/flows and assess system-level outputs independently.

## Validation

`tests/test_collector_tabular_iam.py` checks normal, 30°, 60°, 80°, 90° and rear
incidence, interpolation, pure diffuse, night, high fluid temperature, equivalent
area conversion, malformed tables, analytical prescribed-temperature operating
points, absence of double optical corrections, cache reuse, piped operating-point
consistency and a synthetic YAML runtime with closed energy balances. Existing
quadratic/b0/no-IAM and operating-point regressions remain applicable.

Validation on 2026-12-15: full suite **1422 passed** (14 existing plotting
warnings); Ruff check and format check passed. The synthetic thermal-loop YAML
validated and ran through the CLI; a separate synthetic quadratic/table YAML
CLI run also passed all balance gates. The existing environment was reused with
`uv run --locked --no-sync` and `PYTHONPATH=src` because a fresh worktree environment
could not download dependencies in the network-restricted sandbox. Local weather
inputs were linked into the worktree without adding data to Git.

The unchanged three-case stored performance check returned **ok** for every case,
with matching configuration, physical results and deterministic work:

| Existing case | Integration median | Change from stored reference |
| --- | ---: | ---: |
| winter-detailed | 1.879 s | +5.6% |
| summer-detailed | 2.415 s | -6.5% |
| summer-engineering | 0.618 s | -5.7% |

These serial measurements used the existing `performance.yaml` and
`docs/performance_reference.json`, after the test run. No reference was updated.
A separate same-process microbenchmark (median of 5 × 100000 calls, warm cache,
3020 m² field, 600 W/m² beam + 200 W/m² diffuse at 60°, Tin/Ta 313/293 K,
20 kg/s, cp 4180 J/(kg K)) compared the base `ead00f8` collector equation with
the changed implementation. No-IAM cost was 0.635 → 0.687 µs per evaluation;
new tabular IAM cost was 1.441 µs versus 0.621 µs with the equivalent effective
scalar supplied to the old equation. This is about 0.82 µs extra per call,
including curve-key construction/cache lookup, with exactly equal outlet and
power. Absolute timings are host-dependent, and the isolated ratio is not a
whole-plant slowdown prediction. The new parameter set's complete plant benchmark
belongs to C4f; no annual simulation or new collector transient was introduced.
