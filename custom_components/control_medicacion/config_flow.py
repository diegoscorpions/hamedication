"""Configure person profiles, treatments, and measurement schedules."""

import re

import probatio as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import DOMAIN
from .measurement_model import validate_metric
from .model import parse_services, parse_times, positive_decimal
from .profiles import profiles

DEFAULTS = {
    "name": "", "unit": "comprimidos", "dose": 1.0, "package_size": 30.0,
    "minimum": 5.0, "times": "08:00", "reminder_services": "",
    "taken_services": "", "stock_mode": "independent", "stock_group": "",
}
MEASUREMENT_DEFAULTS = {
    "name": "", "metric": "temperatura", "unit": "°C", "interval_minutes": 0,
    "times": "", "reminder_services": "", "source_entity": "",
}


def person_field(people, defaults):
    kwargs = {"default": defaults["person_id"]} if defaults.get("person_id") in people else {}
    return {
        vol.Required("person_id", **kwargs): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[{"value": key, "label": value} for key, value in people.items()]
            )
        )
    }


def schema(defaults, *, initial, people=None):
    fields = {
        vol.Required("name", default=defaults["name"]): str,
        vol.Required("unit", default=defaults["unit"]): str,
        vol.Required("dose", default=defaults["dose"]): vol.Coerce(float),
        vol.Required("package_size", default=defaults["package_size"]): vol.Coerce(float),
        vol.Required("minimum", default=defaults["minimum"]): vol.Coerce(float),
        vol.Required("times", default=defaults["times"]): str,
        vol.Optional("reminder_services", default=defaults["reminder_services"]): str,
        vol.Optional("taken_services", default=defaults["taken_services"]): str,
        vol.Required("stock_mode", default=defaults.get("stock_mode", "independent")): vol.In(
            ["independent", "shared"]
        ),
        vol.Optional("stock_group", default=defaults.get("stock_group", "")): str,
    }
    if people is not None:
        fields.update(person_field(people, defaults))
    if initial:
        fields[vol.Required("initial_stock", default=0.0)] = vol.Coerce(float)
    return vol.Schema(fields)


def measurement_schema(defaults, people):
    source_default = {"default": defaults["source_entity"]} if defaults.get("source_entity") else {}
    return vol.Schema({
        **person_field(people, defaults),
        vol.Required("name", default=defaults["name"]): str,
        vol.Required("metric", default=defaults["metric"]): str,
        vol.Required("unit", default=defaults["unit"]): str,
        vol.Required("interval_minutes", default=defaults["interval_minutes"]): vol.All(
            int, vol.Range(min=0, max=1440)
        ),
        vol.Optional("times", default=defaults["times"]): str,
        vol.Optional("reminder_services", default=defaults["reminder_services"]): str,
        vol.Optional("source_entity", **source_default): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor")
        ),
    })


def validate(data):
    if not data["name"].strip() or not data["unit"].strip():
        raise ValueError("invalid_fields")
    try:
        positive_decimal(data["dose"])
        positive_decimal(data["package_size"])
        positive_decimal(data["minimum"], allow_zero=True)
        if "initial_stock" in data:
            positive_decimal(data["initial_stock"], allow_zero=True)
    except ValueError as err:
        raise ValueError("invalid_quantity") from err
    try:
        parse_times(data["times"])
    except ValueError as err:
        raise ValueError("invalid_times") from err
    try:
        parse_services(data.get("reminder_services", ""))
        parse_services(data.get("taken_services", ""))
    except ValueError as err:
        raise ValueError("invalid_services") from err
    if data.get("stock_mode") == "shared" and not re.fullmatch(
        r"[a-z0-9_]{1,64}", data.get("stock_group", "")
    ):
        raise ValueError("invalid_stock_group")


def validate_measurement(data):
    if not data["name"].strip():
        raise ValueError("invalid_fields")
    try:
        validate_metric(data["metric"], data["unit"], data["interval_minutes"])
    except ValueError as err:
        raise ValueError("invalid_metric") from err
    try:
        if data.get("times", "").strip():
            parse_times(data["times"])
    except ValueError as err:
        raise ValueError("invalid_times") from err
    try:
        parse_services(data.get("reminder_services", ""))
    except ValueError as err:
        raise ValueError("invalid_services") from err


def validate_recipient(data, people):
    if data.get("person_id") not in people:
        raise ValueError("invalid_person")


class MedicationFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["person", "medication", "measurement"])

    async def async_step_person(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input["name"].strip():
                return self.async_create_entry(
                    title=user_input["name"].strip(), data={**user_input, "kind": "person"}
                )
            errors["base"] = "invalid_fields"
        return self.async_show_form(
            step_id="person", data_schema=vol.Schema({vol.Required("name"): str}), errors=errors
        )

    async def async_step_medication(self, user_input=None):
        return await self._step("medication", user_input)

    async def async_step_measurement(self, user_input=None):
        return await self._step("measurement", user_input)

    async def _step(self, kind, user_input):
        people = profiles(self.hass)
        if not people:
            return self.async_abort(reason="no_people")
        errors = {}
        if user_input is not None:
            try:
                validate_recipient(user_input, people)
                (validate if kind == "medication" else validate_measurement)(user_input)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return self.async_create_entry(
                    title=f"{people[user_input['person_id']]} · {user_input['name'].strip()}",
                    data={**user_input, "kind": kind},
                )
        defaults = {**(DEFAULTS if kind == "medication" else MEASUREMENT_DEFAULTS), **(user_input or {})}
        form = (
            schema(defaults, initial=True, people=people)
            if kind == "medication" else measurement_schema(defaults, people)
        )
        return self.async_show_form(step_id=kind, data_schema=form, errors=errors)

    @staticmethod
    def async_get_options_flow(config_entry):
        return MedicationOptionsFlow()


class MedicationOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        kind = self.config_entry.data.get("kind", "medication")
        people = profiles(self.hass)
        defaults = {
            **(MEASUREMENT_DEFAULTS if kind == "measurement" else DEFAULTS),
            **self.config_entry.data, **self.config_entry.options,
        }
        errors = {}
        if user_input is not None:
            try:
                if kind == "person":
                    if not user_input["name"].strip():
                        raise ValueError("invalid_fields")
                else:
                    validate_recipient(user_input, people)
                    (validate if kind == "medication" else validate_measurement)(user_input)
                    if kind == "measurement":
                        for field in ("person_id", "metric", "unit", "interval_minutes"):
                            if user_input[field] != defaults[field]:
                                raise ValueError("measurement_identity")
                    if kind == "medication":
                        if defaults.get("person_id") and user_input["person_id"] != defaults["person_id"]:
                            raise ValueError("treatment_identity")
                        for field in ("stock_mode", "stock_group"):
                            if user_input.get(field, "") != defaults.get(field, ""):
                                raise ValueError("stock_identity")
            except ValueError as err:
                errors["base"] = str(err)
            else:
                if kind == "measurement":
                    user_input = {**user_input, "source_entity": user_input.get("source_entity", "")}
                return self.async_create_entry(title="", data=user_input)
        defaults.update(user_input or {})
        if kind == "person":
            form = vol.Schema({vol.Required("name", default=defaults["name"]): str})
        elif kind == "measurement":
            form = measurement_schema(defaults, people)
        else:
            form = schema(defaults, initial=False, people=people)
        return self.async_show_form(step_id="init", data_schema=form, errors=errors)
