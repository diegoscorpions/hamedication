"""Measurement actions shared by services and the authenticated panel."""

import probatio as vol

from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service

from .const import DOMAIN
from .profiles import require_person


def measurement_entry(hass, entry_id):
    entry = service.async_get_config_entry(hass, DOMAIN, entry_id)
    if entry.data.get("kind") != "measurement":
        raise ServiceValidationError("Selecciona una configuración de medición")
    return entry


async def async_history(hass, person_id, start=None, end=None, entry_id=None, limit=100, offset=0):
    require_person(hass, person_id)
    if entry_id:
        entry = hass.config_entries.async_get_entry(entry_id)
        if (
            entry is None or entry.domain != DOMAIN
            or entry.data.get("kind") != "measurement"
            or {**entry.data, **entry.options}.get("person_id") != person_id
        ):
            raise ServiceValidationError("La medición no pertenece a esta persona")
    try:
        return await hass.async_add_executor_job(
            hass.data[DOMAIN]["database"].history,
            person_id, start, end, entry_id, limit, offset,
        )
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err


@callback
def async_setup_measurement_services(hass):
    async def record(call):
        entry = measurement_entry(hass, call.data["config_entry_id"])
        row_id = await entry.runtime_data.async_record(
            call.data["valor"], call.data.get("fecha_hora")
        )
        return {"id": row_id}

    async def history(call):
        return await async_history(
            hass, call.data["person_id"], call.data.get("desde"), call.data.get("hasta"),
            call.data.get("config_entry_id"), call.data["limite"], call.data["offset"],
        )

    async def delete(call):
        require_person(hass, call.data["person_id"])
        if not call.data["confirmar"]:
            raise ServiceValidationError("Confirma explícitamente la eliminación del historial")
        async with hass.data[DOMAIN]["measurement_lock"]:
            count = await hass.async_add_executor_job(
                hass.data[DOMAIN]["database"].delete_person, call.data["person_id"]
            )
        for entry in hass.config_entries.async_entries(DOMAIN):
            if (
                entry.data.get("kind") == "measurement"
                and {**entry.data, **entry.options}.get("person_id") == call.data["person_id"]
                and getattr(entry, "runtime_data", None) is not None
            ):
                await entry.runtime_data.async_refresh()
        return {"deleted": count}

    service.async_register_admin_service(
        hass, DOMAIN, "registrar_medicion", record,
        schema=vol.Schema({
            vol.Required("config_entry_id"): cv.string,
            vol.Required("valor"): vol.Any(str, float, int),
            vol.Optional("fecha_hora"): cv.string,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    service.async_register_admin_service(
        hass, DOMAIN, "consultar_mediciones", history,
        schema=vol.Schema({
            vol.Required("person_id"): cv.string,
            vol.Optional("config_entry_id"): cv.string,
            vol.Optional("desde"): cv.string, vol.Optional("hasta"): cv.string,
            vol.Optional("limite", default=100): vol.All(int, vol.Range(min=1, max=500)),
            vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
        }),
        supports_response=SupportsResponse.ONLY,
    )
    service.async_register_admin_service(
        hass, DOMAIN, "eliminar_mediciones", delete,
        schema=vol.Schema({
            vol.Required("person_id"): cv.string,
            vol.Required("confirmar"): cv.boolean,
        }),
        supports_response=SupportsResponse.ONLY,
    )
