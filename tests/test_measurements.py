"""SQLite history and measurement acquisition behavior."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import types
import unittest

from test_medication import Bus, Services, ServiceValidationError, module, probatio
from custom_components.control_medicacion.database import MeasurementDatabase
from custom_components.control_medicacion.measurement import Measurement
from custom_components.control_medicacion.measurement_model import measurement_value, timestamp, validate_metric


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = MeasurementDatabase(str(Path(self.directory.name) / "measurements.sqlite3"))
        self.database.initialize()

    def add(self, person, value, when, entry="temperature"):
        return self.database.insert(
            entry, person, "temperatura", value, "°C", 0, timestamp(when), "manual"
        )

    def test_persistence_date_filter_person_isolation_and_pagination(self):
        self.add("a", 37, "2026-12-29T10:00:00+01:00")
        self.add("b", 39, "2026-12-29T10:00:00+01:00")
        self.add("a", 38, "2026-12-29T11:00:00+01:00")
        reopened = MeasurementDatabase(self.database.path)
        reopened.initialize()
        first = reopened.history("a", limit=1)
        self.assertEqual(first["total"], 2)
        self.assertTrue(first["has_more"])
        self.assertEqual(first["items"][0]["value"], 38)
        self.assertEqual(reopened.history("a", limit=1, offset=1)["items"][0]["value"], 37)
        filtered = reopened.history("a", "2026-12-29T09:30:00Z", "2026-12-29T10:30:00Z")
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["items"][0]["person_id"], "a")
        self.assertEqual(filtered["items"][0]["measured_at"], "2026-12-29T10:00:00+00:00")
        self.assertEqual(reopened.history("' OR 1=1 --")["total"], 0)

    def test_backdated_insert_does_not_replace_latest_and_delete_is_personal(self):
        self.add("a", 38, "2026-12-29T10:00:00Z")
        self.add("a", 36, "2026-12-28T10:00:00Z")
        self.add("b", 37, "2026-12-29T10:00:00Z", entry="b_temp")
        self.assertEqual(self.database.latest("temperature")["value"], 38)
        self.assertEqual(self.database.delete_person("a"), 2)
        self.assertEqual(self.database.history("a")["total"], 0)
        self.assertEqual(self.database.history("b")["total"], 1)

    def test_reversed_dates_naive_dates_and_unbounded_queries_fail(self):
        for kwargs in (
            {"start": "2026-12-30T00:00:00Z", "end": "2026-12-29T00:00:00Z"},
            {"start": "2026-12-29T00:00:00"}, {"limit": 501}, {"offset": -1},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.database.history("a", **kwargs)

    def test_metric_values_and_intervals(self):
        for metric, value in (("saturacion", 101), ("tos", 1.5), ("tos", -1), ("temperatura", "nan")):
            with self.subTest(metric=metric, value=value), self.assertRaises(ValueError):
                measurement_value(value, metric)
        validate_metric("tos", "veces", 10)
        validate_metric("glucosa", "mg/dL", 0)
        with self.assertRaises(ValueError):
            validate_metric("tos", "veces", 0)
        with self.assertRaises(ValueError):
            validate_metric("temperatura", "F", 0)


class MeasurementTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        database = MeasurementDatabase(str(Path(self.directory.name) / "measurements.sqlite3"))
        database.initialize()

        async def executor(function, *args):
            return await asyncio.to_thread(function, *args)

        self.people = [types.SimpleNamespace(
            entry_id="a", data={"kind": "person", "name": "Persona A"}, options={}
        )]
        self.hass = types.SimpleNamespace(
            data={"control_medicacion": {"database": database}}, bus=Bus(), services=Services(),
            config_entries=types.SimpleNamespace(async_entries=lambda domain: self.people),
            async_add_executor_job=executor,
        )
        self.entry = types.SimpleNamespace(entry_id="temp", options={}, data={
            "kind": "measurement", "person_id": "a", "name": "Temperatura",
            "metric": "temperatura", "unit": "°C", "interval_minutes": 0,
            "times": "08:00,20:00", "reminder_services": "notify.phone",
            "source_entity": "sensor.temperature",
        })
        self.measurement = Measurement(self.hass, self.entry)
        await self.measurement.async_load()

    async def test_manual_and_sensor_recording_and_reminders(self):
        await self.measurement.async_record(37.5, "2026-12-29T08:00:00Z")
        self.assertEqual(self.measurement.last["value"], 37.5)
        state = types.SimpleNamespace(
            state="38.0", entity_id="sensor.temperature",
            attributes={"unit_of_measurement": "°C"},
            last_updated=datetime(2026, 12, 29, 9, tzinfo=timezone.utc),
        )
        event = types.SimpleNamespace(data={"new_state": state, "old_state": None})
        await self.measurement._sensor_changed(event)
        self.assertEqual(self.measurement.last["value"], 38)
        self.assertEqual(self.measurement.last["source"], "sensor.temperature")
        await self.measurement._remind(datetime(2026, 12, 29, 20, tzinfo=timezone.utc))
        self.assertEqual(self.hass.bus.events[-1][0], "control_medicacion_recordatorio_medicion")
        self.assertEqual(self.hass.bus.events[-1][1]["person_id"], "a")
        self.assertEqual(self.hass.services.calls[-1][1], "phone")

    async def test_unavailable_wrong_unit_attribute_only_changes_not_recorded(self):
        def event(value, unit="°C", old=None):
            state = types.SimpleNamespace(
                state=value, entity_id="sensor.temperature", attributes={"unit_of_measurement": unit},
                last_updated=datetime.now(timezone.utc),
            )
            return types.SimpleNamespace(data={"new_state": state, "old_state": old})

        await self.measurement._sensor_changed(event("unavailable"))
        with self.assertLogs("custom_components.control_medicacion.measurement", level="ERROR"):
            await self.measurement._sensor_changed(event("37", unit="F"))
        await self.measurement._sensor_changed(event("37", old=types.SimpleNamespace(state="37")))
        self.assertIsNone(self.measurement.last)

    async def test_person_removed_and_invalid_values_fail_explicitly(self):
        with self.assertRaises(ServiceValidationError):
            await self.measurement.async_record("infinity")
        self.people.clear()
        with self.assertRaises(ServiceValidationError):
            await self.measurement.async_record(37)

    async def test_queued_measurement_rechecks_profile_before_writing(self):
        await self.measurement.lock.acquire()
        recording = asyncio.create_task(self.measurement.async_record(37))
        await asyncio.sleep(0)
        self.people.clear()
        self.measurement.lock.release()
        with self.assertRaises(ServiceValidationError):
            await recording
        self.assertEqual(self.measurement.database.history("a")["total"], 0)

    async def test_cough_count_stores_explicit_interval(self):
        self.entry.data.update(metric="tos", unit="veces", interval_minutes=10, source_entity="")
        cough = Measurement(self.hass, self.entry)
        await cough.async_load()
        await cough.async_record(4, "2026-12-29T08:00:00Z")
        self.assertEqual(cough.last["interval_minutes"], 10)
        self.assertEqual(cough.last["value"], 4)
        with self.assertRaises(ServiceValidationError):
            await cough.async_record(2.5)

    async def test_heart_rate_accepts_equivalent_bpm_sensor_unit(self):
        self.entry.data.update(metric="frecuencia_cardiaca", unit="lpm", interval_minutes=0)
        pulse = Measurement(self.hass, self.entry)
        await pulse.async_load()
        state = types.SimpleNamespace(
            state="75", entity_id="sensor.pulse", attributes={"unit_of_measurement": "bpm"},
            last_updated=datetime.now(timezone.utc),
        )
        await pulse._sensor_changed(types.SimpleNamespace(data={"new_state": state}))
        self.assertEqual(pulse.last["value"], 75)
        self.assertEqual(pulse.last["unit"], "lpm")


@unittest.skipIf(probatio is None, "probatio is not installed")
class MeasurementApiTest(unittest.IsolatedAsyncioTestCase):
    """Exercise history API recipient checks, not only database predicates."""

    async def asyncSetUp(self):
        await MeasurementTest.asyncSetUp(self)
        import importlib
        import sys

        sys.modules["homeassistant.core"].SupportsResponse = types.SimpleNamespace(
            OPTIONAL="optional", ONLY="only"
        )
        cv = module("homeassistant.helpers.config_validation")
        cv.string = str
        module("homeassistant.helpers.service")
        self.api = importlib.import_module(
            "custom_components.control_medicacion.measurement_services"
        )
        self.entry.domain = "control_medicacion"
        self.hass.config_entries.async_get_entry = lambda entry_id: (
            self.entry if entry_id == self.entry.entry_id else None
        )

    async def test_history_api_rejects_unknown_people_and_cross_person_configuration(self):
        await self.measurement.async_record(37, "2026-12-29T08:00:00Z")
        result = await self.api.async_history(self.hass, "a", entry_id="temp")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["value"], 37)
        self.people.append(types.SimpleNamespace(
            entry_id="b", data={"kind": "person", "name": "Persona B"}, options={}
        ))
        with self.assertRaises(ServiceValidationError):
            await self.api.async_history(self.hass, "b", entry_id="temp")
        with self.assertRaises(ServiceValidationError):
            await self.api.async_history(self.hass, "missing")
        with self.assertRaises(ServiceValidationError):
            await self.api.async_history(self.hass, "a", start="2026-12-29T10:00:00")
