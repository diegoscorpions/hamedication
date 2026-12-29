"""Expose scheduled intake registration to dashboards and voice assistants."""

from datetime import time

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import ServiceValidationError

from .entity import ScheduledDoseEntity


async def async_setup_entry(hass, entry, async_add_entities):
    medication = entry.runtime_data
    async_add_entities(
        DoseTakenSwitch(medication, scheduled) for scheduled in medication.times
    )


class DoseTakenSwitch(ScheduledDoseEntity, SwitchEntity):
    """Register a dose on activation without allowing history deletion."""

    def __init__(self, medication, scheduled: time):
        hour = scheduled.strftime("%H:%M")
        super().__init__(
            medication, scheduled, f"registrar_toma_{scheduled.strftime('%H%M')}",
            f"Registrar toma {hour}",
        )

    async def async_turn_on(self, **kwargs):
        await self.medication.async_take(self.scheduled.strftime("%H:%M"), None)

    async def async_turn_off(self, **kwargs):
        if self.is_on:
            raise ServiceValidationError(
                "No se puede borrar una toma registrada desactivando el interruptor. "
                "El estado se reinicia automáticamente al cambiar de día."
            )
