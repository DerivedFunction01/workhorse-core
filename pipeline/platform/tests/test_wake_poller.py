"""The status sweep (keeper bootstrap GB-9, in the
addendum's re-form): the box-side poller is a plain
script that writes status.json — heartbeat, per-unit
progress, todo counts, needs_agent with its reason —
and publishes only when the untracked binding is
enabled. Scenarios: a down unit flags needs_agent; a
bootstrap exit of 1 records an escalation; missing
publish state logs once and still writes locally; a
disabled binding publishes nothing.
"""

import importlib.util
import json
import shutil
import time
import unittest
from pathlib import Path

import testsupport

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StatusSweepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir("sweep-"))
        self.addCleanup(testsupport.release, self.tmp)
        self.root = self.tmp / "repo"
        ops = self.root / "pipeline" / "platform" / "ops"
        (ops / "registry.d").mkdir(parents=True)
        for name in ("unitreg.py", "status_sweep.py",
                     "units-spec.json"):
            shutil.copy2(OPS_DIR / name, ops / name)
        for name in ("paths.py", "argv.py", "env.py"):
            shutil.copy2(OPS_DIR.parent / name,
                         ops.parent / name)
        shutil.copytree(OPS_DIR / "registry.d",
                        ops / "registry.d", dirs_exist_ok=True)
        self.var = self.root / "pipeline" / "platform" / "var"
        (self.var / "config").mkdir(parents=True)
        (self.var / "config" / "platform.json").write_text(
            json.dumps({"actuator": "process"}),
            encoding="utf-8")
        (self.var / "proc").mkdir(parents=True)
        self.module = _load("status_sweep_scratch",
                            ops / "status_sweep.py")

    def _fresh_logs(self):
        for unit in ("core", "workbench", "venue"):
            log = self.var / f"{unit}.log"
            log.write_text("ok\n", encoding="utf-8")

    def _status_file(self):
        return self.var / "keeper" / "status.json"

    def test_a_down_unit_flags_needs_agent(self):
        self._fresh_logs()
        for unit in ("core", "workbench"):
            (self.var / "proc" / f"{unit}.pid").write_text(
                "123\n", encoding="utf-8")
        status, outcome = self.module.run_pass(self.root)
        self.assertTrue(status["needs_agent"])
        self.assertIn("unit-down:venue",
                      status["needs_agent_reason"])
        self.assertEqual(outcome, "unconfigured")
        written = json.loads(
            self._status_file().read_text(encoding="utf-8"))
        self.assertEqual(written["needs_agent_reason"],
                         status["needs_agent_reason"])
        self.assertIn("heartbeat_at", written)
        self.assertIn("last_progress_at",
                      written["units"]["core"])

    def test_healthy_box_needs_no_agent(self):
        self._fresh_logs()
        for unit in ("core", "workbench", "venue"):
            (self.var / "proc" / f"{unit}.pid").write_text(
                "123\n", encoding="utf-8")
        status, _ = self.module.run_pass(self.root)
        self.assertFalse(status["needs_agent"])
        self.assertIsNone(status["needs_agent_reason"])

    def test_a_stale_log_flags_needs_agent(self):
        self._fresh_logs()
        for unit in ("core", "workbench", "venue"):
            (self.var / "proc" / f"{unit}.pid").write_text(
                "123\n", encoding="utf-8")
        old = time.time() - 10000
        venue_log = self.var / "venue.log"
        import os
        os.utime(venue_log, (old, old))
        status, _ = self.module.run_pass(self.root)
        self.assertIn("unit-stale:venue",
                      status["needs_agent_reason"])

    def test_bootstrap_exit_1_records_an_escalation(self):
        self._fresh_logs()
        for unit in ("core", "workbench", "venue"):
            (self.var / "proc" / f"{unit}.pid").write_text(
                "123\n", encoding="utf-8")
        status, _ = self.module.run_pass(
            self.root, bootstrap_exit=1)
        self.assertTrue(status["needs_agent"])
        self.assertIn("bootstrap-exit-1",
                      status["needs_agent_reason"])

    def test_missing_publish_state_logs_once(self):
        self._fresh_logs()
        import io
        from contextlib import redirect_stderr
        first = io.StringIO()
        with redirect_stderr(first):
            self.module.run_pass(self.root)
        second = io.StringIO()
        with redirect_stderr(second):
            self.module.run_pass(self.root)
        self.assertIn("no publish binding", first.getvalue())
        self.assertEqual(second.getvalue(), "")

    def test_a_disabled_binding_publishes_nothing(self):
        self._fresh_logs()
        keeper = self.var / "keeper"
        keeper.mkdir(parents=True, exist_ok=True)
        (keeper / "publish.json").write_text(
            json.dumps({"enabled": False,
                        "repo": "/nonexistent/sample-repo"}),
            encoding="utf-8")
        _, outcome = self.module.run_pass(self.root)
        self.assertEqual(outcome, "disabled")


if __name__ == "__main__":
    unittest.main()
