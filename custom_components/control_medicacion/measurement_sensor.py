"""Last measurement and next scheduled measurement sensors."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity

from .entity import MedicationEntity


class LastMeasurementSensor(MedicationEntity, SensorEntity):
    def __init__(self, measurement):
        super().__init__(measurement, "ultima_medicion", "Última medición")
        self._attr_native_unit_of_measurement = measurement.config["unit"]
        self._attr_icon = "mdi:heart-pulse"

    @property
    def native_value(self):
        return self.medication.last["value"] if self.medication.last else None

    @property
    def extra_state_attributes(self):
        measurement = self.medication
        return {
            "config_entry_id": measurement.entry.entry_id,
            "person_id": measurement.config["person_id"], "persona": measurement.person_name,
            "metric": measurement.config["metric"],
            "interval_minutes": measurement.config["interval_minutes"],
            "measured_at": measurement.last["measured_at"] if measurement.last else None,
        }


class NextMeasurementSensor(MedicationEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, measurement):
        super().__init__(measurement, "proxima_medicion", "Próxima medición")

    @property
    def native_value(self):
        return self.medication.next_measurement()
