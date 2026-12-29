"""Focused tests; Home Assistant dependencies are simulated."""

import asyncio
import copy
from datetime import datetime, timezone
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

try:
    import probatio
except ImportError:
    probatio = None

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "custom_components.control_medicacion"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT / "custom_components" / "control_medicacion")]
sys.modules[PACKAGE] = package


def module(name):
    value = types.ModuleType(name)
    sys.modules[name] = value
    return value


for name in (
    "homeassistant", "homeassistant.core", "homeassistant.exceptions",
    "homeassistant.helpers", "homeassistant.helpers.event",
    "homeassistant.helpers.storage", "homeassistant.util", "homeassistant.util.dt",
):
    module(name)

sys.modules["homeassistant.core"].callback = lambda function: function
sys.modules["homeassistant.exceptions"].HomeAssistantError = type("HomeAssistantError", (Exception,), {})
sys.modules["homeassistant.exceptions"].ServiceValidationError = type("ServiceValidationError", (Exception,), {})
sys.modules["homeassistant.helpers.event"].async_track_time_change = (
    lambda *args, **kwargs: lambda: None
)
sys.modules["homeassistant.helpers.event"].async_track_state_change_event = (
    lambda *args, **kwargs: lambda: None
)
dt = sys.modules["homeassistant.util.dt"]
dt.now = lambda: datetime(2026, 12, 29, 10, tzinfo=timezone.utc)
dt.utcnow = dt.now
dt.as_local = lambda value: value


class Store:
    def __init__(self, hass, version, key):
        self.saved = None
        self.fail = False

    async def async_load(self):
        return copy.deepcopy(self.saved)

    async def async_save(self, data):
        if self.fail:
            raise OSError("storage failure")
        self.saved = copy.deepcopy(data)


sys.modules["homeassistant.helpers.storage"].Store = Store
model = importlib.import_module(f"{PACKAGE}.model")
Medication = importlib.import_module(f"{PACKAGE}.coordinator").Medication
ServiceValidationError = sys.modules["homeassistant.exceptions"].ServiceValidationError

module("homeassistant.components")
binary_sensor = module("homeassistant.components.binary_sensor")
binary_sensor.BinarySensorEntity = type("BinarySensorEntity", (), {})
binary_sensor.BinarySensorDeviceClass = types.SimpleNamespace(PROBLEM="problem")
entity = module("homeassistant.helpers.entity")
entity.Entity = type("Entity", (), {})
entity.DeviceInfo = dict
binary_platform = importlib.import_module(f"{PACKAGE}.binary_sensor")
switch = module("homeassistant.components.switch")
switch.SwitchEntity = type("SwitchEntity", (), {})
switch_platform = importlib.import_module(f"{PACKAGE}.switch")


class ModelTest(unittest.TestCase):
    def test_schedule_and_quantities(self):
        self.assertEqual([x.strftime("%H:%M") for x in model.parse_times("20:00, 08:00")], ["08:00", "20:00"])
        for value in ("08:00,08:00", "8:00", "25:00", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                model.parse_times(value)
        for value in ("NaN", "Infinity", "-1", "0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                model.positive_decimal(value)

    def test_next_occurrence_and_spring_time_change(self):
        zone = ZoneInfo("Europe/Madrid")
        now = datetime(2026, 3, 29, 1, 0, tzinfo=zone)
        result = model.next_occurrence(now, model.parse_times("02:30, 04:00"), {})
        self.assertEqual(result.hour, 4)
        result = model.next_occurrence(now, model.parse_times("04:00"), {"2026-03-29T04:00": "taken"})
        self.assertEqual(result.day, 30)


class Bus:
    def __init__(self):
        self.events = []

    def async_fire(self, event, data):
        self.events.append((event, data))


class Services:
    def __init__(self):
        self.calls = []

    async def async_call(self, domain, name, data, blocking):
        self.calls.append((domain, name, data))


class MedicationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.people = [
            types.SimpleNamespace(entry_id="person_a", data={"kind": "person", "name": "Persona A"}, options={}),
            types.SimpleNamespace(entry_id="person_b", data={"kind": "person", "name": "Persona B"}, options={}),
        ]
        self.hass = types.SimpleNamespace(
            bus=Bus(), services=Services(), data={"control_medicacion": {"shared_stocks": {}}},
            config_entries=types.SimpleNamespace(async_entries=lambda domain: self.people),
        )
        self.entry = types.SimpleNamespace(entry_id="abc", options={}, data={
            "name": "Ejemplo", "unit": "ml", "dose": 2.5, "package_size": 10,
            "minimum": 5, "times": "08:00,20:00", "initial_stock": 7,
            "reminder_services": "notify.phone", "taken_services": "notify.carer",
            "person_id": "person_a", "stock_mode": "independent", "stock_group": "",
        })
        self.med = Medication(self.hass, self.entry)
        await self.med.async_load()

    async def test_take_duplicate_restart_purchase_and_low_alert(self):
        await self.med.async_take("08:00", None)
        self.assertEqual(str(self.med.stock), "4.5")
        self.assertEqual([event for event, _ in self.hass.bus.events], [
            "control_medicacion_toma_realizada", "control_medicacion_stock_bajo"
        ])
        self.assertEqual([call[1] for call in self.hass.services.calls], ["carer", "phone"])
        with self.assertRaises(ServiceValidationError):
            await self.med.async_take("08:00", None)
        restored = Medication(self.hass, self.entry)
        restored.store.saved = copy.deepcopy(self.med.store.saved)
        await restored.async_load()
        with self.assertRaises(ServiceValidationError):
            await restored.async_take("08:00", None)
        await restored.async_purchase(2)
        self.assertEqual(str(restored.stock), "24.5")

    async def test_concurrent_takes_only_apply_once(self):
        results = await asyncio.gather(
            self.med.async_take("08:00", None), self.med.async_take("08:00", None),
            return_exceptions=True,
        )
        self.assertEqual(sum(isinstance(item, ServiceValidationError) for item in results), 1)
        self.assertEqual(str(self.med.stock), "4.5")

    async def test_save_failure_rolls_back_and_can_retry(self):
        self.med.store.fail = True
        with self.assertRaises(OSError):
            await self.med.async_take("08:00", None)
        self.assertEqual(str(self.med.stock), "7")
        self.assertEqual(self.med.data["taken"], {})
        self.assertIsNone(self.med.data["last_taken"])
        self.assertEqual(self.hass.bus.events, [])
        self.med.store.fail = False
        await self.med.async_take("08:00", None)
        self.assertEqual(str(self.med.stock), "4.5")

    async def test_reminder_and_marked_dose(self):
        now = datetime(2026, 12, 29, 8, tzinfo=timezone.utc)
        await self.med._remind(now)
        self.assertEqual(self.hass.bus.events[-1][0], "control_medicacion_recordatorio")
        await self.med.async_take("08:00", None)
        count = len(self.hass.bus.events)
        await self.med._remind(now)
        self.assertEqual(len(self.hass.bus.events), count)

    async def test_reminder_waits_for_failed_save(self):
        saving = asyncio.Event()
        release = asyncio.Event()

        async def fail_after_wait(data):
            saving.set()
            await release.wait()
            raise OSError("storage failure")

        self.med.store.async_save = fail_after_wait
        intake = asyncio.create_task(self.med.async_take("08:00", None))
        await saving.wait()
        reminder = asyncio.create_task(
            self.med._remind(datetime(2026, 12, 29, 8, tzinfo=timezone.utc))
        )
        await asyncio.sleep(0)
        release.set()
        with self.assertRaises(OSError):
            await intake
        await reminder
        self.assertEqual(self.hass.bus.events[-1][0], "control_medicacion_recordatorio")

    async def test_insufficient_stock_and_invalid_intake(self):
        await self.med.async_set_stock(1)
        await self.med.async_take("20:00", None)
        self.assertEqual(self.med.stock, 0)
        event = [data for name, data in self.hass.bus.events if name == "control_medicacion_toma_realizada"][-1]
        self.assertTrue(event["stock_insuficiente"])
        for hour, day in (("09:00", None), ("08:00", "2026-12-27"), ("08:00", "invalid")):
            with self.subTest(hour=hour, day=day), self.assertRaises(ServiceValidationError):
                await self.med.async_take(hour, day)

    async def test_daily_intake_sensors_update_and_survive_restart(self):
        sensors = []
        self.entry.runtime_data = self.med
        await binary_platform.async_setup_entry(self.hass, self.entry, sensors.extend)
        self.assertEqual(len(sensors), 3)
        morning, evening = sensors[1:]
        self.assertFalse(morning.is_on)
        self.assertFalse(evening.is_on)
        observed = []
        self.med.add_listener(lambda: observed.append(morning.is_on))
        await self.med.async_take("08:00", None)
        self.assertEqual(observed, [True])
        self.assertTrue(morning.is_on)
        self.assertFalse(evening.is_on)
        self.assertEqual(morning.extra_state_attributes, {
            "config_entry_id": "abc", "hora": "08:00", "fecha": "2026-12-29",
            "person_id": "person_a", "persona": "Persona A",
        })
        restored = Medication(self.hass, self.entry)
        restored.store.saved = copy.deepcopy(self.med.store.saved)
        await restored.async_load()
        restored_sensor = binary_platform.DoseTakenSensor(restored, restored.times[0])
        self.assertTrue(restored_sensor.is_on)
        self.assertEqual(morning._attr_unique_id, restored_sensor._attr_unique_id)

    async def test_midnight_refresh_resets_intake_sensors_without_erasing_history(self):
        tracker = f"{PACKAGE}.coordinator.async_track_time_change"
        with patch(tracker) as track:
            await self.med.async_load()
        midnight = next(
            call.args[1] for call in track.call_args_list
            if call.kwargs == {"hour": 0, "minute": 0, "second": 0}
        )
        morning = binary_platform.DoseTakenSensor(self.med, self.med.times[0])
        await self.med.async_take("08:00", None)
        observed = []
        self.med.add_listener(lambda: observed.append(morning.is_on))
        tomorrow = datetime(2026, 12, 30, tzinfo=ZoneInfo("Europe/Madrid"))
        with patch.object(dt, "now", return_value=tomorrow):
            midnight(tomorrow)
            self.assertFalse(morning.is_on)
            self.assertEqual(morning.extra_state_attributes["fecha"], "2026-12-30")
        self.assertEqual(observed, [False])
        self.assertIn("2026-12-29T08:00", self.med.data["taken"])

    async def test_yesterday_and_failed_intake_leave_today_sensor_off(self):
        morning = binary_platform.DoseTakenSensor(self.med, self.med.times[0])
        await self.med.async_take("08:00", "2026-12-28")
        self.assertFalse(morning.is_on)
        self.med.store.fail = True
        with self.assertRaises(OSError):
            await self.med.async_take("08:00", None)
        self.assertFalse(morning.is_on)

    async def test_voice_switches_register_only_the_selected_dose(self):
        switches = []
        self.entry.runtime_data = self.med
        await switch_platform.async_setup_entry(self.hass, self.entry, switches.extend)
        self.assertEqual(len(switches), 2)
        morning, evening = switches
        await morning.async_turn_on()
        self.assertTrue(morning.is_on)
        self.assertFalse(evening.is_on)
        self.assertEqual(str(self.med.stock), "4.5")
        self.assertTrue(binary_platform.DoseTakenSensor(self.med, self.med.times[0]).is_on)
        with self.assertRaises(ServiceValidationError):
            await morning.async_turn_on()
        with self.assertRaises(ServiceValidationError):
            await morning.async_turn_off()
        self.assertTrue(morning.is_on)
        self.assertEqual(str(self.med.stock), "4.5")

    async def test_voice_switch_tracks_action_registration_restart_and_new_day(self):
        morning = switch_platform.DoseTakenSwitch(self.med, self.med.times[0])
        await self.med.async_take("08:00", None)
        self.assertTrue(morning.is_on)
        restored = Medication(self.hass, self.entry)
        restored.store.saved = copy.deepcopy(self.med.store.saved)
        await restored.async_load()
        restored_switch = switch_platform.DoseTakenSwitch(restored, restored.times[0])
        self.assertTrue(restored_switch.is_on)
        tomorrow = datetime(2026, 12, 30, tzinfo=timezone.utc)
        with patch.object(dt, "now", return_value=tomorrow):
            self.assertFalse(restored_switch.is_on)
            await restored_switch.async_turn_on()
            self.assertTrue(restored_switch.is_on)
        self.assertIn("2026-12-29T08:00", restored.data["taken"])
        self.assertIn("2026-12-30T08:00", restored.data["taken"])
        self.assertEqual(str(restored.stock), "2.0")

    async def test_failed_voice_registration_does_not_mark_the_switch(self):
        morning = switch_platform.DoseTakenSwitch(self.med, self.med.times[0])
        self.med.store.fail = True
        with self.assertRaises(OSError):
            await morning.async_turn_on()
        self.assertFalse(morning.is_on)
        self.assertEqual(str(self.med.stock), "7")

    async def shared_pair(self):
        self.entry.data.update(stock_mode="shared", stock_group="frasco")
        first = Medication(self.hass, self.entry)
        await first.async_load()
        second_entry = types.SimpleNamespace(
            entry_id="def", options={}, data={**self.entry.data, "person_id": "person_b", "initial_stock": 999},
        )
        second = Medication(self.hass, second_entry)
        await second.async_load()
        return first, second

    async def test_shared_stock_is_atomic_and_intakes_remain_personal(self):
        first, second = await self.shared_pair()
        self.assertEqual(second.stock, 7)
        updates = []
        second.add_listener(lambda: updates.append(second.stock))
        await asyncio.gather(first.async_take("08:00", None), second.async_take("08:00", None))
        self.assertEqual(first.stock, 2)
        self.assertEqual(second.stock, 2)
        self.assertTrue(updates)
        self.assertIn("2026-12-29T08:00", first.data["taken"])
        self.assertIn("2026-12-29T08:00", second.data["taken"])
        events = [data for name, data in self.hass.bus.events if name == "control_medicacion_toma_realizada"]
        self.assertEqual({data["person_id"] for data in events}, {"person_a", "person_b"})
        await first.async_purchase(2)
        self.assertEqual(second.stock, 22)
        saved = copy.deepcopy(first.shared_stock.store.saved)
        self.hass.data["control_medicacion"]["shared_stocks"] = {}
        from custom_components.control_medicacion.stock import SharedStock
        group = SharedStock(self.hass, "frasco")
        group.store.saved = saved
        self.hass.data["control_medicacion"]["shared_stocks"]["frasco"] = group
        restored = Medication(self.hass, second.entry)
        await restored.async_load()
        self.assertEqual(restored.stock, 22)
        with self.assertRaises(ServiceValidationError):
            await restored.async_take("08:00", None)

    async def test_shared_save_failure_preserves_stock_and_personal_history(self):
        first, second = await self.shared_pair()
        first.shared_stock.store.fail = True
        with self.assertRaises(OSError):
            await first.async_take("08:00", None)
        self.assertEqual(first.stock, 7)
        self.assertEqual(second.stock, 7)
        self.assertEqual(first.data["taken"], {})
        self.assertEqual(second.data["taken"], {})

    async def test_incompatible_shared_stock_and_missing_profile_are_rejected(self):
        first, second = await self.shared_pair()
        incompatible = types.SimpleNamespace(
            entry_id="bad", options={}, data={**first.config, "unit": "comprimidos"}
        )
        with self.assertRaises(ServiceValidationError):
            await Medication(self.hass, incompatible).async_load()
        self.entry.data["person_id"] = "missing"
        with self.assertRaises(ServiceValidationError):
            await Medication(self.hass, self.entry).async_load()


@unittest.skipIf(probatio is None, "probatio is not installed")
class SchemaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config_entries = module("homeassistant.config_entries")

        class ConfigFlow:
            def __init_subclass__(cls, **kwargs):
                super().__init_subclass__()

        config_entries.ConfigFlow = ConfigFlow
        config_entries.OptionsFlow = type("OptionsFlow", (), {})
        selector = module("homeassistant.helpers.selector")
        selector.SelectSelectorConfig = dict
        selector.EntitySelectorConfig = dict
        selector.SelectSelector = lambda config: lambda value: value
        selector.EntitySelector = lambda config: lambda value: value
        cls.flow = importlib.import_module(f"{PACKAGE}.config_flow")
        cv = module("homeassistant.helpers.config_validation")
        cv.string = str
        module("homeassistant.helpers.service")
        sys.modules["homeassistant.const"] = types.ModuleType("homeassistant.const")
        sys.modules["homeassistant.const"].ATTR_CONFIG_ENTRY_ID = "config_entry_id"
        cls.services = importlib.import_module(f"{PACKAGE}.services")

    def test_form_schema_and_validation(self):
        schema = self.flow.schema(self.flow.DEFAULTS, initial=True)
        values = schema({"name": "Ejemplo", "times": "08:00,20:00"})
        self.flow.validate(values)
        self.assertEqual(values["dose"], 1.0)
        values["dose"] = float("nan")
        with self.assertRaises(ValueError):
            self.flow.validate(values)

    def test_service_schema_rejects_fractional_packages_and_infinite_stock(self):
        class Registry:
            def __init__(self):
                self.schemas = {}

            def async_register(self, domain, name, handler, *, schema):
                self.schemas[name] = schema

        hass = types.SimpleNamespace(services=Registry())
        self.services.async_setup_services(hass)
        purchase = hass.services.schemas["registrar_compra"]
        self.assertEqual(purchase({"config_entry_id": "abc", "envases": "2"})["envases"], 2)
        with self.assertRaises(probatio.Invalid):
            purchase({"config_entry_id": "abc", "envases": 1.5})
        stock = hass.services.schemas["ajustar_stock"]
        with self.assertRaises(probatio.Invalid):
            stock({"config_entry_id": "abc", "cantidad": "1e9999"})


if __name__ == "__main__":
    unittest.main()
