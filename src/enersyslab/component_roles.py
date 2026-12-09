"""Functional pump names with legacy routing aliases, preserving source IDs."""

PUMP_ALIASES = {
    "existing_pump": "buffer_charge_pump",
    "buffer_load_pump": "buffer_discharge_pump",
    "load_pump": "network_supply_pump",
}


def role_name(plant, legacy):
    """Resolve a routing role without rewriting configurations or results."""
    preferred = PUMP_ALIASES.get(legacy, legacy)
    if preferred != legacy and preferred in plant.components:
        if legacy in plant.components:
            raise ValueError(f"Ambiguous pump role: {legacy} and {preferred}")
        return preferred
    return legacy


def role_component(plant, legacy):
    return plant.components[role_name(plant, legacy)]
