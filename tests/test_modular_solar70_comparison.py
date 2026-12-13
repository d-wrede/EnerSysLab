"""Archive comparisons preserve duration, units and source definitions."""

import json
import runpy
from pathlib import Path

import pytest

SCRIPT = runpy.run_path(
    str(Path(__file__).parents[1] / "scripts/compare_modular_solar70.py")
)


def test_streamed_archive_spanning_read_chunks(tmp_path):
    rows = [dict(time_s=i * 75, payload="x" * 40000) for i in range(5)]
    archive = dict(
        assemblies=dict(
            thermal=dict(units="SI", intervals=rows, provenance={})
        )
    )
    path = tmp_path / "modular_result.json"
    path.write_text(json.dumps(archive, indent=2))
    assert list(SCRIPT["modular_records"](path)) == rows
    assert (
        SCRIPT["modular_summary"](path)["assemblies"]["thermal"]["units"]
        == "SI"
    )


def test_incomplete_archive_is_rejected(tmp_path):
    path = tmp_path / "modular_result.json"
    path.write_text('{"intervals": [{"time_s": 75}, {"time_s":')
    with pytest.raises(ValueError, match="Incomplete modular archive"):
        list(SCRIPT["modular_records"](path))


def test_different_durations_cannot_be_compared():
    with pytest.raises(ValueError, match="different simulation durations"):
        SCRIPT["compare"]({"final_time_s": 86400}, {"final_time_s": 7200})


def test_network_proxy_includes_initial_inventory_and_zero_reference():
    old = dict(
        final_time_s=86400,
        annual=dict(delivered=10, pellet=4, demand=12, direct=0),
    )
    new = dict(
        final_time_s=86400,
        annual=dict(delivered=10, pellet=3, demand=12, direct=0.1),
    )
    result = SCRIPT["compare"](old, new)
    assert result["non_boiler_network"]["legacy_mwh"] == 6
    assert result["non_boiler_network"]["modular_mwh"] == 7
    assert old["coverage_percent"] == 50
    assert result["direct"]["difference_mwh"] == pytest.approx(0.1)
    assert result["direct"]["difference_percent"] is None
