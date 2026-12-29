"""Shared medication entity."""

from datetime import time

from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .model import occurrence_key


class MedicationEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, medication, key, name):
        self.medication = medication
        self._attr_unique_id = f"{medication.entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, medication.entry.entry_id)},
            name=f"{medication.person_name} · {medication.config['name']}",
            manufacturer="Control de medicación",
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.medication.add_listener(self.async_write_ha_state))


class ScheduledDoseEntity(MedicationEntity):
    """Share today's recorded intake state across entities."""

    _attr_icon = "mdi:pill"

    def __init__(self, medication, scheduled: time, key, name):
        self.scheduled = scheduled
        super().__init__(medication, key, name)

    @property
    def is_on(self) -> bool:
        key = occurrence_key(dt_util.now().date(), self.scheduled)
        return key in self.medication.data["taken"]

    @property
    def extra_state_attributes(self):
        return {
            "config_entry_id": self.medication.entry.entry_id,
            "hora": self.scheduled.strftime("%H:%M"),
            "fecha": dt_util.now().date().isoformat(),
            "person_id": self.medication.config["person_id"],
            "persona": self.medication.person_name,
        }
