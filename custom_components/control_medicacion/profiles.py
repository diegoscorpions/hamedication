"""Person profiles independent of Home Assistant accounts."""

from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN


def profiles(hass):
    """Return configured person identifiers and display names."""
    return {
        entry.entry_id: entry.options.get("name", entry.data["name"])
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.data.get("kind") == "person"
    }


def require_person(hass, person_id):
    """Reject missing or deleted recipients explicitly."""
    people = profiles(hass)
    if person_id not in people:
        raise ServiceValidationError(
            "Crea un perfil de persona y selecciona un destinatario válido en las opciones."
        )
    return people[person_id]
