"""Actions for taking medication and managing stock."""

import math

import probatio as vol

from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service

from .const import DOMAIN
from .model import positive_decimal


def nonnegative_number(value):
    try:
        number = float(positive_decimal(value, allow_zero=True))
        if not math.isfinite(number):
            raise ValueError("number is too large")
        return number
    except (ValueError, OverflowError) as err:
        raise vol.Invalid("Debe ser una cantidad finita no negativa") from err


def positive_integer(value):
    if isinstance(value, bool) or not str(value).isdigit() or int(value) < 1:
        raise vol.Invalid("Debe ser un número entero positivo")
    return int(value)


@callback
def async_setup_services(hass):
    def medication_entry(call):
        entry = service.async_get_config_entry(hass, DOMAIN, call.data[ATTR_CONFIG_ENTRY_ID])
        if entry.data.get("kind", "medication") != "medication":
            raise ServiceValidationError("Selecciona una configuración de medicamento")
        return entry

    async def take(call):
        entry = medication_entry(call)
        await entry.runtime_data.async_take(call.data["hora"], call.data.get("fecha"))

    async def purchase(call):
        entry = medication_entry(call)
        await entry.runtime_data.async_purchase(call.data["envases"])

    async def set_stock(call):
        entry = medication_entry(call)
        try:
            await entry.runtime_data.async_set_stock(call.data["cantidad"])
        except ValueError as err:
            raise ServiceValidationError("Cantidad de stock inválida") from err

    hass.services.async_register(
        DOMAIN, "registrar_toma", take,
        schema=vol.Schema({
            vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
            vol.Required("hora"): cv.string,
            vol.Optional("fecha"): cv.string,
        }),
    )
    hass.services.async_register(
        DOMAIN, "registrar_compra", purchase,
        schema=vol.Schema({
            vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
            vol.Required("envases"): positive_integer,
        }),
    )
    hass.services.async_register(
        DOMAIN, "ajustar_stock", set_stock,
        schema=vol.Schema({
            vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
            vol.Required("cantidad"): nonnegative_number,
        }),
    )
