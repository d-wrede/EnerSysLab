"""Observe accepted histories without solver or control changes."""

from enersyslab.thermal_metrics import enrich_traces
from enersyslab.thermal_reporting import bind_exchanges, calendar_metrics


def evaluate(
    traces, components, media, assemblies, options=None, offset=0, volumes=None
):
    """Shared calculation for runtime results and older native archives."""
    bind_exchanges(traces, assemblies)
    summaries = enrich_traces(traces, components, media, options, volumes)
    return dict(
        components=summaries,
        calendar=calendar_metrics(traces, summaries, time_offset_s=offset),
    )


def runtime_diagnostics(runtime, result):
    """Compatibility access to the shared native preparation."""
    from enersyslab.modular_results import prepare_routed

    bundle = getattr(runtime, "result_bundle", None)
    if bundle is None:
        bundle = prepare_routed(runtime, result)
        runtime.result_bundle = bundle
    return bundle.documents["thermal_metrics.json"]
