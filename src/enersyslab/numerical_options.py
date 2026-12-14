"""Numerical requirements, separate from physical design and limits."""

from pydantic import Field

from enersyslab.config import Contract, Positive


class RoutedNumerics(Contract):
    """SI tolerances and explicit approximated-interface budgets."""

    network_power_tolerance_w: Positive = 1e-6
    solar_mass_flow_tolerance_kg_per_s: Positive = 1e-13
    interface_power_budget_w: float = Field(
        default=0.0, ge=0, allow_inf_nan=False
    )
