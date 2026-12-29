"""Manual and sensor-driven measurements with local reminder schedules."""

import asyncio
import logging

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .measurement_model import measurement_value, timestamp, validate_metric
from .model import next_occurrence, parse_services, parse_times
from .profiles import require_person

_LOGGER = logging.getLogger(__name__)


class Measurement:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.config = {**entry.data, **entry.options}
        self.person_name = require_person(hass, self.config["person_id"])
        validate_metric(
            self.config["metric"], self.config["unit"], self.config["interval_minutes"]
        )
        self.database = hass.data[DOMAIN]["database"]
        self.times = parse_times(self.config["times"]) if self.config.get("times", "").strip() else []
        self.listeners = set()
        self.unsubscribers = []
        self.last = None
        self.lock = hass.data[DOMAIN].setdefault("measurement_lock", asyncio.Lock())

    async def async_load(self):
        await self.async_refresh()
        for scheduled in self.times:
            self.unsubscribers.append(
                async_track_time_change(
                    self.hass, self._remind, hour=scheduled.hour,
                    minute=scheduled.minute, second=0,
                )
            )
        source = self.config.get("source_entity")
        if source:
            self.unsubscribers.append(
                async_track_state_change_event(self.hass, source, self._sensor_changed)
            )

    @callback
    def add_listener(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    def _update(self):
        for listener in tuple(self.listeners):
            listener()

    async def async_refresh(self):
        self.last = await self.hass.async_add_executor_job(
            self.database.latest, self.entry.entry_id
        )
        self._update()

    def next_measurement(self):
        return next_occurrence(dt_util.now(), self.times, {}) if self.times else None

    async def async_record(self, value, measured_at=None, source="manual"):
        try:
            number = measurement_value(value, self.config["metric"])
            when = timestamp(measured_at)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        async with self.lock:
            # Recheck after waiting: a profile may have been removed meanwhile.
            self.person_name = require_person(self.hass, self.config["person_id"])
            row_id = await self.hass.async_add_executor_job(
                self.database.insert, self.entry.entry_id, self.config["person_id"],
                self.config["metric"], number, self.config["unit"],
                self.config["interval_minutes"], when, source,
            )
            await self.async_refresh()
        self.hass.bus.async_fire(f"{DOMAIN}_medicion_registrada", {
            "id": row_id, "config_entry_id": self.entry.entry_id,
            "person_id": self.config["person_id"], "persona": self.person_name,
            "metric": self.config["metric"], "value": number,
            "unit": self.config["unit"], "interval_minutes": self.config["interval_minutes"],
            "measured_at": when.isoformat(), "source": source,
        })
        return row_id

    async def _sensor_changed(self, event):
        state = event.data.get("new_state")
        old = event.data.get("old_state")
        if state is None or state.state in ("unknown", "unavailable"):
            _LOGGER.debug("Sensor de medición %s sin valor disponible", self.config["source_entity"])
            return
        if old is not None and old.state == state.state:
            return
        unit = state.attributes.get("unit_of_measurement")
        compatible = unit == self.config["unit"] or (
            self.config["metric"] == "frecuencia_cardiaca"
            and self.config["unit"] == "lpm" and unit == "bpm"
        )
        if not compatible:
            _LOGGER.error(
                "Unidad incompatible en %s: %s; se esperaba %s",
                state.entity_id, unit, self.config["unit"],
            )
            return
        try:
            await self.async_record(
                state.state, state.last_updated.isoformat(), source=state.entity_id
            )
        except ServiceValidationError as err:
            _LOGGER.error("Medición inválida en %s: %s", state.entity_id, err)

    async def _remind(self, now):
        local_now = dt_util.as_local(now)
        self._update()
        self.hass.bus.async_fire(f"{DOMAIN}_recordatorio_medicion", {
            "config_entry_id": self.entry.entry_id, "person_id": self.config["person_id"],
            "persona": self.person_name, "metric": self.config["metric"],
            "hora": local_now.strftime("%H:%M"), "fecha": local_now.date().isoformat(),
        })
        for target in parse_services(self.config.get("reminder_services", "")):
            _, name = target.split(".", 1)
            try:
                await self.hass.services.async_call(
                    "notify", name,
                    {"message": f"{self.person_name}: recuerda medir {self.config['name']}."},
                    blocking=True,
                )
            except HomeAssistantError:
                _LOGGER.exception("No se pudo enviar el aviso de medición mediante %s", target)

    def close(self):
        for unsubscribe in self.unsubscribers:
            unsubscribe()
