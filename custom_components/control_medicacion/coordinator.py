"""Persistent medication state, reminders, and notifications."""

import asyncio
from decimal import Decimal
import logging

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EVENT_LOW_STOCK, EVENT_REMINDER, EVENT_TAKEN
from .model import intake_day, next_occurrence, occurrence_key, parse_services, parse_times, positive_decimal
from .profiles import require_person
from .stock import SharedStock

_LOGGER = logging.getLogger(__name__)


class Medication:
    """Manage a single configured medication."""

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.config = {**entry.data, **entry.options}
        self.times = parse_times(self.config["times"])
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.lock = asyncio.Lock()
        self.listeners = set()
        self.unsubscribers = []
        self.data = {}
        self.shared_stock = None

    async def async_load(self):
        self.person_name = require_person(self.hass, self.config.get("person_id"))
        stored = await self.store.async_load()
        self.data = stored if stored is not None else {
            "stock": str(positive_decimal(self.config["initial_stock"], allow_zero=True)),
            "taken": {},
            "last_taken": None,
        }
        # Fail setup rather than quietly replacing corrupt or incompatible state.
        positive_decimal(self.data["stock"], allow_zero=True)
        if not isinstance(self.data["taken"], dict) or "last_taken" not in self.data:
            raise ValueError("Invalid persisted medication state")
        if stored is None:
            await self.store.async_save(self.data)
        if self.config.get("stock_mode", "independent") == "shared":
            groups = self.hass.data[DOMAIN].setdefault("shared_stocks", {})
            group_id = self.config["stock_group"]
            self.shared_stock = groups.setdefault(group_id, SharedStock(self.hass, group_id))
            await self.shared_stock.async_attach(self)
            self.lock = self.shared_stock.lock
        for scheduled in self.times:
            self.unsubscribers.append(
                async_track_time_change(
                    self.hass, self._remind, hour=scheduled.hour,
                    minute=scheduled.minute, second=0,
                )
            )
        self.unsubscribers.append(
            async_track_time_change(self.hass, self._daily_stock, hour=9, minute=0, second=0)
        )
        self.unsubscribers.append(
            async_track_time_change(self.hass, self._day_changed, hour=0, minute=0, second=0)
        )

    @property
    def stock(self):
        if self.shared_stock is not None:
            return Decimal(self.shared_stock.data["stock"])
        return Decimal(self.data["stock"])

    @property
    def low_stock(self):
        return self.stock <= positive_decimal(self.config["minimum"], allow_zero=True)

    def next_dose(self):
        return next_occurrence(dt_util.now(), self.times, self.data["taken"])

    @callback
    def add_listener(self, listener):
        self.listeners.add(listener)
        return lambda: self.listeners.discard(listener)

    def _update(self):
        if self.shared_stock is not None:
            self.shared_stock.update()
        else:
            self._update_listeners()

    def _update_listeners(self):
        for listener in tuple(self.listeners):
            listener()

    async def _save(self):
        if self.shared_stock is not None:
            await self.shared_stock.async_save(self.data)
        else:
            await self.store.async_save(self.data)

    def _low_transitions(self, old_stock):
        members = self.shared_stock.medications if self.shared_stock is not None else {self}
        return [
            member for member in members
            if old_stock > positive_decimal(member.config["minimum"], allow_zero=True)
            and member.low_stock
        ]

    @callback
    def _day_changed(self, _now):
        self._update()

    async def _notify(self, field, message):
        for target in parse_services(self.config.get(field, "")):
            _, service_name = target.split(".", 1)
            try:
                await self.hass.services.async_call(
                    "notify", service_name, {"message": message}, blocking=True
                )
            except HomeAssistantError:
                _LOGGER.exception("No se pudo enviar el aviso mediante %s", target)

    async def _low_stock_alert(self):
        self.hass.bus.async_fire(EVENT_LOW_STOCK, self._event_data())
        await self._notify(
            "reminder_services",
            f"{self.person_name}: stock bajo de {self.config['name']}: "
            f"{self.stock} {self.config['unit']}.",
        )

    async def _daily_stock(self, _now):
        if self.low_stock:
            await self._low_stock_alert()

    def _event_data(self):
        return {
            "config_entry_id": self.entry.entry_id,
            "medicamento": self.config["name"],
            "stock": float(self.stock),
            "unidad": self.config["unit"],
            "person_id": self.config["person_id"],
            "persona": self.person_name,
        }

    async def _remind(self, now):
        local_now = dt_util.as_local(now)
        scheduled = local_now.time().replace(second=0, microsecond=0, tzinfo=None)
        key = occurrence_key(local_now.date(), scheduled)
        async with self.lock:
            if key in self.data["taken"]:
                self._update()
                return
            event = {**self._event_data(), "hora": scheduled.strftime("%H:%M"),
                     "fecha": local_now.date().isoformat(), "dosis": self.config["dose"]}
            self.hass.bus.async_fire(EVENT_REMINDER, event)
            self._update()
        await self._notify(
            "reminder_services",
            f"{self.person_name}: recordatorio de {self.config['name']}, {self.config['dose']} "
            f"{self.config['unit']} ({event['hora']}).",
        )

    async def async_take(self, scheduled_text, day_text):
        self.person_name = require_person(self.hass, self.config["person_id"])
        try:
            scheduled = parse_times(scheduled_text)
            if len(scheduled) != 1 or scheduled[0] not in self.times:
                raise ValueError("unknown scheduled time")
            day = intake_day(day_text, dt_util.now().date())
        except ValueError as err:
            raise ServiceValidationError(f"Toma inválida: {err}") from err
        key = occurrence_key(day, scheduled[0])
        async with self.lock:
            if key in self.data["taken"]:
                raise ServiceValidationError("Esta toma ya está registrada")
            old_stock = self.stock
            old_last_taken = self.data["last_taken"]
            new_stock = max(Decimal(0), old_stock - positive_decimal(self.config["dose"]))
            now = dt_util.utcnow().isoformat()
            self.data["stock"] = str(new_stock)
            self.data["taken"][key] = now
            self.data["last_taken"] = now
            try:
                await self._save()
            except Exception:
                self.data["stock"] = str(old_stock)
                del self.data["taken"][key]
                self.data["last_taken"] = old_last_taken
                raise
            self._update()
            low_transitions = self._low_transitions(old_stock)
            event = {**self._event_data(), "hora": scheduled_text, "fecha": day.isoformat(),
                     "dosis": self.config["dose"], "stock_insuficiente": old_stock < positive_decimal(self.config["dose"])}
        self.hass.bus.async_fire(EVENT_TAKEN, event)
        await self._notify(
            "taken_services",
            f"{self.person_name}: toma registrada de {self.config['name']}, {self.config['dose']} "
            f"{self.config['unit']} ({day.isoformat()} {scheduled_text}).",
        )
        for member in low_transitions:
            await member._low_stock_alert()
        if event["stock_insuficiente"]:
            _LOGGER.warning("La toma de %s supera el stock registrado", self.config["name"])

    async def async_purchase(self, packages):
        async with self.lock:
            old_stock = self.stock
            self.data["stock"] = str(
                old_stock + positive_decimal(self.config["package_size"]) * packages
            )
            try:
                await self._save()
            except Exception:
                self.data["stock"] = str(old_stock)
                raise
            self._update()

    async def async_set_stock(self, amount):
        async with self.lock:
            old_stock = self.stock
            self.data["stock"] = str(positive_decimal(amount, allow_zero=True))
            try:
                await self._save()
            except Exception:
                self.data["stock"] = str(old_stock)
                raise
            self._update()
            low_transitions = self._low_transitions(old_stock)
        for member in low_transitions:
            await member._low_stock_alert()

    def close(self):
        if self.shared_stock is not None:
            self.shared_stock.medications.discard(self)
        for unsubscribe in self.unsubscribers:
            unsubscribe()
