# EnerSysLab
Modular framework for dynamic energy system simulation, control development, and design optimization.

The repository includes versioned Pydantic configuration contracts and a YAML
validation CLI. See [examples/thermal_loop](examples/thermal_loop/README.md)
for the synthetic water-loop example. Simulation models and the PathSim runtime
are not implemented yet.

```bash
uv run enersyslab validate examples/thermal_loop/scenarios/synthetic.yaml
```

## Development

Install [uv](https://docs.astral.sh/uv/) and set up the development environment:

```bash
uv sync --locked --dev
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
