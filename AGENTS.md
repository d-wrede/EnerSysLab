# AGENTS.md

This repository develops a Python framework for dynamic energy-system simulation and
control. The first application is a thermal system with seasonal pit thermal energy
storage (PTES).

## Architecture

Read [docs/architecture.md](docs/architecture.md) before changing model, control,
configuration, data, or simulation interfaces. Update it alongside deliberate changes
to those contracts.

- Keep plant topology and design parameters, controller configuration, scenario
  inputs, and runtime state separate. Define installations in YAML and validate the
  configuration before execution. Declare units explicitly and use SI internally.
- Keep physical models, controllers, and runtime data providers independent of
  PathSim. The integration layer builds the PathSim graph. PathSim owns numerical
  integration, scheduling, and simulation events.
- Keep weather preprocessing offline. Preserve source metadata and timestamp
  conventions. Interpolate temperature as specified by the scenario and preserve
  hourly irradiation when supplying interval-mean irradiance at subhourly times.
- Record accepted integration steps with their actual simulation times and step
  sizes. Preserve committed state across rejected solver trials. Verify energy
  conservation and document model assumptions and numerical tolerances.

## Development

- Use `uv` for dependencies and keep `uv.lock` in sync when dependencies change.
- Follow PEP 8 and the repository's Ruff configuration. Write code and comments
  in English.
- Before handing off changes, run `uv run --locked ruff check .`,
  `uv run --locked ruff format --check .`, and `uv run --locked pytest`.
- For configuration changes, validate the synthetic thermal-loop example with
  `uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml`.
  Once the simulation runtime is implemented, also verify changes to simulation
  behavior by running the relevant example through its YAML entry point.
- Use small synthetic fixtures for tests and public examples. Keep private site
  measurements and unreviewed third-party data out of the public repository.

## Language conventions

- Communicate with the client in German.
- Write investigation reports, benchmark analyses and result reports in German.
- Write source code, identifiers, comments, docstrings and test descriptions in English.
- Write architecture documentation and technical interface contracts in English.
- Do not rewrite existing documents solely to change their language.
