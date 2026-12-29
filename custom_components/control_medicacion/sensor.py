"""Medication sensors."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.util import dt as dt_util

from .entity import MedicationEntity


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("kind") == "measurement":
        from .measurement_sensor import LastMeasurementSensor, NextMeasurementSensor

        async_add_entities([
            LastMeasurementSensor(entry.runtime_data),
            NextMeasurementSensor(entry.runtime_data),
        ])
        return
    medication = entry.runtime_data
    async_add_entities([
        StockSensor(medication),
        NextDoseSensor(medication),
        LastDoseSensor(medication),
        DailyDosesSensor(medication),
    ])


class StockSensor(MedicationEntity, SensorEntity):
    def __init__(self, medication):
        super().__init__(medication, "stock", "Stock")
        self._attr_native_unit_of_measurement = medication.config["unit"]
        self._attr_icon = "mdi:pill"

    @property
    def native_value(self):
        return float(self.medication.stock)

    @property
    def extra_state_attributes(self):
        config = self.medication.config
        return {
            "config_entry_id": self.medication.entry.entry_id,
            "person_id": config["person_id"],
            "persona": self.medication.person_name,
            "stock_mode": config.get("stock_mode", "independent"),
            "stock_group": config.get("stock_group", ""),
            "dosis": config["dose"],
            "contenido_envase": config["package_size"],
            "stock_minimo": config["minimum"],
            "horarios": [item.strftime("%H:%M") for item in self.medication.times],
        }


class NextDoseSensor(MedicationEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-outline"

    def __init__(self, medication):
        super().__init__(medication, "proxima_toma", "Próxima toma")

    @property
    def native_value(self):
        return self.medication.next_dose()


class LastDoseSensor(MedicationEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:check-circle-outline"

    def __init__(self, medication):
        super().__init__(medication, "ultima_toma", "Última toma")

    @property
    def native_value(self):
        value = self.medication.data["last_taken"]
        return dt_util.parse_datetime(value) if value else None


class DailyDosesSensor(MedicationEntity, SensorEntity):
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, medication):
        super().__init__(medication, "tomas_diarias", "Tomas diarias")

    @property
    def native_value(self):
        return len(self.medication.times)
