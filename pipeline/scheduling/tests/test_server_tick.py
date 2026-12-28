"""Tick-guard specimens for the server main loop (F-14):
a raising tick cannot kill the loop, and a sub-floor
tick_secs is refused at startup."""
import io
import json
import os
import unittest
from contextlib import redirect_stderr
from unittest import mock

from server import main as main_mod
import testsupport


class FakeClock:
    """Virtual time for the tick loop: monotonic reads
    the clock, sleep advances it and records each delay."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, delay):
        self.sleeps.append(delay)
        self.now += delay


class ScriptedEngine:
    """tick() replays a script: an exception entry raises,
    a number entry advances the clock as work done."""

    def __init__(self, clock, script):
        self.clock = clock
        self.script = list(script)
        self.starts = []

    def tick(self):
        self.starts.append(self.clock.now)
        action = self.script.pop(0)
        if isinstance(action, BaseException):
            raise action
        self.clock.now += action


class TickLoopTests(unittest.TestCase):
    def _run(self, script, tick_secs=1.0):
        clock = FakeClock()
        engine = ScriptedEngine(clock, script)
        err = io.StringIO()
        with mock.patch.object(main_mod, "time", clock):
            with redirect_stderr(err):
                with self.assertRaises(KeyboardInterrupt):
                    main_mod._tick_loop(engine, tick_secs)
        return clock, engine, err.getvalue()

    def test_raising_tick_backs_off_and_the_loop_survives(self):
        clock, engine, err = self._run(
            [RuntimeError("boom"), RuntimeError("bang"), 0.0,
             KeyboardInterrupt()])
        # Failures sleep 2s then 4s (tick_secs * 2**failures);
        # the recovered tick resets the count and the plain
        # cadence sleep of 1s follows.
        self.assertEqual([round(s, 6) for s in engine.starts],
                         [0, 2, 6, 7])
        self.assertEqual([round(s, 6) for s in clock.sleeps],
                         [2, 4, 1])
        self.assertIn("failures=1", err)
        self.assertIn("failures=2", err)
        self.assertIn("backoff=2.0s", err)
        self.assertIn("backoff=4.0s", err)

    def test_cadence_is_deadline_anchored_without_drift(self):
        clock, engine, _ = self._run(
            [0.3, 0.3, 0.3, KeyboardInterrupt()])
        # Each tick does 0.3s of work; starts stay on the
        # 1s grid instead of drifting to 0, 1.3, 2.6, ...
        self.assertEqual([round(s, 6) for s in engine.starts],
                         [0, 1, 2, 3])
        self.assertEqual([round(s, 6) for s in clock.sleeps],
                         [0.7, 0.7, 0.7])


class TickFloorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = testsupport.scratch_dir()
        self.addCleanup(testsupport.release, self.tmp)

    def _main_with_tick(self, tick_secs):
        path = os.path.join(str(self.tmp), "config.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"tick_secs": tick_secs}, fh)
        err = io.StringIO()
        with redirect_stderr(err):
            rc = main_mod.main(["--config", path])
        return rc, err.getvalue()

    def test_tick_secs_zero_refused_at_startup(self):
        rc, err = self._main_with_tick(0)
        self.assertEqual(rc, 2)
        self.assertIn("floor", err)

    def test_tick_secs_negative_refused_at_startup(self):
        rc, err = self._main_with_tick(-5)
        self.assertEqual(rc, 2)
        self.assertIn("floor", err)


if __name__ == "__main__":
    unittest.main()
