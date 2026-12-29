"""Medication tracking integration."""

import asyncio
import logging

from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store

from .const import DOMAIN, PLATFORMS
from .coordinator import Medication
from .database import MeasurementDatabase
from .measurement import Measurement
from .measurement_services import async_setup_measurement_services
from .panel import async_setup_panel
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_LOGGER = logging.getLogger(__name__)


def entry_platforms(entry):
    kind = entry.data.get("kind", "medication")
    return [] if kind == "person" else ["sensor"] if kind == "measurement" else PLATFORMS


async def async_setup(hass, config):
    database = MeasurementDatabase(hass.config.path(f".storage/{DOMAIN}.sqlite3"))
    await hass.async_add_executor_job(database.initialize)
    hass.data[DOMAIN] = {
        "database": database, "shared_stocks": {}, "measurement_lock": asyncio.Lock(),
    }
    async_setup_services(hass)
    async_setup_measurement_services(hass)
    await async_setup_panel(hass)
    return True


async def async_setup_entry(hass, entry):
    if entry.data.get("kind") == "person":
        entry.async_on_unload(entry.add_update_listener(_async_update_options))
        return True
    medication = None
    try:
        medication = (
            Measurement(hass, entry) if entry.data.get("kind") == "measurement"
            else Medication(hass, entry)
        )
        await medication.async_load()
    except (ValueError, ServiceValidationError) as err:
        if medication is not None:
            medication.close()
        raise ConfigEntryError(str(err)) from err
    except Exception:
        if medication is not None:
            medication.close()
        raise
    entry.runtime_data = medication
    try:
        await hass.config_entries.async_forward_entry_setups(entry, entry_platforms(entry))
    except Exception:
        medication.close()
        raise
    entry.async_on_unload(entry.add_update_listener(_async_update_options))
    if isinstance(medication, Medication) and medication.low_stock:
        hass.async_create_task(medication._low_stock_alert())
    return True


async def _async_update_options(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)
    if entry.data.get("kind") == "person":
        for dependent in hass.config_entries.async_entries(DOMAIN):
            if {**dependent.data, **dependent.options}.get("person_id") == entry.entry_id:
                await hass.config_entries.async_reload(dependent.entry_id)


async def async_unload_entry(hass, entry):
    if entry.data.get("kind") == "person":
        return True
    if not await hass.config_entries.async_unload_platforms(entry, entry_platforms(entry)):
        return False
    entry.runtime_data.close()
    return True


async def async_remove_entry(hass, entry):
    if entry.data.get("kind") == "person":
        async with hass.data[DOMAIN]["measurement_lock"]:
            await hass.async_add_executor_job(
                hass.data[DOMAIN]["database"].delete_person, entry.entry_id
            )
        for dependent in hass.config_entries.async_entries(DOMAIN):
            if {**dependent.data, **dependent.options}.get("person_id") == entry.entry_id:
                _LOGGER.error(
                    "El perfil eliminado era destinatario de %s; crea una configuración con persona válida",
                    dependent.title,
                )
                await hass.config_entries.async_reload(dependent.entry_id)
        return
    if entry.data.get("kind") == "measurement":
        return
    config = {**entry.data, **entry.options}
    if config.get("stock_mode") == "shared":
        group_id = config["stock_group"]
        group = hass.data[DOMAIN]["shared_stocks"].get(group_id)
        store = group.store if group else Store(hass, 1, f"{DOMAIN}.stock.{group_id}")
        if group:
            if await group.async_remove_member(entry.entry_id):
                hass.data[DOMAIN]["shared_stocks"].pop(group_id, None)
        elif (data := await store.async_load()) is not None:
            data["members"].pop(entry.entry_id, None)
            if data["members"]:
                await store.async_save(data)
            else:
                await store.async_remove()
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
