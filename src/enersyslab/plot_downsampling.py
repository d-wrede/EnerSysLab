"""Select native plot samples without modifying simulation traces."""

import warnings

import numpy as np


def point_budget(duration_s):
    """Four samples/hour through 31 days; hourly annual budget thereafter."""
    month_s = 31 * 86400
    if duration_s <= month_s:
        return max(500, round(duration_s / 900))
    return min(50_000, max(2976, round(duration_s / 3600)))


def validate_options(max_points, full_resolution):
    if full_resolution and max_points is not None:
        raise ValueError(
            "--full-resolution cannot be combined with --max-points"
        )
    if max_points is not None and (
        isinstance(max_points, bool)
        or not isinstance(max_points, (int, np.integer))
        or not 2 <= max_points <= 50_000
    ):
        raise ValueError(
            "--max-points must be an integer between 2 and 50000; "
            "use --full-resolution for all original points"
        )


def window_slice(times, start_s, end_s):
    """Include native neighbours so lines/held intervals cover both bounds."""
    left = np.searchsorted(times, start_s, side="left")
    right = np.searchsorted(times, end_s, side="right")
    if left and (left == len(times) or times[left] != start_s):
        left -= 1
    if right < len(times) and (right == 0 or times[right - 1] != end_s):
        right += 1
    return slice(left, right)


def minmax_indices(times, values, max_points):
    """Time bins retain original extrema, endpoints and NaN gaps, in order.

    NumPy segmented reductions avoid a Python loop over samples or bins.
    NaN-bearing series reserve a third slot per bin to retain a gap marker.
    Equal timestamps retain their stable native order.
    """
    size = len(times)
    if max_points is None or size <= max_points:
        return np.arange(size)
    if max_points == 1:
        return np.array([0])
    endpoints = np.array([0, size - 1])
    missing = np.isnan(values)
    slots = 3 if missing.any() else 2
    bins = (max_points - 2) // slots
    if bins == 0:
        return endpoints
    span = times[-1] - times[0]
    if span == 0:
        groups = np.zeros(size, dtype=np.intp)
    else:
        groups = np.minimum(
            ((times - times[0]) / span * bins).astype(np.intp), bins - 1
        )
    starts = np.r_[0, np.flatnonzero(np.diff(groups)) + 1]
    lengths = np.diff(np.r_[starts, size])
    low = np.minimum.reduceat(np.where(missing, np.inf, values), starts)
    high = np.maximum.reduceat(np.where(missing, -np.inf, values), starts)
    indices = np.arange(size)
    minima = np.minimum.reduceat(
        np.where(values == np.repeat(low, lengths), indices, size), starts
    )
    maxima = np.minimum.reduceat(
        np.where(values == np.repeat(high, lengths), indices, size), starts
    )
    selected = [endpoints, minima, maxima]
    if missing.any():
        selected.append(
            np.minimum.reduceat(np.where(missing, indices, size), starts)
        )
    result = np.unique(np.concatenate(selected))
    return result[result < size]


def gap_indices(values):
    """Keep both sides of every missing-data boundary."""
    edges = np.flatnonzero(np.diff(np.isfinite(values)))
    return np.unique(np.r_[edges, edges + 1])


def coordinated_indices(times, series, budget):
    """Share native endpoints and per-signal extrema on one existing grid.

    Dividing the bin allowance bounds its union independently of signal count.
    Each signal also contributes its global extrema; tiny budgets may overflow.
    The caller adds observed events and records the final count.
    """
    if budget is None or len(times) <= budget:
        return np.arange(len(times))
    selected = [np.array([0, len(times) - 1])]
    allowance = max(2, 2 + (budget - 2) // max(1, len(series)))
    for values in series:
        selected.append(minmax_indices(times, values, allowance))
        finite = np.flatnonzero(np.isfinite(values))
        if len(finite):
            selected.append(
                finite[[np.argmin(values[finite]), np.argmax(values[finite])]]
            )
    return np.unique(np.concatenate(selected))


def select_indices(
    times, values, max_points, *, discrete=False, name="signal"
):
    if not discrete or max_points is None or len(times) <= max_points:
        return minmax_indices(times, values, max_points), (
            "none"
            if max_points is None or len(times) <= max_points
            else "time_minmax"
        )
    same = (values[1:] == values[:-1]) | (
        np.isnan(values[1:]) & np.isnan(values[:-1])
    )
    changes = np.unique(np.r_[0, np.flatnonzero(~same) + 1, len(times) - 1])
    if len(changes) <= max_points:
        return changes, "transitions"
    warnings.warn(
        f"{name}: {len(changes)} switching points exceed plot budget "
        f"{max_points}; preserving all native transitions.",
        UserWarning,
        stacklevel=2,
    )
    return changes, "transitions_budget_exceeded"
