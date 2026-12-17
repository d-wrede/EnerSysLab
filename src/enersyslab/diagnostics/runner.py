"""CLI orchestration; ordinary execution does not import this module."""

from contextlib import ExitStack
from pathlib import Path
from time import perf_counter_ns

from enersyslab.config import Controls, load_configuration, read_yaml
from enersyslab.diagnostics.duration import override_duration
from enersyslab.diagnostics.instrumentation import (
    Timings,
    instrument_functions,
    instrument_roles,
    instrument_runtime,
    optional_profiler,
    reproducibility,
    write_diagnostics,
)


def run_profiled(args, duration):
    # Check the optional dependency before expensive work or output.
    profiler = optional_profiler(args.profiler)
    timings = Timings()
    start = perf_counter_ns()
    if profiler:
        profiler.start()
    try:
        with ExitStack() as patches:
            with timings.scope("phase.setup"):
                instrument_functions(timings, patches)
            with timings.scope("phase.loading"):
                plant, configured = load_configuration(
                    args.scenario, initial_state_from=args.initial_state_from
                )
                scenario = override_duration(configured, duration)
                from enersyslab.result_processing import apply_cli_requests

                apply_cli_requests(scenario, args)
                scenario.validate_for(plant)
                controls = (
                    Controls.model_validate(read_yaml(Path(scenario.controls)))
                    if scenario.controls
                    else None
                )
            # Provider patches are already active; add role-specific scopes.
            with ExitStack() as roles:
                instrument_roles(timings, roles, plant, controls)
                from enersyslab.simulation import build_simulation

                with timings.scope("phase.construction"):
                    runtime = build_simulation(plant, scenario)
                    solver = instrument_runtime(runtime, plant, timings, roles)
                with timings.scope("phase.simulation"):
                    runtime.run()
                simulation_end = runtime.simulation.time
            metadata = reproducibility(
                args.scenario,
                plant,
                scenario,
                "pyinstrument+lightweight" if profiler else "lightweight",
                args.initial_state_from,
            )
            metadata["overrides"] = {"duration_s": duration}
            metadata["configured_target_duration_s"] = configured.duration_s
            runtime.manifest["performance_run"] = metadata
            with timings.scope("phase.export"):
                balances = runtime.export(args.output)
    finally:
        if profiler:
            profiler.stop()
    total_s = (perf_counter_ns() - start) / 1e9

    def phase(name):
        return timings.operations[("phase." + name, "", "")].inclusive_ns / 1e9

    execution, export = phase("simulation"), phase("export")
    initialization = sum(
        phase(name) for name in ("setup", "loading", "construction")
    )
    fixed_other = max(0, total_s - initialization - execution - export)
    summary = dict(
        **metadata,
        actually_simulated_duration_s=simulation_end,
        total_wall_s=total_s,
        initialization_wall_s=initialization,
        simulation_wall_s=execution,
        export_wall_s=export,
        other_wall_s=fixed_other,
        simulated_seconds_per_wall_second=simulation_end / execution,
        estimated_target_wall_s=(
            initialization
            + fixed_other
            + execution * configured.duration_s / simulation_end
            + export
        ),
        estimation_policy="Fixed initialization/metadata + scaled execution + "
        "short-run export; export growth is not estimated.",
        limitations=[
            "Season, adaptive steps and evolving states change cost.",
            "Export can grow nonlinearly; short-run export is a baseline.",
            "Wall-clock timings are measured; Pyinstrument is statistical.",
            "Diagnostics generation and console output excluded from timings.",
            "Routing groups shared physical/controller work in its adapter.",
        ],
    )
    write_diagnostics(args.output, timings, solver, summary, profiler)
    return balances
