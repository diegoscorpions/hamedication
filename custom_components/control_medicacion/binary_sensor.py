"""Low stock and daily intake binary sensors."""

from datetime import time

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass

from .entity import MedicationEntity, ScheduledDoseEntity


async def async_setup_entry(hass, entry, async_add_entities):
    medication = entry.runtime_data
    async_add_entities([
        LowStockSensor(medication),
        *(DoseTakenSensor(medication, scheduled) for scheduled in medication.times),
    ])


class LowStockSensor(MedicationEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, medication):
        super().__init__(medication, "stock_bajo", "Stock bajo")

    @property
    def is_on(self):
        return self.medication.low_stock


class DoseTakenSensor(ScheduledDoseEntity, BinarySensorEntity):
    """Indicate whether today's scheduled dose has been registered."""

    def __init__(self, medication, scheduled: time):
        hour = scheduled.strftime("%H:%M")
        super().__init__(
            medication, scheduled, f"toma_{scheduled.strftime('%H%M')}",
            f"Toma {hour} realizada",
        )
