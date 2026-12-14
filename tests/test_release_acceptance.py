"""Synthetic saved-run and interrupted-work evidence for the POSIX worker."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.test_modular_performance import configuration

pytest.importorskip("thermal_energy_storage_model")
ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("limit", [0.02, 10])
def test_release_worker_preserves_progress_on_interrupt(tmp_path, limit):
    data = configuration("explicit").model_dump()
    data["modular_version"] = "plant-1"
    # The interrupted case has ample synthetic work but no private input data.
    data["scenario"]["duration_s"] = 86400 if limit < 1 else 150
    for name in ("plant", "controls"):
        path = tmp_path / f"{name}.yaml"
        path.write_text(yaml.safe_dump(data[name]))
        data[name] = str(path)
    entry = tmp_path / "scenario.yaml"
    entry.write_text(yaml.safe_dump(data))
    output = tmp_path / "run"
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/accept_modular_release.py"),
            str(entry),
            "--output",
            str(output),
            "--integration-limit-s",
            str(limit),
            "--progress-period-s",
            "0.01",
        ],
        capture_output=True,
        text=True,
        timeout=20,
        env=os.environ | {"MPLCONFIGDIR": str(tmp_path / "mpl")},
    )
    progress = [
        json.loads(line)
        for line in (output / "progress.jsonl").read_text().splitlines()
    ]
    assert progress[0]["phase"] == "initialization"
    integration = [p for p in progress if p["phase"] == "integration"]
    assert integration
    assert "residual_evaluations" in integration[-1]["work"]["thermal"]
    if limit < 1:
        assert completed.returncode != 0
        failure = json.loads((output / "incomplete.json").read_text())
        assert failure["complete"] is False
        assert failure["phase"] == "integration"
        assert "TimeoutError" in failure["failure"]
        assert not (output / "acceptance.json").exists()
        assert not progress[-1]["complete"]
    else:
        assert completed.returncode == 0, completed.stderr
        assert json.loads((output / "acceptance.json").read_text())["complete"]
        assert (output / "restart_state.yaml").exists()
        assert progress[-1]["phase"] == "complete"
