"""Audit sunny charging and cold extraction against saved samples."""

import argparse
import json
from pathlib import Path

import numpy as np

from enersyslab.plotting import load_run
from enersyslab.replay import build_replay


def verify(directory):
    replay = build_replay(directory)
    _, balances, traces = load_run(directory)
    name = replay["roles"]["storage"]
    native = next(t for t in traces if t.name == name)
    channels = replay["traces"][name]["channels"]
    grid = np.array(replay["time_s"])
    solar = np.array(channels["solar_energy_j:mean"]["values"][:-1])
    delivered = np.array(channels["delivered_energy_j:mean"]["values"][:-1])
    boiler = np.array(channels["boiler_energy_j:mean"]["values"][:-1])
    ambient = np.array(channels["lid_ambient_temperature_k"]["values"][:-1])
    cold = np.where(ambient < 278.15, delivered - boiler, -np.inf)
    indices = {
        "sunny_charging": int(np.argmax(solar)),
        "cold_extraction": int(np.argmax(cold)),
    }
    evidence = {}
    for label, i in indices.items():
        start, end = grid[i : i + 2]
        state = {}
        for c in (
            "solar_energy_j",
            "boiler_energy_j",
            "delivered_energy_j",
            "stored_energy_j",
            *replay["traces"][name]["layers"],
        ):
            source = np.interp(start, native.times, native.data[c])
            actual = channels[c]["values"][i]
            np.testing.assert_allclose(actual, source, rtol=1e-12, atol=1e-6)
            state[c] = actual
            if c != "stored_energy_j" and c.endswith("_energy_j"):
                expected = (
                    np.interp(end, native.times, native.data[c]) - source
                ) / (end - start)
                actual_power = channels[c + ":mean"]["values"][i]
                np.testing.assert_allclose(
                    actual_power, expected, rtol=1e-12, atol=1e-6
                )
                state[c + ":mean_w"] = actual_power
        evidence[label] = dict(
            time_s=start,
            interval_end_s=end,
            ambient_deg_c=ambient[i] - 273.15,
            values=state,
        )
    assert solar[indices["sunny_charging"]] > 0
    assert cold[indices["cold_extraction"]] > 0
    totals = {}
    for c in ("solar_energy_j", "boiler_energy_j", "delivered_energy_j"):
        values = np.array(channels[c]["values"])
        rates = np.array(channels[c + ":mean"]["values"][:-1])
        integrated = float(np.dot(rates, np.diff(grid)))
        np.testing.assert_allclose(
            integrated, values[-1] - values[0], rtol=1e-12, atol=1e-3
        )
        np.testing.assert_allclose(values[-1], balances[name][c], rtol=1e-12)
        totals[c] = dict(final_mwh=values[-1] / 3.6e9, integrated_j=integrated)
    report = dict(
        source=str(directory),
        checks=evidence,
        totals=totals,
        within_tolerance=True,
    )
    output = Path(directory) / "replay_verification.json"
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path)
    verify(parser.parse_args().run_directory)
