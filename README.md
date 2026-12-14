# EnerSysLab
Modular framework for dynamic energy system simulation, control development, and design optimization.

The [architecture and documentation index](docs/architecture.md) describe current
contracts. [Numerical methods](docs/numerical_methods.md) explain physical coupling;
[numerical accuracy](docs/numerical_accuracy.md) covers error budgets, validation
and current application recommendations.
The repository currently provides an installable Python package and development
tooling, versioned Pydantic configuration contracts, and YAML validation and
simulation commands. The first runtime builds a PathSim graph for mixed water
storage, prescribed flow, ideal heating and demand, with accepted-step traces
and energy balances. PathSim is pinned to 0.32.1.

The package uses the `src` layout (`src/enersyslab/`). Further package directories
will be created when they contain code; the architecture's directory tree is a
plan for future boundaries.

See [examples/thermal_loop](examples/thermal_loop/README.md) for a public thermal
loop configuration with entirely synthetic parameters. Validate it with:

```bash
uv run --locked enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
uv run --locked enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml --output results/thermal_loop
```

Local DWD TRY files can be prepared offline with
`uv run --locked enersyslab import-try <source.dat> --output <directory>`.
This produces hourly SI weather CSV and JSON provenance for the independent
`WeatherProvider`. See the [time conventions and usage](docs/weather/schloss_tempelhof_try.md#offline-import-and-runtime-queries).

## Development

Install [uv](https://docs.astral.sh/uv/), then run these commands from a fresh
checkout's root. Python 3.13 is selected by `.python-version`; uv downloads it
if needed. Initial setup requires access to the Python and package downloads.

```bash
uv sync --locked
uv run ruff check .
uv run pytest
```

`uv sync` installs the package in editable mode and includes the `dev` group
(Ruff and pytest) by default. Verify the installed package with:

```bash
uv run python -c "import enersyslab; print(enersyslab.__file__)"
```

In VS Code, install the recommended Python and Ruff extensions. Python files
are formatted with Ruff on save; explicit saves also apply safe lint fixes and
sort imports. Ruff rules and the line length are configured in `pyproject.toml`.

The interpreter paths in `.vscode/settings.json` target Linux/WSL. If VS Code
previously selected `.venv` as the interpreter, run **Python: Select Interpreter**
and select `.venv/bin/python`, then run **Developer: Reload Window**. Ruff also
uses this executable explicitly to avoid treating the `.venv` directory as a
program.

Run the same checks as GitHub Actions locally:

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

Commit `uv.lock` and `.python-version` along with the project configuration so CI
uses the same dependencies and Python version. CI runs on pushes, pull requests,
and manual dispatches.

After intentionally changing dependencies in `pyproject.toml`, update the lock
file and environment with `uv lock` and `uv sync --locked`.

Build an installable wheel and source distribution with:

```bash
uv build
```

The [Schloss Tempelhof TRY example](projects/schloss_tempelhof/README.md) adds
solar thermal collection, biomass backup, synthetic heating demand and local
controllers. It documents offline radiation transposition, assumptions and
reproduction commands. See the [annual run record](docs/schloss_tempelhof_run.md)
for energy metrics and native-trace verification.

Plot a completed run without its source YAML, weather files or TES-1D:

```bash
uv run --locked enersyslab plot results/my-run
uv run --locked enersyslab plot results/my-run --start-s 3600 --end-s 7200
uv run --locked enersyslab plot results/my-run --show
uv run --locked enersyslab plot results/my-run --full-resolution
uv run --locked enersyslab plot results/my-run --max-points 20000
```

PNG files and `plot_manifest.json` are written to `<run-directory>/plots` by
default; `--output <directory>` selects another destination. The default uses
Matplotlib's headless Agg backend and closes all figures. `--show` additionally
opens the figures using the configured interactive Matplotlib backend.
Plots automatically limit each curve to 8,760 points for a year and 50,000
for long runs. A monthly window gets a budget of four points per hour
(2,880 for 30 days, 2,976 for 31 days). Time windows are selected before
reduction. `--full-resolution` retains all original points in that window;
`--max-points` overrides the automatic budget. These options cannot be combined.
Time-based min/max selection retains native extrema and timestamps; discrete
curves retain transitions while the budget permits. Reduced plots cannot show
every high-frequency control oscillation. The native CSVs and energy balances
remain unchanged. See [plotting details](docs/plotting.md) for budgets, timing,
manifest fields and performance measurements.

Times remain native accepted steps, displayed in hours since the run origin.
Temperatures use °C, cumulative energies MWh, powers kW and step sizes seconds.
Power derived from energy differences is drawn over its actual integration
interval, including intervals intersecting a selected detail range. The view
range does not rebase energy or resample data.

Every exported component gets its own plots, regardless of component ID or
model selection. New runs export component inlet/outlet temperatures, actual
supply setpoint/temperature, applied heat commands and pump flow commands where
available. Missing optional channels in older runs simply omit those curves.
TES-1D runs include a layer temperature plot labelled with cell-centre heights
above the bottom. The saved manifest declares result version, time reference,
component models, channel units/timing and layer ordering/heights. Unversioned
older runs remain readable using their SI column suffixes; absent signals are
not reconstructed from source inputs.

Regular `validate` and `simulate` also recognize modular YAML. Modular Solar-70
exports use these same plot/replay/restart/profiling tools; see the
[complete usage sequence](projects/schloss_tempelhof/README.md#modular-solar-70-entry-points).
The explicit `validate-modular` and `simulate-modular` commands remain supported.

### Offline PTES replay

```bash
uv run --locked enersyslab replay results/schloss_tempelhof/solar_70
```

Open the generated `replay.html` locally for the interactive annual film.
See [replay documentation](docs/replay.md) for development, required saved
channels, assumptions and the Tempelhof source-data acceptance checks.

### Simulation performance

```bash
uv run --locked enersyslab simulate examples/thermal_loop/scenarios/synthetic.yaml \
  --duration 30m --profile --output results/loop-profile
# Add --extra profiling to uv and --profiler pyinstrument for sampled stacks.
```

Diagnostics are saved in the selected run directory under `diagnostics/`.
See [performance diagnostics](docs/performance.md) for duration overrides,
optional profilers, runtime estimates, measured overhead and optimization findings.

Weather runtimes bundle storage recording channels through PathSim's public
multi-channel connections. TES output publication uses bulk register updates,
including the buffer/routing suffix. Native results and solver behavior remain
unchanged; see the [production transfer comparison](docs/performance.md#production-recording-transfers)
for exact-equivalence checks and separate single-store/direct-buffer measurements.
