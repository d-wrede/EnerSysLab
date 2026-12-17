"""CLI adaptation using the shared result and optional profiling machinery."""

import hashlib
import json
from contextlib import ExitStack
from time import perf_counter
from unittest.mock import patch

from enersyslab.diagnostics.duration import parse_duration
from enersyslab.modular_config import load_modular


def modular_command(args):
    simulate = args.command.startswith("simulate")
    duration = None
    if simulate:
        duration = (
            parse_duration(args.duration) if args.duration else args.duration_s
        )
        if args.profiler and not args.profile:
            raise ValueError("--profiler requires --profile")
    config = load_modular(
        args.scenario, initial_state_from=args.initial_state_from
    )
    target = config.scenario.duration_s
    if duration is not None:
        config = load_modular(
            args.scenario,
            initial_state_from=args.initial_state_from,
            duration_s=duration,
        )
    if not simulate:
        print(
            f"Modular configuration valid: "
            f"{len(config.plant.components)} components, "
            f"{config.scenario.duration_s:g} s"
        )
        return 0
    from enersyslab.result_processing import apply_cli_requests

    apply_cli_requests(config.scenario, args)
    overrides = dict(
        duration_s=duration,
        configured_target_duration_s=target,
        initial_state_from=str(args.initial_state_from)
        if args.initial_state_from
        else None,
        effective_configuration_sha256=hashlib.sha256(
            json.dumps(config.model_dump(), sort_keys=True).encode()
        ).hexdigest(),
    )
    if args.profile:
        result = run_profiled_modular(args, config, overrides)
    else:
        from enersyslab.modular_runtime import build_modular

        runtime = build_modular(config)
        runtime.simulation.capture_audits = False
        runtime.run_overrides = overrides
        result = runtime.export(args.output)
    print(
        f"Modular balance checks: {'OK' if result['passed'] else 'FAILED'}; "
        f"{result['accepted_intervals']} accepted intervals"
    )
    if (args.output / "energy_balance.json").exists():
        from enersyslab.results import read_result_json
        from enersyslab.run_summary import summary_lines

        balances = read_result_json(args.output / "energy_balance.json")
        print("\n".join(summary_lines(balances, args.output)))
    else:
        print(f"Results: {args.output}")
    return 0 if result["passed"] else 1


def run_profiled_modular(args, config, overrides):
    from enersyslab.diagnostics.instrumentation import (
        Timings,
        instrument_runtime,
        optional_profiler,
        reproducibility,
        write_diagnostics,
    )
    from enersyslab.modular_runtime import build_modular

    profiler = optional_profiler(args.profiler)
    timings = Timings()
    start = perf_counter()
    if profiler:
        profiler.start()
    try:
        with ExitStack() as patches:
            with timings.scope("phase.construction"):
                runtime = build_modular(config)
                runtime.simulation.capture_audits = False
                runtime.run_overrides = overrides
                metadata = reproducibility(
                    args.scenario,
                    config.plant,
                    config.scenario,
                    "pyinstrument+lightweight" if profiler else "lightweight",
                    args.initial_state_from,
                    configuration=config,
                )
                runtime.performance_run = metadata
                solver = instrument_runtime(
                    runtime, config.plant, timings, patches
                )
                parts = getattr(runtime, "assemblies", {"assembly": None})
                for name, part in parts.items():
                    view = part.view if part else runtime
                    coordinator = view.coordinator
                    for method in ("step", "prepare_sample", "install_sample"):
                        if hasattr(coordinator, method):
                            patches.enter_context(
                                patch.object(
                                    coordinator,
                                    method,
                                    timings.wrap(
                                        getattr(coordinator, method),
                                        "group." + method,
                                        name,
                                        type(coordinator).__name__,
                                    ),
                                )
                            )
                    external = getattr(coordinator, "external", None)
                    members = (
                        getattr(external, "members", (external,))
                        if external
                        else ()
                    )
                    for index, member in enumerate(members):
                        layout = (
                            config.plant.assemblies[name]
                            if part
                            else config.plant.layout
                        )
                        identity = layout.stores[index]
                        for method in (
                            "trial",
                            "copy_trial_model",
                            "advance_trial_model",
                            "prepare_commit",
                        ):
                            if not hasattr(member, method):
                                continue
                            patches.enter_context(
                                patch.object(
                                    member,
                                    method,
                                    timings.wrap(
                                        getattr(member, method),
                                        "tes." + method,
                                        identity,
                                        "TES-1D",
                                    ),
                                )
                            )
                    assembly = getattr(coordinator, "assembly", None)
                    supervisor = getattr(assembly, "supervisor", None)
                    if supervisor:
                        method = supervisor.network_interval
                        patches.enter_context(
                            patch.object(
                                supervisor,
                                "network_interval",
                                timings.wrap(
                                    method,
                                    "group.routing",
                                    name,
                                    "RoutingSupervisor",
                                ),
                            )
                        )
            import enersyslab.modular_results as recorded
            import enersyslab.results as writers
            import enersyslab.routed_assembly as routed

            for module, method, operation in (
                (recorded, "storage_observations", "recording.storage"),
                (routed, "storage_observations", "recording.storage"),
                (writers, "write_trace", "export.trace"),
                (writers, "write_result_json", "export.json"),
                (writers, "write_manifest", "export.manifest"),
            ):
                patches.enter_context(
                    patch.object(
                        module,
                        method,
                        timings.wrap(getattr(module, method), operation),
                    )
                )
            patches.enter_context(
                patch.object(
                    runtime,
                    "run",
                    timings.wrap(runtime.run, "phase.simulation"),
                )
            )
            with timings.scope("phase.export"):
                result = runtime.export(args.output)
    finally:
        if profiler:
            profiler.stop()
    total = perf_counter() - start
    simulation = (
        timings.operations[("phase.simulation", "", "")].inclusive_ns / 1e9
    )
    export = (
        timings.operations[("phase.export", "", "")].inclusive_ns / 1e9
        - simulation
    )
    summary = dict(
        **metadata,
        total_wall_s=total,
        simulation_wall_s=simulation,
        export_wall_s=export,
        initialization_wall_s=timings.operations[
            ("phase.construction", "", "")
        ].inclusive_ns
        / 1e9,
        actually_simulated_duration_s=config.scenario.duration_s,
        configured_target_duration_s=overrides["configured_target_duration_s"],
        overrides=overrides,
        estimated_target_wall_s=total
        - simulation
        + simulation
        * overrides["configured_target_duration_s"]
        / config.scenario.duration_s,
        limitations=[
            "Runtime estimate assumes unchanged seasonal coupling cost.",
            "Loading and diagnostics generation are excluded from wall time.",
            "Group cost includes shared physical and controller work; "
            "no artificial component attribution.",
            "Full rollback fingerprints disabled; accepted/rejected "
            "counters remain native PathSim decisions.",
        ],
    )
    write_diagnostics(args.output, timings, solver, summary, profiler)
    return result
