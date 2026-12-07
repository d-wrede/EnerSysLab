"""Integrated synthetic acceptance, PTES refinement and operational TRY year.

Run with uv run --locked --extra tes-1d python scripts/validate_plant.py.
Prepared local weather is required only with --annual.
"""

import argparse
import contextlib
import csv
import json
from pathlib import Path

import numpy as np
import yaml

from enersyslab.cli import main
from enersyslab.config import Plant, load_configuration
from enersyslab.solar import Geometry, prepare_solar, sha256
from enersyslab.validation import physical_checks
from enersyslab.weather import WeatherHour

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "projects/schloss_tempelhof"
SCENARIO = PROJECT / "scenarios/try_stratified.yaml"
ENERGIES = (
    "solar_energy_j",
    "boiler_energy_j",
    "delivered_energy_j",
    "unmet_energy_j",
    "loss_energy_j",
    "stored_energy_change_j",
)
CASES = {
    "winter": (-12, 60, 0, 500),
    "summer": (25, 60, 800, 500),
    "hot_storage": (0, 90, 800, 500),
    "cold_storage": (0, 25, 0, 500),
    "simultaneous": (0, 50, 1500, 500),
    "boiler_limited": (-12, 25, 0, 100),
}


def write_yaml(path, content):
    path.write_text(yaml.safe_dump(content, sort_keys=False))


def prepare_case(directory, *, case=None, layers=5, step=150, duration=None):
    directory.mkdir(parents=True, exist_ok=True)
    plant, scenario = load_configuration(SCENARIO)
    raw, config = plant.model_dump(by_alias=True), scenario.model_dump()
    raw["components"]["ptes"]["parameters"]["layers"] = layers
    config["initial_state"]["ptes"] = {"temperatures_k": [333.15] * layers}
    config.update(plant="plant.yaml", controls=str(PROJECT / "controls.yaml"))
    config["solver"].update(initial_dt_s=step, max_dt_s=step)
    config["weather"] = {
        k: str(Path(v).resolve()) for k, v in config["weather"].items()
    }
    if case is not None:
        ambient, initial, radiation, rating = CASES[case]
        raw["components"]["boiler"]["parameters"]["nominal_heat_power_w"] = (
            rating * 1000
        )
        config["initial_state"]["ptes"]["temperatures_k"] = [
            initial + 273.15
        ] * layers
        config["duration_s"] = 21600.0
        weather = directory / "weather.csv"
        with weather.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(WeatherHour.__dataclass_fields__)
            for i, fraction in enumerate((0, 0, 1, 1, 0.25, 0)):
                writer.writerow(
                    [
                        i * 3600,
                        (i + 1) * 3600,
                        i * 3600 + 1800,
                        ambient + 273.15,
                        0,
                        radiation * fraction,
                    ]
                )
        solar = directory / "solar.csv"
        prepare_solar(
            weather,
            solar,
            Geometry(
                latitude_deg=49,
                longitude_deg=10,
                tilt_deg=0,
                azimuth_deg=180,
                albedo=0.2,
            ),
        )
        config["weather"] = {
            "weather_csv": str(weather),
            "solar_csv": str(solar),
        }
    if duration is not None:
        config["duration_s"] = duration
    write_yaml(directory / "plant.yaml", raw)
    write_yaml(directory / "scenario.yaml", config)
    return directory / "scenario.yaml"


def run(directory, **kwargs):
    entry = prepare_case(directory, **kwargs)
    print(f"Running {directory.name}", flush=True)
    with (
        (directory / "stdout.json").open("w") as stream,
        contextlib.redirect_stdout(stream),
    ):
        status = main(["simulate", str(entry), "--output", str(directory)])
    return summarize(directory, status=status, **kwargs)


def summarize(directory, *, status=0, **kwargs):
    balance = json.loads((directory / "energy_balance.json").read_text())[
        "ptes"
    ]
    physical = json.loads((directory / "physical_validation.json").read_text())
    # Native rows are never overwritten by the comparison grid.
    data = read_native(directory / "ptes.csv")
    pumps = {}
    for pump in ("solar_pump", "load_pump"):
        trace = read_native(directory / f"{pump}.csv")
        pumps[pump] = float(
            np.sum(trace["dt_s"][1:] * (trace["mass_flow_kg_per_s"][1:] > 0))
        )
    simultaneous = False
    if kwargs.get("case") == "simultaneous":
        charge = read_native(directory / "collectors.csv")
        load = read_native(directory / "load_pump.csv")
        simultaneous = bool(
            np.any(
                (charge["mass_flow_kg_per_s"][1:] > 0)
                & (load["storage_mass_flow_kg_per_s"][1:] > 0)
            )
        )
    expectation = (
        simultaneous
        if kwargs.get("case") == "simultaneous"
        else balance["unmet_energy_j"] > 0
        if kwargs.get("case") == "boiler_limited"
        else True
    )
    expected_duration = 21600 if kwargs.get("case") else 31536000
    result = {
        "passed": bool(
            status == 0
            and physical["passed"]
            and expectation
            and data["time_s"][-1] == expected_duration
        ),
        "operating_case_exercised": expectation,
        "balance": balance,
        "pump_running_time_s": pumps,
        "layer_temperature_range_deg_c": {
            name: [
                float(data[name].min() - 273.15),
                float(data[name].max() - 273.15),
            ]
            for name in data
            if name.startswith("layer_")
        },
    }
    (directory / "summary.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    return result


def read_native(path):
    with path.open() as stream:
        fields = next(csv.reader(stream))
    values = np.loadtxt(path, delimiter=",", skiprows=1, ndmin=2)
    fields = [
        "mean_temperature_k"
        if n == "temperature_k"
        else n.replace("_port_temperature_k", "_outlet_temperature_k")
        for n in fields
    ]
    return dict(zip(fields, values.T, strict=True))


def audit_saved(directory, **kwargs):
    """Recheck saved evidence without simulation or source weather files."""
    manifest = json.loads((directory / "manifest.json").read_text())
    plant = Plant.model_validate(manifest["plant"])
    tank = read_native(directory / "ptes.csv")
    observations = {
        name: read_native(directory / f"{name}.csv")
        for name in plant.components
        if name != "ptes"
    }
    temperatures = np.array(
        [v for k, v in tank.items() if k.startswith("layer_")]
    )
    physical = physical_checks(
        plant,
        tank["time_s"],
        tank["dt_s"],
        observations,
        temperatures,
        manifest["scenario"]["duration_s"],
    )
    physical["component_time_axes_match"] = all(
        np.array_equal(row[k], tank[k])
        for row in observations.values()
        for k in ("time_s", "dt_s")
    )
    balance = json.loads((directory / "energy_balance.json").read_text())[
        "ptes"
    ]
    tolerance = balance["tolerance_j"]
    final = {k: v[-1] for k, v in tank.items()}
    delta = final["stored_energy_j"] - tank["stored_energy_j"][0]
    residuals = [
        delta
        - final["charge_flow_energy_j"]
        - final["discharge_flow_energy_j"]
        + final["loss_energy_j"],
        delta
        - final["solar_energy_j"]
        - final["boiler_energy_j"]
        + final["delivered_energy_j"]
        + final["loss_energy_j"],
        final["demand_energy_j"]
        - final["delivered_energy_j"]
        - final["unmet_energy_j"],
        final["charge_interface_absolute_energy_j"]
        + final["discharge_interface_absolute_energy_j"],
    ]
    physical["conservation_passed"] = bool(
        np.all(np.isfinite(residuals))
        and max(map(abs, residuals)) <= tolerance
        and all(
            np.isfinite(final[k]) and abs(final[k] - balance[k]) <= tolerance
            for k in final
            if "energy_j" in k and k in balance
        )
    )
    physical["passed"] &= (
        physical["conservation_passed"]
        and physical["component_time_axes_match"]
    )
    physical["audit_source_sha256"] = {
        str(path): sha256(path)
        for path in (
            Path(__file__).resolve(),
            ROOT / "src/enersyslab/validation.py",
        )
    }
    (directory / "physical_validation.json").write_text(
        json.dumps(physical, indent=2) + "\n"
    )
    return summarize(directory, **kwargs)


def comparison_inputs(directory, *, spatial):
    manifest = json.loads((directory / "manifest.json").read_text())
    scenario = manifest["scenario"]
    inputs = {
        "controls": manifest["controls"],
        "inputs": scenario["inputs"],
        "duration_s": scenario["duration_s"],
        "weather_sha256": {
            name: manifest["sha256"][path]
            for name, path in scenario["weather"].items()
        },
    }
    if not spatial:
        inputs.update(
            plant=manifest["plant"], initial=scenario["initial_state"]
        )
    return inputs


def refinement(coarse_directory, fine_directory, *, spatial=False):
    coarse, fine = [
        json.loads((d / "summary.json").read_text())
        for d in (coarse_directory, fine_directory)
    ]
    a, b = [
        read_native(d / "ptes.csv") for d in (coarse_directory, fine_directory)
    ]
    # Evaluate native timestamps from both runs, including event endpoints.
    grid = np.union1d(a["time_s"], b["time_s"])
    errors = {
        k: abs(coarse["balance"][k] - fine["balance"][k]) for k in ENERGIES
    }
    channels = [
        "mean_temperature_k",
        "charge_outlet_temperature_k",
        "discharge_outlet_temperature_k",
    ]
    if not spatial:
        channels += [n for n in a if n.startswith("layer_")]
    temperatures = {
        k: float(
            np.max(
                np.abs(
                    np.interp(grid, a["time_s"], a[k])
                    - np.interp(grid, b["time_s"], b[k])
                )
            )
        )
        for k in channels
    }
    # Spatial differences are a study, not proof of mesh convergence.
    tolerance = {
        "temperature_k": 0.25,
        "energy_absolute_j": 0.01 * 3.6e9,
        "energy_relative": 0.005,
        "pump_running_time_absolute_s": 300,
        "pump_running_time_relative": 0.005,
    }
    pumps = {
        k: abs(
            coarse["pump_running_time_s"][k] - fine["pump_running_time_s"][k]
        )
        for k in fine["pump_running_time_s"]
    }
    same_inputs = comparison_inputs(
        coarse_directory, spatial=spatial
    ) == comparison_inputs(fine_directory, spatial=spatial)
    return {
        "same_physical_inputs": same_inputs,
        "coarse": str(coarse_directory),
        "fine": str(fine_directory),
        "spatial_study": spatial,
        "tolerances": tolerance,
        "energy_differences_j": errors,
        "maximum_temperature_differences_k": temperatures,
        "pump_runtime_differences_s": pumps,
        "passed": bool(
            same_inputs
            and coarse["passed"]
            and fine["passed"]
            and max(temperatures.values()) <= tolerance["temperature_k"]
            and all(
                errors[k]
                <= tolerance["energy_absolute_j"]
                + tolerance["energy_relative"] * abs(fine["balance"][k])
                for k in ENERGIES
            )
            and all(
                value
                <= tolerance["pump_running_time_absolute_s"]
                + tolerance["pump_running_time_relative"]
                * fine["pump_running_time_s"][name]
                for name, value in pumps.items()
            )
        ),
    }


def plot_assessment(output, report):
    """Present energies, unmet heat and pump hours, including failed runs."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    annual = list(report["annual"].values())[-1]
    balance = annual["balance"]
    figure, axes = plt.subplots(1, 2, figsize=(12, 4), layout="constrained")
    keys = [
        "solar_energy_j",
        "boiler_energy_j",
        "loss_energy_j",
        "unmet_energy_j",
    ]
    energy_bars = axes[0].bar(
        ["Solar", "Biomass heat", "Storage loss", "Unmet heat"],
        [balance[k] / 3.6e9 for k in keys],
        color=["goldenrod", "sienna", "gray", "crimson"],
    )
    axes[0].bar_label(energy_bars, fmt="%.3f", padding=3)
    axes[0].margins(y=0.12)
    axes[0].set_ylabel("MWh per TRY year")
    pump_bars = axes[1].bar(
        ["Solar pump", "House pump"],
        [v / 3600 for v in annual["pump_running_time_s"].values()],
    )
    axes[1].bar_label(pump_bars, fmt="%.2f", padding=3)
    axes[1].margins(y=0.12)
    axes[1].set_ylabel("Running hours per TRY year")
    figure.suptitle(
        f"Exploratory TRY; evaluable={report['evaluable']}; "
        f"spatial_converged={report['spatial_converged']}"
    )
    figure.savefig(output / "annual_overview.png", dpi=160)
    plt.close(figure)
    directory = output / next(reversed(report["annual"]))
    native = read_native(directory / "ptes.csv")
    hours = native["time_s"] / 3600
    figure, axes = plt.subplots(3, 1, figsize=(12, 9), layout="constrained")
    for channel, values in native.items():
        if channel.startswith("layer_"):
            axes[0].plot(
                hours,
                values - 273.15,
                label=f"Layer {channel.split('_')[1]} (0 = top)",
            )
    axes[0].set_ylabel("Layer temperature [°C]")
    axes[0].legend(fontsize="small")
    for channel in (
        "solar_energy_j",
        "boiler_energy_j",
        "loss_energy_j",
        "unmet_energy_j",
    ):
        axes[1].plot(hours, native[channel] / 3.6e9, label=channel)
    axes[1].set_ylabel("Cumulative heat [MWh]")
    axes[1].legend(fontsize="small")
    axes[2].plot(hours, native["dt_s"], ".", markersize=1)
    axes[2].set_ylabel("Native accepted dt [s]")
    axes[2].set_xlabel("Time since January 1 00:00 MEZ [h]")
    figure.suptitle(f"Native TRY results; evaluable={report['evaluable']}")
    figure.savefig(output / "annual_native.png", dpi=160)
    plt.close(figure)


def suite(output, *, annual=False, step=150, existing=False):
    output = output.resolve()
    execute = audit_saved if existing else run
    output.mkdir(parents=True, exist_ok=True)
    report = {
        "evaluable": False,
        "synthetic": {},
        "temporal": {},
        "spatial": {},
        "assessment_source_sha256": {
            str(path): sha256(path)
            for path in (
                Path(__file__).resolve(),
                ROOT / "src/enersyslab/validation.py",
                ROOT / "uv.lock",
            )
        },
    }
    report_path = output / "validation.json"
    # Invalidate previous success before work begins, including interruptions.
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    for case in CASES:
        directories = [
            output / f"{case}-5layers-{dt:g}s" for dt in (step, step / 2)
        ]
        for directory, dt in zip(directories, (step, step / 2), strict=True):
            report["synthetic"][directory.name] = execute(
                directory, case=case, step=dt
            )
        report["temporal"][case] = refinement(*directories)
    report["spatial_runs"] = {}
    for layers in (10, 20):
        report["spatial_runs"][str(layers)] = execute(
            output / f"simultaneous-{layers}layers",
            case="simultaneous",
            layers=layers,
            step=step / 2,
        )
    report["spatial"] = {
        "5_to_10": refinement(
            output / f"simultaneous-5layers-{step / 2:g}s",
            output / "simultaneous-10layers",
            spatial=True,
        ),
        "10_to_20": refinement(
            output / "simultaneous-10layers",
            output / "simultaneous-20layers",
            spatial=True,
        ),
    }
    report["annual"] = {}
    if annual:
        directories = [
            output / f"annual-5layers-{dt:g}s" for dt in (step, step / 2)
        ]
        for directory, dt in zip(directories, (step, step / 2), strict=True):
            report["annual"][directory.name] = execute(directory, step=dt)
            # Persist partial evidence after each expensive annual run.
            report_path.write_text(json.dumps(report, indent=2) + "\n")
        report["temporal"]["annual"] = refinement(*directories)
    report["synthetic_passed"] = all(
        r["passed"] for r in report["synthetic"].values()
    )
    report["temporal_passed"] = all(
        r["passed"] for r in report["temporal"].values()
    )
    report["spatial_converged"] = all(
        r["passed"] for r in report["spatial"].values()
    )
    report["evaluable"] = bool(
        annual
        and report["synthetic_passed"]
        and report["temporal_passed"]
        and all(r["passed"] for r in report["spatial_runs"].values())
        and all(r["passed"] for r in report["annual"].values())
    )
    report["scope"] = (
        "Exploratory energy assessment; "
        "spatial sensitivity reported separately;"
        " no site calibration or cyclic-year proof"
    )
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    if annual:
        plot_assessment(output, report)
    print(
        f"Assessment: {report_path}; evaluable={report['evaluable']}",
        flush=True,
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annual", action="store_true")
    parser.add_argument("--assess-existing", action="store_true")
    parser.add_argument("--step-s", type=float, default=150)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "results/integrated-validation"
    )
    args = parser.parse_args()
    if not np.isfinite(args.step_s) or args.step_s <= 0:
        parser.error("Step must be finite and positive")
    result = suite(
        args.output,
        annual=args.annual,
        step=args.step_s,
        existing=args.assess_existing,
    )
    raise SystemExit(
        0
        if (
            result["evaluable"]
            if args.annual
            else result["synthetic_passed"] and result["temporal_passed"]
        )
        else 1
    )
