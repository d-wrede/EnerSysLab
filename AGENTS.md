# AGENTS.md

EnerSysLab is a reusable Python framework for energy-system simulation, sizing and
control development. Schloss Tempelhof and Solar-70 are initial applications,
not permanent installation-specific architecture foundations.

## Architecture

Read [docs/architecture.md](docs/architecture.md) before changing model, control,
configuration, data, or simulation interfaces. Update it alongside deliberate changes
to those contracts.

- Assemble installations from registered, reusable components through YAML.
  Prefer configuration of existing components and controllers for new applications;
  new physical capabilities may require Python implementations. Extend architecture
  for demonstrated needs, without speculative generic infrastructure.
- Prefer composition over inheritance and installation-specific specialization.
  Select model fidelity and control strategy independently, subject to explicit
  physical port semantics and capability contracts. Keep logical component topology
  separate from numerical execution groups.
- Keep plant topology and design parameters, controller configuration, scenario
  inputs, runtime state, physical models, numerical execution and reporting separate.
  Define installations in YAML and validate the configuration before execution.
  Declare units explicitly and use SI internally.
- Keep physical models, controllers, and runtime data providers independent of
  PathSim. Controllers must also be independent of physical simulation internals.
  The integration layer builds the PathSim graph. Reuse controller implementations
  in simulation and future real deployments;
  hardware safety and interlocks remain independent.
- Use PathSim first for time, integration, step-size control, events, controller
  sampling, acceptance/rejection and suitable native algebraic loops. Analytical
  calculations, NumPy/SciPy subproblems, justified explicit execution groups,
  specialized external models/solvers (especially TES-1D), minimal transactional
  interval adapters and established optimization libraries are permitted.
  Justify exceptions by physical suitability, robustness, performance or external
  contracts; do not build a second general simulation engine, scheduler or generic
  numerical solver. See [architecture](docs/architecture.md#2-architecture-and-ownership) and
  [numerical methods](docs/numerical_methods.md).
- Keep weather preprocessing offline. Preserve source metadata and timestamp
  conventions. Interpolate temperature as specified by the scenario and preserve
  hourly irradiation when supplying interval-mean irradiance at subhourly times.
- Prefer the simplest sufficiently accurate engineering method; examine analytical
  and explicit methods before adding iterations. Evaluate accuracy against relevant
  application outputs and model, parameter and input uncertainty. [Numerical accuracy](docs/numerical_accuracy.md#2-engineering-targets-and-invariants)
  defines provisional engineering targets, not new runtime defaults
  or permission to relax existing tolerances, physical limits or safety checks.
- Construct mass/energy conservation from shared physical exchanges. Distinguish
  actual exchanged energy from instantaneous observations and commands. Record
  remaining coupling errors independently, both signed and cumulatively absolute;
  do not hide them with retrospective balance corrections. Conservation alone
  proves neither temporal accuracy nor physical validity.
- Record accepted integration steps with their actual simulation times and step
  sizes. Preserve committed state across rejected solver trials. Verify energy
  conservation and document model assumptions and numerical tolerances.

## Development

- Prefer small, working, reviewable increments. Separate feasibility studies,
  implementation and extensive validation where practical; reuse models, tests
  and investigations. Do not expand unrequested architecture or generalize
  speculatively. If scope grows unexpectedly, finish a working intermediate state
  and document its limitations.
- Before numerical optimization, question whether a calculation is needed, can be
  analytical/direct or more simply coupled, or can reuse held commands, unchanged
  boundaries or established libraries. Avoid nested/repeated work. Optimize measured
  bottlenecks against relevant system metrics; preserve state isolation and rollback
  without requiring full state copies or extensive diagnostics everywhere.
- Use focused synthetic tests and a few representative scenarios. Large benchmark
  matrices, annual runs, sensitivity studies and extensive convergence analyses
  require a concrete open decision or evidence need.
- Use `uv` for dependencies and keep `uv.lock` in sync when dependencies change.
- Follow PEP 8 and the repository's Ruff configuration. Write code and comments
  in English.
- Before handing off code changes, run `uv run --locked ruff check .`,
  `uv run --locked ruff format --check .`, and `uv run --locked pytest`.
  For documentation-only changes, review the documentation and Git diff;
  a full test suite is not required.
- For configuration changes, validate the synthetic thermal-loop example with
  `uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml`.
  Once the simulation runtime is implemented, also verify changes to simulation
  behavior by running the relevant example through its YAML entry point.
- After changes to numerical hotpaths or runtime architecture, run suitable
  deterministic work regressions and the short stored-reference performance check
  documented in [performance](docs/performance.md). Assess speed together with
  result accuracy and conservation. Do not raise reference limits merely to pass;
  explicitly disclose significant regressions in the final handoff.
- After substantial runtime or architecture changes, run a short end-to-end
  benchmark of the complete reference plant. Reuse the independent seasonal
  windows in `scripts/benchmark_modular_seasons.py`; keep long benchmarks out
  of the mandatory unit-test run.
- Use small synthetic fixtures for tests and public examples. Keep private site
  measurements and unreviewed third-party data out of the public repository.
- Keep `projects/` limited to maintained applications. Each project README must
  list its supported scenario entry points, plant/control files and variant
  purpose. Update existing configurations; retain a new variant only for an
  ongoing physical or validation question. No agent/task-specific projects.
- Put disposable configurations and runs together under ignored `scratch/`;
  remove them after extracting required evidence. Preserve obsolete configuration
  in Git, or in shared test fixtures only where executable regressions need it.
- Keep full results only for current work and explicitly retained references.
  Protect reference runs with `.keep`; inspect `scripts/manage_results.py` before
  large runs and at handoff. The local `results/` budget is 5 GiB by default;
  disclose a required exception. Prune only explicitly selected disposable runs,
  retaining compact provenance/metrics needed by maintained evidence. Never
  reduce accepted-step recording or relax numerical settings to save disk space.

## Documentation

Keep these binding rules compact. Use [docs/architecture.md](docs/architecture.md)
for long-term architecture, responsibilities, interfaces and rationale. Put detailed
implementation descriptions and investigations in separate linked documents.
Resolve conflicting normative statements locally; preserve historical descriptions
with their scope and do not imply runtime capabilities without implementation.

## Language conventions

- Communicate and hand off tasks in German. Summarize results, relevant measured
  values, decisions, limitations, tests, commit ID and branch in the final chat.
- Do not create separate result reports for ordinary implementation, integration
  or bugfix tasks unless explicitly requested. Keep durable technical documentation
  in English; prefer extending existing documents over new task-specific files.
- Write source code, identifiers, comments, docstrings and test descriptions in English.
- Write architecture documentation and technical interface contracts in English.
- Do not rewrite existing documents solely to change their language.
