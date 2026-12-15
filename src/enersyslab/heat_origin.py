"""Passive pooled heat-origin accounting on shared accepted water exchanges.

This is an inventory allocation convention, independent of water temperature
and stratification. The reference is the existing water inventory at 0 deg C.
Initial heat and environmental gains have unknown origin. Heat inputs mix their
energy labels within each store; withdrawals and losses remove labels in the
same proportion. It does not claim spatial source tracing inside a PTES.
"""

from math import isfinite

ORIGINS = ("solar", "pellet", "unknown")


def origin_interval(previous, incoming, discharge_j, loss_j):
    """Return immutable inventory, delivery and loss allocations.

    All arguments are actual interval energies. Negative losses are external
    gains with unknown origin. No physical state or exchange is modified.
    """
    if any(
        not isfinite(x) or x < 0 for x in (*previous, *incoming, discharge_j)
    ):
        raise ValueError("Invalid origin inventory or exchange")
    if not isfinite(loss_j):
        raise ValueError("Invalid origin loss")
    pool = tuple(
        a + b + (max(0.0, -loss_j) if i == 2 else 0.0)
        for i, (a, b) in enumerate(zip(previous, incoming, strict=True))
    )
    total = sum(pool)
    removed = discharge_j + max(0.0, loss_j)
    if removed > total + 1e-3:
        raise ValueError("Origin withdrawal exceeds physical inventory")
    fraction = tuple(x / total if total else 0.0 for x in pool)
    delivered = tuple(discharge_j * x for x in fraction)
    losses = tuple(max(0.0, loss_j) * x for x in fraction)
    remaining = tuple(
        p - d - loss
        for p, d, loss in zip(pool, delivered, losses, strict=True)
    )
    return remaining, delivered, losses


def assigned_network(
    direct_solar,
    ptes_discharge,
    pellet_direct,
    buffer_discharge,
    buffer_source,
):
    """Allocate receiver exchanges only for the validated single-source layout.

    Inputs may be scalars or cumulative arrays. Charge is not delivery.
    Unknown/multiple buffer sources leave the metric unavailable.
    """
    if buffer_source not in ("solar", "pellet"):
        return None
    return {
        "solar_network": direct_solar
        + ptes_discharge
        + (buffer_discharge if buffer_source == "solar" else 0),
        "pellet_network": pellet_direct
        + (buffer_discharge if buffer_source == "pellet" else 0),
    }
