"""Compare production transfers with explicit legacy scalar transfers.

Example: uv run --locked --extra tes-1d python scripts/benchmark_transfers.py
SCENARIO --output /tmp/transfer-experiment --repeats 3
Private configurations and traces stay in the requested output folder.
"""

import argparse
import hashlib
import inspect
import json
import platform
import statistics
import subprocess
import textwrap
import types
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter

import numpy as np
import yaml
from pathsim import Connection, Simulation

from enersyslab.config import load_configuration
from enersyslab.diagnostics.duration import override_duration
from enersyslab.simulation import build_simulation


def replace_once(source, old, new):
    """Fail closed when the publication implementation changes."""
    if source.count(old) != 1:
        raise RuntimeError(
            "Publication source changed; review legacy reference"
        )
    return source.replace(old, new)


def scalar_update(cls, replacements, **extra):
    source = textwrap.dedent(inspect.getsource(cls.update))
    for old, new in replacements:
        source = replace_once(source, old, new)
    namespace = {}
    exec(
        compile(source, "<legacy scalar publication>", "exec"),
        dict(cls.update.__globals__, **extra),
        namespace,
    )
    return namespace["update"]


def legacy_transfers(runtime):
    """Restore only scalar publication and recorder wiring on a fresh instance.

    This is the reference implementation, never applied to the production mode.
    Equations and state selection are compiled from production methods;
    guarded replacements restore the old loops. No library is patched.
    """
    storage = runtime.storage
    if storage is not None:
        from enersyslab.adapters.tes_1d_coupled import TwoCircuitStorage

        base = scalar_update(
            TwoCircuitStorage,
            [
                (
                    "    self.outputs.update_from_array(values)",
                    "    for channel, value in enumerate(values):\n"
                    "        self.outputs[channel] = value",
                )
            ],
        )
        if runtime.scenario and hasattr(storage, "routing_energies"):
            from enersyslab.adapters.solar_routing import RoutedStorage

            update = scalar_update(
                RoutedStorage,
                [
                    ("super().update(t)", "_legacy_base(self, t)"),
                    (
                        "    self.outputs[offset : offset + 1 + "
                        "len(self.rate_names)] = [\n"
                        "        values[0],\n        *values[1],\n    ]",
                        "    for i, value in enumerate("
                        "[values[0], *values[1]]):\n"
                        "        self.outputs[offset + i] = value",
                    ),
                    (
                        "    self.outputs[\n"
                        "        offset + 1 + len(self.rate_names) : offset\n"
                        "        + 1\n        + len(self.rate_names)\n"
                        "        + len(self.observation_names)\n"
                        "    ] = observations",
                        "    for i, value in enumerate(observations):\n"
                        "        self.outputs[offset + 1 + "
                        "len(self.rate_names) + i] = value",
                    ),
                ],
                _legacy_base=base,
            )
        else:
            update = base
        storage.update = types.MethodType(update, storage)
    old = runtime.simulation
    source = old.blocks[0]
    count = (
        len(storage.channels)
        if storage is not None
        else len(runtime.channels) - 2
    )
    options = runtime.scenario.solver
    runtime.simulation = Simulation(
        old.blocks,
        [Connection(source[i], runtime.scope[i]) for i in range(count)]
        + old.connections[1:],
        events=old.events,
        Solver=type(old.engine),
        log=False,
        dt=min(
            options.initial_dt_s, options.max_dt_s, runtime.scenario.duration_s
        ),
        dt_max=min(options.max_dt_s, runtime.scenario.duration_s),
        tolerance_lte_abs=options.absolute_tolerance,
        tolerance_lte_rel=options.relative_tolerance,
    )
    return runtime


def digest_trace(runtime):
    times, data = runtime.scope.read()
    return hashlib.sha256(
        times.tobytes()
        + data.tobytes()
        + np.asarray(runtime.scope.step_sizes).tobytes()
        + json.dumps(
            getattr(runtime.scope, "observations", []), sort_keys=True
        ).encode()
    ).hexdigest()


def source_hashes():
    root = Path(__file__).resolve().parents[1]
    paths = [
        root / "uv.lock",
        *sorted((root / "src").rglob("*.py")),
        Path(__file__),
    ]
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in paths
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--days", type=int, nargs="+", default=[1, 7])
    args = parser.parse_args()
    if args.repeats < 1 or any(d < 1 for d in args.days):
        parser.error("repeats and days must be positive")
    args.output.mkdir(parents=True, exist_ok=False)
    scenario_path = args.scenario
    if scenario_path.is_dir():
        effective = json.loads(
            (
                scenario_path / "diagnostics" / "performance_summary.json"
            ).read_text()
        )["effective_configuration"]
        snapshot = args.output / "configuration"
        snapshot.mkdir()
        for name in ("plant", "controls"):
            (snapshot / f"{name}.yaml").write_text(
                yaml.safe_dump(effective[name], sort_keys=False)
            )
        scenario = dict(effective["scenario"])
        scenario.update(plant="plant.yaml", controls="controls.yaml")
        scenario_path = snapshot / "scenario.yaml"
        scenario_path.write_text(yaml.safe_dump(scenario, sort_keys=False))
    plant, configured = load_configuration(scenario_path)
    if configured.weather is None:
        parser.error("Requires a weather runtime")
    hashes = source_hashes()
    effective = dict(
        plant=plant.model_dump(mode="json"),
        scenario=configured.model_dump(mode="json"),
    )
    if configured.controls:
        effective["controls"] = yaml.safe_load(
            Path(configured.controls).read_text()
        )
    encoded = json.dumps(effective, sort_keys=True).encode()
    (args.output / "effective_configuration.json").write_bytes(encoded)
    inputs = [
        Path(configured.weather.weather_csv),
        Path(configured.weather.solar_csv),
        *configured._source_files,
    ]
    if configured.controls:
        inputs.append(Path(configured.controls))
    if configured.demand_csv:
        inputs.append(Path(configured.demand_csv))
    input_hashes = {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs
    }
    versions = {}
    for package in ("numpy", "pathsim", "thermal-energy-storage-1d"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = None
    provenance = dict(
        versions=versions,
        revision=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        dirty_status=subprocess.check_output(
            ["git", "status", "--porcelain"], text=True
        ),
        python=platform.python_version(),
        platform=platform.platform(),
        processor=platform.processor(),
        source_hashes=hashes,
        input_hashes=input_hashes,
        effective_configuration_sha256=hashlib.sha256(encoded).hexdigest(),
    )
    records, reference, reference_csv = [], {}, {}
    for days in args.days:
        scenario = override_duration(configured, days * 86400)
        for index, mode in enumerate(
            ["baseline", "production"] * args.repeats
        ):
            assert source_hashes() == hashes, (
                "Sources changed during benchmark"
            )
            start = perf_counter()
            runtime = build_simulation(plant, scenario)
            construction_s = perf_counter() - start
            provenance.setdefault(
                "output_channels",
                runtime.channels
                if hasattr(runtime, "channels")
                else runtime.storage.channels,
            )
            start = perf_counter()
            if mode == "baseline":
                legacy_transfers(runtime)
            reference_setup_s = perf_counter() - start
            start = perf_counter()
            runtime.run()
            elapsed = perf_counter() - start
            digest = digest_trace(runtime)
            reference.setdefault(days, digest)
            assert reference[days] == digest, (days, mode)
            directory = args.output / f"{days}d-{index}-{mode}"
            start = perf_counter()
            balances = runtime.export(directory)
            export_s = perf_counter() - start
            assert all(v["within_tolerance"] for v in balances.values())
            csv_hashes = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(directory.glob("*.csv"))
            }
            reference_csv.setdefault(days, csv_hashes)
            assert reference_csv[days] == csv_hashes, (days, mode, "CSV")
            times, data = runtime.scope.read()
            record = dict(
                days=days,
                mode=mode,
                simulation_s=elapsed,
                construction_s=construction_s,
                reference_setup_s=reference_setup_s,
                export_s=export_s,
                channels=data.shape[0],
                connections=len(runtime.simulation.connections),
                accepted_steps=len(times) - 1,
                trace_identical=True,
                trace_sha256=digest,
                csv_sha256=csv_hashes,
            )
            records.append(record)
            print(
                json.dumps(
                    {k: v for k, v in record.items() if k != "csv_sha256"}
                ),
                flush=True,
            )
    assert source_hashes() == hashes, "Sources changed during benchmark"
    assert all(
        hashlib.sha256(Path(p).read_bytes()).hexdigest() == h
        for p, h in input_hashes.items()
    ), "Inputs changed"
    summary = []
    for days in args.days:
        for mode in ("baseline", "production"):
            group = [
                r for r in records if r["days"] == days and r["mode"] == mode
            ]
            summary.append(
                dict(
                    days=days,
                    mode=mode,
                    repeats=len(group),
                    median_simulation_s=statistics.median(
                        r["simulation_s"] for r in group
                    ),
                    minimum_s=min(r["simulation_s"] for r in group),
                    maximum_s=max(r["simulation_s"] for r in group),
                    median_construction_s=statistics.median(
                        r["construction_s"] for r in group
                    ),
                    median_export_s=statistics.median(
                        r["export_s"] for r in group
                    ),
                )
            )
    (args.output / "measurements.json").write_text(
        json.dumps(
            dict(provenance=provenance, records=records, medians=summary),
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
