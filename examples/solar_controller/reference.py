"""Synthetic supervisor/local-controller separation; no simulation scheduler.

Run: uv run --locked python examples/solar_controller/reference.py
"""

from dataclasses import dataclass

from enersyslab.solar_operating_point import (
    ControllerState,
    LocalSolarController,
    NativeCollector,
    OperatingInputs,
    SolarCircuit,
)


@dataclass(frozen=True)
class ReceiverRequest:
    """Illustrative supervisor data, not a registered configuration schema."""

    name: str
    return_temperature_k: float
    required_temperature_k: float
    requested_heat_power_w: float
    maximum_acceptable_power_w: float
    minimum_mass_flow_kg_per_s: float
    maximum_mass_flow_kg_per_s: float
    permitted: bool = True


def select_receiver(circuit, controller, state, receivers, irradiance=600):
    """A fixed-priority example; capacities are checked before accepting.

    The supervisor owns names, priorities and power capacity. A rejected trial
    cannot alter the local state. No claim of optimal dispatch or modulation.
    """
    for request in receivers:
        observation = OperatingInputs(
            irradiance,
            293.15,
            request.return_temperature_k,
            request.required_temperature_k,
            request.minimum_mass_flow_kg_per_s,
            request.maximum_mass_flow_kg_per_s,
            373.15,
        )
        trial = controller.decide(
            circuit,
            observation,
            state,
            permitted=request.permitted and request.requested_heat_power_w > 0,
        )
        point = trial.operating_point
        if (
            point is not None
            and point.feasible
            and point.delivered_power_w <= request.maximum_acceptable_power_w
        ):
            return request.name, trial
    return None, None


def main():
    circuit = SolarCircuit(
        NativeCollector(
            {
                "aperture_area_m2": 100,
                "optical_efficiency": 0.8,
                "loss_w_per_m2_k": 3,
            }
        )
    )
    controller = LocalSolarController()
    initial = ControllerState()
    receivers = (
        ReceiverRequest(
            "high_priority", 313.15, 343.15, 100000, 1000, 0.05, 2
        ),
        ReceiverRequest("secondary", 303.15, 333.15, 100000, 100000, 0.05, 2),
    )
    name, trial = select_receiver(circuit, controller, initial, receivers)
    assert name == "secondary" and trial.next_state.running
    assert not initial.running
    committed = trial.next_state
    print(f"Receiver: {name}; {trial.operating_point.delivered_power_w:.1f} W")
    print(f"Explicitly committed running state: {committed.running}")
    assert select_receiver(circuit, controller, committed, receivers, 0) == (
        None,
        None,
    )


if __name__ == "__main__":
    main()
