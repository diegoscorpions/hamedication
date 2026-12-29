"""Atomic stock and intake persistence for a shared physical supply."""

import asyncio

from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .model import positive_decimal


class SharedStock:
    """Persist stock and every member's intake ledger in one write."""

    def __init__(self, hass, group_id):
        self.store = Store(hass, 1, f"{DOMAIN}.stock.{group_id}")
        self.lock = asyncio.Lock()
        self.data = None
        self.medications = set()

    async def async_attach(self, medication):
        async with self.lock:
            if self.data is None:
                self.data = await self.store.async_load()
            if self.data is None:
                self.data = {
                    "stock": medication.data["stock"],
                    "unit": medication.config["unit"],
                    "package_size": str(positive_decimal(medication.config["package_size"])),
                    "members": {},
                }
            if (
                self.data["unit"] != medication.config["unit"]
                or positive_decimal(self.data["package_size"])
                != positive_decimal(medication.config["package_size"])
            ):
                raise ServiceValidationError(
                    "El stock compartido debe tener la misma unidad y contenido de envase."
                )
            positive_decimal(self.data["stock"], allow_zero=True)
            entry_id = medication.entry.entry_id
            if entry_id not in self.data["members"]:
                self.data["members"][entry_id] = medication.data
                try:
                    await self.store.async_save(self.data)
                except Exception:
                    del self.data["members"][entry_id]
                    raise
            medication.data = self.data["members"][entry_id]
            medication.data["stock"] = self.data["stock"]
            self.medications.add(medication)

    async def async_save(self, data):
        old_stock = self.data["stock"]
        self.data["stock"] = data["stock"]
        try:
            await self.store.async_save(self.data)
        except Exception:
            self.data["stock"] = old_stock
            raise
        for member in self.data["members"].values():
            member["stock"] = self.data["stock"]

    def update(self):
        for medication in tuple(self.medications):
            medication._update_listeners()

    async def async_remove_member(self, entry_id):
        async with self.lock:
            member = self.data["members"].pop(entry_id, None)
            try:
                if self.data["members"]:
                    await self.store.async_save(self.data)
                else:
                    await self.store.async_remove()
            except Exception:
                if member is not None:
                    self.data["members"][entry_id] = member
                raise
            return not self.data["members"]
