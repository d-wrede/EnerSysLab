"""Units at configuration, result-file and presentation boundaries.

Numerical models and in-memory result APIs use SI. Only absolute temperatures
carry an offset; temperature differences and compound material units keep SI.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class DisplayUnit:
    si_suffix: str
    suffix: str
    si_unit: str
    unit: str
    factor: float
    offset: float = 0.0

    def to_display(self, value):
        return value / self.factor + self.offset

    def to_si(self, value):
        return (value - self.offset) * self.factor


UNITS = (
    DisplayUnit("_j_per_m2", "_kwh_per_m2", "J/m²", "kWh/m²", 3.6e6),
    DisplayUnit("_j", "_kwh", "J", "kWh", 3.6e6),
    DisplayUnit("_w", "_kw", "W", "kW", 1000),
    DisplayUnit("temperature_k", "temperature_deg_c", "K", "°C", 1, -273.15),
    DisplayUnit("temperatures_k", "temperatures_deg_c", "K", "°C", 1, -273.15),
)


def quantity(name, *, display=False):
    """Return a renamed field and conversion by explicit unit suffix."""
    if name in ("on_power_kw", "off_power_kw"):
        return name, None
    # This observation is a difference, despite its historical channel name.
    if name.endswith("deficit_temperature_k"):
        return name, None
    if not display and name == "heat_power_command":
        return "heat_power_command_kw", UNITS[2]
    if display and name == "heat_power_command_kw":
        return "heat_power_command", UNITS[2]
    for unit in UNITS:
        suffix = unit.suffix if display else unit.si_suffix
        if name.endswith(suffix):
            target = unit.si_suffix if display else unit.suffix
            return name.removesuffix(suffix) + target, unit
    # Heating limits are absolute temperatures, without 'temperature' in name.
    suffix = "heating_limit_deg_c" if display else "heating_limit_k"
    if name == suffix:
        return (
            "heating_limit_k" if display else "heating_limit_deg_c"
        ), UNITS[3]
    return name, None


def convert_values(value, unit, *, to_si=False):
    """Convert scalars and nested temperature profiles without mutation."""
    if isinstance(value, (list, tuple)):
        return [convert_values(v, unit, to_si=to_si) for v in value]
    if unit is None or value is None:
        return value
    return unit.to_si(value) if to_si else unit.to_display(value)


def convert_document(
    document, *, to_si=False, _references=False, _identifiers=False
):
    """Convert named quantities and channel references in portable results.

    Unit-tagged diagnostics are differences, so K never gets a Celsius offset.
    Config schema versions are handled by the configuration boundary itself.
    """
    if isinstance(document, list):
        return [
            convert_document(v, to_si=to_si, _references=_references)
            for v in document
        ]
    if isinstance(document, str):
        return (
            quantity(document, display=to_si)[0] if _references else document
        )
    if not isinstance(document, dict):
        return document
    converted = {}
    for name, value in document.items():
        target, unit = (
            (name, None) if _identifiers else quantity(name, display=to_si)
        )
        if target in converted:
            raise ValueError(f"Duplicate unit representations for {target}")
        if unit and isinstance(value, dict):
            value = convert_document(value, to_si=to_si)
            if value.get("statistic_kind") == "state_summary":
                for field in (
                    "initial",
                    "final",
                    "minimum",
                    "maximum",
                    "time_mean",
                ):
                    if field in value:
                        value[field] = convert_values(
                            value[field], unit, to_si=to_si
                        )
            if "unit" in value:
                value["unit"] = unit.si_unit if to_si else unit.unit
        elif unit:
            value = convert_values(value, unit, to_si=to_si)
        else:
            value = convert_document(
                value,
                to_si=to_si,
                _references=name
                in ("channels", "temperature_order", "derived_from"),
                _identifiers=name
                in (
                    "components",
                    "media",
                    "initial_state",
                    "inputs",
                    "controllers",
                    "results",
                )
                or name.endswith("_differences_k"),
            )
        converted[target] = value
    # Physical validation diagnostics have unnamed magnitudes plus a unit.
    diagnostic_unit = document.get("unit")
    for unit in UNITS[:3]:
        if diagnostic_unit == (unit.unit if to_si else unit.si_unit):
            for field in ("maximum_absolute_residual", "tolerance"):
                if field in document:
                    converted[field] = convert_values(
                        document[field], unit, to_si=to_si
                    )
            converted["unit"] = unit.si_unit if to_si else unit.unit
            break
    return converted


def display_values(values, unit):
    """Presentation defaults: MWh for total energy, kWh/m² for irradiation."""
    if unit == "J":
        return values / 3.6e9, "MWh"
    for conversion in UNITS:
        if unit == conversion.si_unit:
            return conversion.to_display(values), conversion.unit
    return values, unit
