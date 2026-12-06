# Transactional TES-1D coupling probe

Run independently of site data and the Tempelhof simulation:

```bash
uv run --locked --extra tes-1d pytest tests/test_tes_1d.py
uv run --locked --extra tes-1d python -m enersyslab.adapters.tes_1d > /tmp/tes-1d.json
```

The second command writes attempted intervals, accept/reject decisions, adapter
call counts, before/after snapshots and trial profiles, plus the native accepted
trace and energy residual. `accepted_values` columns are four layer temperatures
[K, top first], interval outlet temperature [K], stored energy [J, relative to
0 °C], cumulative net stream energy [J], and cumulative outward loss [J].
The initial row uses the initial bottom temperature as its outlet observation.
`accepted_times_s` and `accepted_dt_s` accompany these rows without resampling.
The default test suite skips this module when the extra is absent. The optional
[Tempelhof two-circuit runtime](ptes_1d_tempelhof.md) now reuses this transactional
trial lifecycle. Only its selected runtime imports the adapter; mixed-model
execution and all configuration validation remain independent of the extra.

## Audited versions and state

- PathSim **0.32.1**, MIT, already pinned in the project.
- `thermal-energy-storage-1d` **2.1.0**, MIT, source commit
  `870aaf25273b488cbe8723ef658f590373b6d3d8` (release `v2.1.0`). It is
  installed from Git because this release is not available on PyPI. The exact
  version and commit are pinned in `pyproject.toml` and `uv.lock`.
  [Release and license change](https://github.com/JonasPfeiffer123/thermal-energy-storage-1d/releases/tag/v2.1.0),
  [license](https://github.com/JonasPfeiffer123/thermal-energy-storage-1d/blob/870aaf25273b488cbe8723ef658f590373b6d3d8/LICENSE),
  [NOTICE](https://github.com/JonasPfeiffer123/thermal-energy-storage-1d/blob/870aaf25273b488cbe8723ef658f590373b6d3d8/NOTICE.md).
  Releases through 2.0.0 retain GPL-3.0-or-later. The core requires only NumPy;
  no UI extra is installed. NOTICE attributes the water property polynomials
  and benchmark material derived from FreeTTES (BSD 3-Clause).

The pinned [StorageState and outputs](https://github.com/JonasPfeiffer123/thermal-energy-storage-1d/blob/870aaf25273b488cbe8723ef658f590373b6d3d8/thermal_energy_storage_model/state.py)
contain `temperatures` [°C], `time` [s], optional `T_headspace` [°C], and
`loss_state` (transient ground temperatures [°C]). `copy()` copies both arrays.
The pinned [solver](https://github.com/JonasPfeiffer123/thermal-energy-storage-1d/blob/870aaf25273b488cbe8723ef658f590373b6d3d8/thermal_energy_storage_model/solver.py)
creates a new state in `step()` and does not mutate its argument for the built-in
models tested here. Internal explicit substeps advance the public state by the
**entire coupling dt**, with port temperatures and losses averaged over substeps.
The solver also retains fluid-property, conduction, port-weight and SOC caches
and a mass-balance warning flag. Legacy custom loss models can retain mutable
history outside `StorageState`; the built-in transient ground model keeps its
history in `loss_state` instead. Arbitrary custom models are outside this probe.

To make rollback conservative and auditable, each attempt deep-copies both
committed model and state. Commit swaps in the trial model and state; rejection
discards them. A SHA-256 fingerprint of the pickled committed model checks that
even caches and warning flags did not change. Pickle is only used to fingerprint
our own in-memory object, never to load external files. This is a small correctness
prototype; full-model copying is not a performance recommendation.

## PathSim lifecycle and exchange timing

Inspection of the installed `pathsim/simulation.py` and `blocks/_block.py` at
0.32.1 establishes the following lifecycle (also exercised by the regression):

1. `_timestep` calls `_buffer(time, dt)` before its RK stages. Only blocks with
   an engine enter `_blocks_dyn` and receive `buffer`, `step` and `revert`.
   A dummy engine marks this block as dynamic; external states are not RK states.
2. `buffer(dt)` captures beginning-of-interval water mass flow [kg/s] and inlet
   temperature [K]. The first `step(t_stage, dt)` calls the external solver once
   over `[t_committed, t_committed + dt]`; subsequent stages reuse that candidate.
   Celsius conversion stays at the external-library boundary.
3. During stages before the endpoint, outputs are the last committed layer state
   and outlet observation. At the endpoint, `update(t)` exposes candidate layer
   temperatures, interval-mean outlet and energy integrals for evaluation and
   native recording. These outputs are still provisional until acceptance.
4. On LTE failure or event backtracking, PathSim calls `_revert(time)` and
   reevaluates at the old time. The adapter discards the candidate and trial
   model; the accepted clock and state never move. No `sample` is called.
5. Only after all error/event checks succeed does PathSim call `_sample(t+dt, dt)`.
   The adapter's `sample` commits the candidate. The existing default-period
   `AcceptedScope` records the successful endpoint, then global time advances.
   PathSim invalidates its cached evaluation because the adapter implements
   `sample`, ensuring reevaluation at the next start. The initial `sample`
   has no candidate and does not commit anything.

`ProbeSimulation._timestep` only observes the original implementation's returned
decision; it does not force rejection, edit dt or fabricate rollback. A separate
ODE `dx/dt=-x`, `x(0)=1`, with RKBS32 tolerances `1e-5` and initial/max dt `2 s`
produces genuine LTE failures while the adapter participates in each attempt.
PathSim owns retries and chooses the reduced dt.

This establishes an adaptive **interval coupling**, with inputs held from the
start and new outlet information available at the end. New outlet information
can therefore affect the next interval; its feedback delay is one accepted,
variable coupling interval. An interval-mean outlet must not be interpreted as
the instantaneous bottom-layer temperature. The experiment has constant inputs
and no outlet feedback. Candidate endpoint publication does not establish a
consistent RK stage coupling for arbitrary feedback networks.

There is **no lifecycle blocker** for this transactional prototype. However,
PathSim's LTE controller estimates only its own ODE error; the adapter returns
no external error estimate. Accuracy of the storage and coupled feedback needs
separate interval refinement studies before production use. Fixed, explicit
synchronization times remain an option: hold inputs from `t_k`, integrate the
storage to `t_{k+1}`, publish its interval outlet there and use it over the next
interval (one synchronization interval of feedback delay). Such scheduling
should use PathSim events, with discontinuity tests, rather than a new scheduler.
It is not needed as a rollback fallback for the pinned lifecycle verified here.
Shooting runs with sampling suppressed and checkpoint/resume are not supported.

## Regression evidence and tolerances

The synthetic cylinder holds 1 litre of water in four layers, 0.2 m high, starting
at `[343.15, 333.15, 323.15, 313.15] K`. Charging is 0.5 kg/s at 353.15 K, entering
at the top and leaving at the bottom. Constant density 1000 kg/m³ and cp
4180 J/(kg K), upwind advection, conduction, convective adjustment and nonzero
transient ground/lid losses are used; headspace is disabled in the balance case.
A separate repeatability check enables headspace and exercises multiple internal
substeps, verifying that headspace and ground state also remain input-immutable.

The pinned run has two rejected attempts (`dt=2 s`, `0.2 s`), then accepts
`dt≈0.092656799552 s`, completing 2 s in 19 accepted intervals. Each rejected
attempt calls the adapter exactly once; state snapshots before and after rejection
are identical, including pending-trial flags and committed solver fingerprint.
The successful retry starts from that same snapshot. The native Scope contains
20 rows including initialization, while both failures remain in diagnostics.

A newly constructed external model replays **only** the accepted intervals and
their captured mass flow and inlet temperatures. Every accepted endpoint is
compared: layers, ground temperatures and outlet within `1e-10 K` absolute,
stored and cumulative transferred energies within `1e-6 J` absolute. Time is
identical between storage and PathSim; dt differences are checked to `1e-14 s`.
With no headspace or HX, each prefix must satisfy:

```text
E = external get_stored_energy(state), reference temperature 0 °C
E_flow += dt * m_dot * cp * (T_in - T_out_interval_mean)
E_loss += dt * Q_loss_interval_mean
residual = E - E_initial - E_flow + E_loss
tolerance = 1e-6 J + 1e-10 * max(|delta_E|, |E_flow|, |E_loss|)
```

The observed final residual is about `2.9e-11 J`. Interval-mean fluxes supplied
by TES-1D, rather than endpoint temperatures multiplied by dt, close this balance.
This is rollback and conservation evidence for the stated synthetic case, not
site validation or evidence of coupled temporal accuracy.

Verification on 2026-12-06: Ruff lint/format checks passed; the full suite passed
52 tests with the extra. After `uv sync --locked --no-extra tes-1d`, the module
was confirmed absent and the suite passed 50 tests with this optional module
skipped. The synthetic thermal-loop YAML validation/simulation and the Tempelhof
YAML entry point with `--duration-s 259200` both passed their energy balances
without TES-1D. The concurrent annual run was not restarted or modified.
