"""Presence schedule pins: the standing away windows
(00:00–09:00 and 12:00–22:00 in the owner's frame,
daily) decide where no declaration stands; a
declaration stands on its own stated terms — an
explicit expiry, or for focus/away with no expiry, the
next schedule boundary after its declaration instant;
active with no expiry is a return to the schedule. The
owner's zone name is instance data and never appears
here: the fixtures run in a fixed -05:00 frame, the
owner's December frame, which is the frame the stored
record carries on the live deployment. Fixture state
only, injected instants."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from attention.domain import presence as sched  # noqa: E402
from attention.services.reads import labels  # noqa: E402

FRAME = timezone(timedelta(hours=-5))
WINDOW = sched.resolve_window({})


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=FRAME)


def state(mode, expires_at, declared_at=None, expectation=""):
    view = {
        "presence": {
            "mode": mode,
            "expires_at": expires_at,
            "expectation": expectation,
        }
    }
    if declared_at is not None:
        view["presence_declared_at"] = declared_at
    return view


class WindowCase(unittest.TestCase):
    def test_stored_record_resolves(self):
        windows, tz = sched.resolve_window(
            {"windows": [{"start": "09:30", "end": "17:45"},
                         {"start": "20:00", "end": "21:00"}]})
        self.assertEqual(
            [(s.hour, s.minute, e.hour, e.minute) for s, e in windows],
            [(9, 30, 17, 45), (20, 0, 21, 0)])
        self.assertIsNone(tz)

    def test_lone_pair_record_reads_as_one_window(self):
        windows, _tz = sched.resolve_window(
            {"start": "09:30", "end": "17:45"})
        self.assertEqual(len(windows), 1)

    def test_bad_stored_values_read_as_unset(self):
        windows, tz = sched.resolve_window(
            {"windows": [{"start": "noon", "end": "later"}],
             "tz": "Nowhere/Special"})
        self.assertEqual(windows, sched.DEFAULT_WINDOWS)
        self.assertIsNone(tz)

    def test_window_view_without_a_zone(self):
        self.assertEqual(
            sched.window_view(WINDOW),
            {"windows": [{"start": "00:00", "end": "09:00"},
                         {"start": "12:00", "end": "22:00"}],
             "tz": None})


class ScheduleCase(unittest.TestCase):
    def test_window_edges(self):
        # The night window.
        self.assertEqual(
            sched.schedule_mode(at(14, 0, 0), WINDOW), "away")
        self.assertEqual(
            sched.schedule_mode(at(14, 8, 59), WINDOW), "away")
        self.assertEqual(
            sched.schedule_mode(at(14, 9, 0), WINDOW), "active")
        # The midday window.
        self.assertEqual(
            sched.schedule_mode(at(14, 11, 59), WINDOW), "active")
        self.assertEqual(
            sched.schedule_mode(at(14, 12, 0), WINDOW), "away")
        self.assertEqual(
            sched.schedule_mode(at(14, 21, 59), WINDOW), "away")
        self.assertEqual(
            sched.schedule_mode(at(14, 22, 0), WINDOW), "active")

    def test_next_boundary(self):
        self.assertEqual(
            sched.next_boundary(at(14, 11), WINDOW), at(14, 12))
        self.assertEqual(
            sched.next_boundary(at(14, 13), WINDOW), at(14, 22))
        self.assertEqual(
            sched.next_boundary(at(14, 23), WINDOW), at(15, 0))
        self.assertEqual(
            sched.next_boundary(at(14, 12), WINDOW), at(14, 22))
        self.assertEqual(
            sched.next_boundary(at(14, 3), WINDOW), at(14, 9))
        self.assertEqual(
            sched.next_boundary(at(14, 9, 30), WINDOW), at(14, 12))


class EvaluationCase(unittest.TestCase):
    def test_schedule_decides_inside_the_window(self):
        view = labels.presence_view(state("active", None), at(14, 13))
        self.assertEqual(view["mode"], "away")
        self.assertEqual(view["basis"], "schedule")
        self.assertEqual(view["until"], at(14, 22).isoformat())
        self.assertEqual(
            view["window"],
            {"windows": [{"start": "00:00", "end": "09:00"},
                         {"start": "12:00", "end": "22:00"}],
             "tz": None})
        self.assertIsNone(view["expires_at"])

    def test_schedule_decides_outside_the_window(self):
        view = labels.presence_view(state("active", None), at(14, 9))
        self.assertEqual(view["mode"], "active")
        self.assertEqual(view["basis"], "schedule")
        self.assertEqual(view["until"], at(14, 12).isoformat())

    def test_unbounded_away_stands_until_the_boundary(self):
        declared = state("away", None, declared_at=at(14, 13))
        view = labels.presence_view(declared, at(14, 14))
        self.assertEqual(view["mode"], "away")
        self.assertEqual(view["basis"], "manual")
        self.assertEqual(view["expires_at"], at(14, 22).isoformat())
        self.assertEqual(view["until"], at(14, 22).isoformat())
        # Past the boundary the declaration has lapsed
        # and the schedule (outside its window) decides.
        view = labels.presence_view(declared, at(14, 23))
        self.assertEqual(view["mode"], "active")
        self.assertEqual(view["basis"], "schedule")

    def test_unbounded_away_posted_in_the_evening_holds_to_midnight(self):
        declared = state("away", None, declared_at=at(14, 23))
        view = labels.presence_view(declared, at(14, 23, 30))
        self.assertEqual(view["mode"], "away")
        self.assertEqual(view["basis"], "manual")
        self.assertEqual(view["until"], at(15, 0).isoformat())
        # At midnight the declaration lapses into the
        # night window: the mode is still away, the basis
        # is schedule.
        view = labels.presence_view(declared, at(15, 0, 30))
        self.assertEqual(view["mode"], "away")
        self.assertEqual(view["basis"], "schedule")

    def test_unbounded_away_posted_at_night_holds_to_nine(self):
        declared = state("away", None, declared_at=at(14, 3))
        view = labels.presence_view(declared, at(14, 4))
        self.assertEqual(view["mode"], "away")
        self.assertEqual(view["basis"], "manual")
        self.assertEqual(view["until"], at(14, 9).isoformat())

    def test_explicit_active_inside_the_window_holds(self):
        declared = state(
            "active", at(14, 17).isoformat(), declared_at=at(14, 13))
        view = labels.presence_view(declared, at(14, 14))
        self.assertEqual(view["mode"], "active")
        self.assertEqual(view["basis"], "manual")
        self.assertEqual(view["until"], at(14, 17).isoformat())

    def test_unbounded_active_is_a_return_to_the_schedule(self):
        declared = state("active", None, declared_at=at(14, 13))
        view = labels.presence_view(declared, at(14, 14))
        self.assertEqual(view["mode"], "away")
        self.assertEqual(view["basis"], "schedule")

    def test_effective_mode_follows_the_evaluation(self):
        self.assertEqual(
            labels.effective_mode(state("active", None), at(14, 13)),
            "away")
        self.assertEqual(
            labels.effective_mode(
                state("focus", None, declared_at=at(14, 13)),
                at(14, 14)),
            "focus")


if __name__ == "__main__":
    unittest.main()
