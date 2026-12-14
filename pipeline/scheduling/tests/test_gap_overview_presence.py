"""Specimens for the gap overview's owner-presence
face: the face reads the attention store's presence
record (and its presence_window record, the owner's
instance data) and prices them through the attention
read model itself — a standing manual declaration
reads manual, a lapsed one hands the state to the
schedule, and an unreadable store reads None
(measure_attention flags that store in the same pass).
The fixtures run in a fixed -05:00 frame, the owner's
December frame; the zone's name is instance data and
never appears here.
"""

import importlib.util
import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve()
FRAME = timezone(timedelta(hours=-5))
PIPELINE_ROOT = HERE.parents[2]


def _load():
    spec = importlib.util.spec_from_file_location(
        "gap_presence", str(HERE.parents[1] / "bin" / "gap_presence.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PRESENCE = _load()


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=FRAME)


def _db(tmp, record, stored_at, window=None):
    path = Path(tmp) / "attention.db"
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE shapes (name TEXT PRIMARY KEY,"
            " payload BLOB, assembled_at TEXT,"
            " fingerprint TEXT, stored_at TEXT)")
        if record is not None:
            conn.execute(
                "INSERT INTO shapes VALUES (?, ?, NULL, NULL, ?)",
                ("presence", json.dumps(record), stored_at))
        if window is not None:
            conn.execute(
                "INSERT INTO shapes VALUES (?, ?, NULL, NULL, ?)",
                ("presence_window", json.dumps(window), stored_at))
        conn.commit()
    finally:
        conn.close()
    return path


class PresenceFaceCase(unittest.TestCase):
    def test_standing_declaration_reads_manual(self):
        with TemporaryDirectory() as tmp:
            db = _db(tmp, {"mode": "away", "expires_at": None,
                           "expectation": ""},
                     at(14, 13).isoformat(),
                     window={"start": "12:00", "end": "22:00"})
            face = PRESENCE.face(db, at(14, 14), PIPELINE_ROOT)
        self.assertEqual(face["mode"], "away")
        self.assertEqual(face["basis"], "manual")
        self.assertEqual(face["until"], at(14, 22).isoformat())
        self.assertEqual(
            face["window"],
            {"windows": [{"start": "12:00", "end": "22:00"}],
             "tz": None})

    def test_lapsed_declaration_reads_schedule(self):
        with TemporaryDirectory() as tmp:
            db = _db(tmp, {"mode": "focus", "expires_at": None,
                           "expectation": ""},
                     "2026-12-01T04:05:37+00:00")
            face = PRESENCE.face(db, at(14, 9), PIPELINE_ROOT)
        self.assertEqual(face["mode"], "active")
        self.assertEqual(face["basis"], "schedule")

    def test_no_row_reads_the_default_under_the_schedule(self):
        with TemporaryDirectory() as tmp:
            db = _db(tmp, None, None)
            face = PRESENCE.face(db, at(14, 13), PIPELINE_ROOT)
        self.assertEqual(face["mode"], "away")
        self.assertEqual(face["basis"], "schedule")

    def test_unreadable_store_reads_none(self):
        with TemporaryDirectory() as tmp:
            face = PRESENCE.face(
                Path(tmp) / "absent.db", at(14, 13), PIPELINE_ROOT)
        self.assertIsNone(face)


class ExpectedWaitingCase(unittest.TestCase):
    def test_away_and_focus_price_past_due_as_expected(self):
        away = {"mode": "away", "basis": "schedule",
                "until": None, "window": {}}
        focus = {"mode": "focus", "basis": "manual",
                 "until": None, "window": {}}
        self.assertEqual(PRESENCE.expected_waiting(away, 3), 3)
        self.assertEqual(PRESENCE.expected_waiting(focus, 3), 3)

    def test_active_and_unreadable_price_none(self):
        active = {"mode": "active", "basis": "schedule",
                  "until": None, "window": {}}
        self.assertEqual(PRESENCE.expected_waiting(active, 3), 0)
        self.assertEqual(PRESENCE.expected_waiting(None, 3), 0)
        self.assertEqual(PRESENCE.expected_waiting(active, 0), 0)


class SessionDemandCase(unittest.TestCase):
    def test_standing_demand_counts_one(self):
        with TemporaryDirectory() as tmp:
            var = Path(tmp)
            (var / "lease-request.json").write_text(json.dumps(
                {"requested_at": "2026-12-14T17:00:00+00:00",
                 "reason": "gate", "shape": "high-ram"}))
            self.assertEqual(PRESENCE.pending_session_demand(var), 1)

    def test_absent_or_shapeless_demand_counts_zero(self):
        with TemporaryDirectory() as tmp:
            var = Path(tmp)
            self.assertEqual(PRESENCE.pending_session_demand(var), 0)
            (var / "lease-request.json").write_text(
                json.dumps({"reason": "no stamp"}))
            self.assertEqual(PRESENCE.pending_session_demand(var), 0)
            (var / "lease-request.json").write_text("not json")
            self.assertEqual(PRESENCE.pending_session_demand(var), 0)


if __name__ == "__main__":
    unittest.main()
