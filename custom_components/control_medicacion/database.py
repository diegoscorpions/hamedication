"""SQLite history with parameterized, bounded queries."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from .measurement_model import date_range


class MeasurementDatabase:
    def __init__(self, path: str):
        self.path = path

    def initialize(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as connection, connection:
            connection.execute("PRAGMA journal_mode=WAL")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError("Unsupported measurement database version")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS measurements (
                    id INTEGER PRIMARY KEY,
                    config_entry_id TEXT NOT NULL,
                    person_id TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    value REAL NOT NULL,
                    unit TEXT NOT NULL,
                    interval_minutes INTEGER NOT NULL,
                    measured_at REAL NOT NULL,
                    source TEXT NOT NULL
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS person_time ON measurements(person_id, measured_at, id)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS entry_time ON measurements(config_entry_id, measured_at, id)"
            )
            connection.execute("PRAGMA user_version=1")

    @staticmethod
    def _row(row):
        result = dict(row)
        result["measured_at"] = datetime.fromtimestamp(
            result["measured_at"], timezone.utc
        ).isoformat()
        return result

    def insert(self, entry_id, person_id, metric, value, unit, interval, measured_at, source):
        with closing(sqlite3.connect(self.path, timeout=10)) as connection, connection:
            cursor = connection.execute(
                """INSERT INTO measurements
                (config_entry_id, person_id, metric, value, unit, interval_minutes, measured_at, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (entry_id, person_id, metric, value, unit, interval, measured_at.timestamp(), source),
            )
            return cursor.lastrowid

    def latest(self, entry_id):
        with closing(sqlite3.connect(self.path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM measurements WHERE config_entry_id=? ORDER BY measured_at DESC, id DESC LIMIT 1",
                (entry_id,),
            ).fetchone()
            return self._row(row) if row is not None else None

    def history(self, person_id, start=None, end=None, entry_id=None, limit=100, offset=0):
        if (
            isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500
            or isinstance(offset, bool) or not isinstance(offset, int) or offset < 0
        ):
            raise ValueError("Invalid pagination")
        start_time, end_time = date_range(start, end)
        conditions = ["person_id=?"]
        params = [person_id]
        if start_time is not None:
            conditions.append("measured_at>=?")
            params.append(start_time)
        if end_time is not None:
            conditions.append("measured_at<=?")
            params.append(end_time)
        if entry_id is not None:
            conditions.append("config_entry_id=?")
            params.append(entry_id)
        where = " AND ".join(conditions)
        with closing(sqlite3.connect(self.path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            total = connection.execute(
                f"SELECT COUNT(*) FROM measurements WHERE {where}", params
            ).fetchone()[0]
            rows = connection.execute(
                f"SELECT * FROM measurements WHERE {where} ORDER BY measured_at DESC, id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return {
            "items": [self._row(row) for row in rows],
            "total": total,
            "has_more": offset + len(rows) < total,
        }

    def delete_person(self, person_id):
        with closing(sqlite3.connect(self.path, timeout=10)) as connection, connection:
            cursor = connection.execute("DELETE FROM measurements WHERE person_id=?", (person_id,))
            return cursor.rowcount
