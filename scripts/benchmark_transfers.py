"""Experimental A/B tests of adapter publication and PathSim channel transfers.

Only run instances change; production models and libraries are untouched.
Example: uv run --locked --extra tes-1d python scripts/benchmark_transfers.py
SCENARIO_OR_PROFILED_RUN --output /tmp/transfer-experiment --repeats 3
"""

import argparse
import hashlib
import inspect
import json
import statistics
import textwrap
import types
from pathlib import Path
from time import perf_counter

import numpy as np
import yaml
from pathsim import Connection, Simulation

from enersyslab.adapters import tes_1d_coupled as adapter
from enersyslab.config import load_configuration
from enersyslab.diagnostics.duration import override_duration
from enersyslab.simulation import build_simulation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--days", type=int, nargs="+", default=[1, 7])
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    scenario_path = args.scenario
    if scenario_path.is_dir():
        summary = json.loads(
            (
                scenario_path / "diagnostics" / "performance_summary.json"
            ).read_text()
        )
        effective = summary["effective_configuration"]
        snapshot = args.output / "configuration"
        snapshot.mkdir(parents=True, exist_ok=True)
        for name in ("plant", "controls"):
            (snapshot / f"{name}.yaml").write_text(
                yaml.safe_dump(effective[name], sort_keys=False)
            )
        scenario = dict(effective["scenario"])
        scenario.update(plant="plant.yaml", controls="controls.yaml")
        scenario_path = snapshot / "scenario.yaml"
        scenario_path.write_text(yaml.safe_dump(scenario, sort_keys=False))
    plant, configured = load_configuration(scenario_path)
    if plant.solar_routing or not any(
        c.model == "stratified_water_1d" for c in plant.components.values()
    ):
        parser.error(
            "Experiment requires the single-storage TES weather runtime"
        )
    source = textwrap.dedent(
        inspect.getsource(adapter.TwoCircuitStorage.update)
    )
    needle = (
        "    for channel, value in enumerate(values):\n"
        "        self.outputs[channel] = value"
    )
    if source.count(needle) != 1:
        raise RuntimeError("Publication source changed; review experiment")
    source = source.replace(
        needle,
        "    self.outputs.update_from_array(values)",
    )
    namespace = {}
    exec(
        compile(source, "<experimental bulk publication>", "exec"),
        vars(adapter),
        namespace,
    )
    bulk_update = namespace["update"]
    records = []
    reference = {}
    reference_csv = {}
    for days in args.days:
        modes = (
            ["baseline", "bulk", "bundled", "both"]
            if days == 1
            else ["baseline", "both"]
        ) * args.repeats
        scenario = override_duration(configured, days * 86400)
        for index, mode in enumerate(modes):
            runtime = build_simulation(plant, scenario)
            n = len(runtime.storage.channels)
            if mode in ("bulk", "both"):
                runtime.storage.update = types.MethodType(
                    bulk_update, runtime.storage
                )
            if mode in ("bundled", "both"):
                old = runtime.simulation
                options = scenario.solver
                runtime.simulation = Simulation(
                    old.blocks,
                    [
                        Connection(
                            runtime.storage[list(range(n))],
                            runtime.scope[list(range(n))],
                        )
                    ]
                    + old.connections[n:],
                    events=old.events,
                    Solver=type(old.engine),
                    log=False,
                    dt=min(
                        options.initial_dt_s,
                        options.max_dt_s,
                        scenario.duration_s,
                    ),
                    dt_max=min(options.max_dt_s, scenario.duration_s),
                    tolerance_lte_abs=options.absolute_tolerance,
                    tolerance_lte_rel=options.relative_tolerance,
                )
            start = perf_counter()
            runtime.run()
            elapsed = perf_counter() - start
            times, data = runtime.scope.read()
            digest = hashlib.sha256(
                times.tobytes()
                + data.tobytes()
                + np.asarray(runtime.scope.step_sizes).tobytes()
                + json.dumps(
                    runtime.scope.observations, sort_keys=True
                ).encode()
            ).hexdigest()
            reference.setdefault(days, digest)
            assert reference[days] == digest, (days, mode)
            directory = args.output / f"{days}d-{index}-{mode}"
            start = perf_counter()
            balances = runtime.export(directory)
            export_s = perf_counter() - start
            assert all(v["within_tolerance"] for v in balances.values())
            csv_hashes = {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(directory.glob("*.csv"))
            }
            reference_csv.setdefault(days, csv_hashes)
            assert reference_csv[days] == csv_hashes, (days, mode, "CSV")
            record = dict(
                days=days,
                mode=mode,
                simulation_s=elapsed,
                export_s=export_s,
                channels=n,
                connections=len(runtime.simulation.connections),
                accepted_steps=len(times) - 1,
                trace_identical=True,
            )
            records.append(record)
            print(json.dumps(record), flush=True)
    summary = []
    for days in args.days:
        for mode in ("baseline", "bulk", "bundled", "both"):
            group = [
                r for r in records if r["days"] == days and r["mode"] == mode
            ]
            if group:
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
                    )
                )
    (args.output / "measurements.json").write_text(
        json.dumps(dict(records=records, medians=summary), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
