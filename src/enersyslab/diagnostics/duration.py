"""Validated duration overrides without instrumentation imports."""

import math
import re

from enersyslab.config import Scenario


def parse_duration(value):
    """Positive finite seconds, or a decimal followed by s, m, h or d."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d*)?|\.\d+)\s*([smhd]?)\s*", value)
    if match is None:
        raise ValueError("Duration must be positive, e.g. 3600, 12h or 7d")
    seconds = (
        float(match[1])
        * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[match[2]]
    )
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Duration must be positive and finite")
    return seconds


def override_duration(scenario, duration):
    if duration is None:
        return scenario
    if duration > scenario.duration_s:
        raise ValueError(
            "Duration override must not exceed configured duration"
        )
    sources = scenario._source_files
    data = scenario.model_dump()
    data["duration_s"] = duration
    effective = Scenario.model_validate(data)
    effective._source_files = sources
    return effective
