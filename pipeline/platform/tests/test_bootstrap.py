"""The keeper bootstrap (keeper bootstrap GB-6): a
second run is silent and acts on nothing; a missing dep
is installed before the services that require it start;
a missing human dep exits the run at the needs-human
class and starts nothing that requires it; a ladder
escalation lands in the report's escalations; a
concurrent run stands down on the flock. The actuator
is a stub script and the ladder a stub watchdog in a
scratch root — no live unit, port, or state is touched.
"""

import fcntl
import importlib.util
import json
import os
import shutil
import unittest
from pathlib import Path

import testsupport

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"

STUB_ACTUATOR = """\
act_active() { [ -f "$STUB_STATE/active-$1" ]; }
act_start() {
    [ -f "$STUB_STATE/failstart-$1" ] && return 1
    touch "$STUB_STATE/active-$1"
    return 0
}
act_loaded() { return 0; }
act_loadable() { return 0; }
act_failed() { return 1; }
act_reset_failed() { return 0; }
act_restart() { act_start "$1"; }
act_stop() { rm -f "$STUB_STATE/active-$1"; }
act_check() { echo "$1: current"; }
act_install() { return 0; }
act_set_names() { return 0; }
act_set_check() { return 0; }
act_set_install() { return 0; }
"""

STUB_WATCHDOG = """\
#!/usr/bin/env bash
[ -f "$STUB_STATE/ladder-fail-$CORE_UNIT" ] && exit 1
exit 0
"""


def _service(id_, order, requires):
    return {
        "id": id_, "kind": "service", "enabled": True,
        "order": order, "requires": requires,
        "command": ["{PYTHON}", "{ROOT}/run.py", "serve"],
        "cwd": "{ROOT}", "log": "{VAR}/x.log",
        "health": {"probe": "healthcheck", "unit": id_},
        "ports": [],
        "restart": {"policy": "always", "backoff_s": 2,
                    "burst": 5, "interval_s": 300},
        "ladder": {"episode_s": 900, "down_streak": 3,
                   "restore_window_s": 60, "fresh_window_s": 180},
        "systemd": {"units": []},
    }


def _dep(id_, order, check, install, human=False):
    return {"id": id_, "kind": "dep", "enabled": True,
            "order": order, "requires": [], "check": check,
            "install": install, "human": human}


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir("bootstrap-"))
        self.addCleanup(testsupport.release, self.tmp)
        self.root = self.tmp / "repo"
        self.ops = self.root / "pipeline" / "platform" / "ops"
        (self.ops / "registry.d").mkdir(parents=True)
        (self.ops / "actuators").mkdir(parents=True)
        for name in ("unitreg.py", "bootstrap.py",
                     "keeper_manifest.py", "units-spec.json"):
            shutil.copy2(OPS_DIR / name, self.ops / name)
        for name in ("paths.py", "argv.py"):
            shutil.copy2(OPS_DIR.parent / name,
                         self.ops.parent / name)
        (self.ops / "actuators" / "stub.sh").write_text(
            STUB_ACTUATOR, encoding="utf-8")
        watchdog = self.ops / "watchdog.sh"
        watchdog.write_text(STUB_WATCHDOG, encoding="utf-8")
        watchdog.chmod(0o755)
        self.state = self.tmp / "stub-state"
        self.state.mkdir()
        saved = os.environ.get("WORKHORSE_ACTUATOR")
        os.environ["WORKHORSE_ACTUATOR"] = "stub"
        os.environ["STUB_STATE"] = str(self.state)
        self.addCleanup(self._restore_env, saved)
        self.module = _load("bootstrap_scratch",
                            self.ops / "bootstrap.py")

    def _restore_env(self, saved):
        if saved is None:
            os.environ.pop("WORKHORSE_ACTUATOR", None)
        else:
            os.environ["WORKHORSE_ACTUATOR"] = saved
        os.environ.pop("STUB_STATE", None)

    def _write_registry(self, descriptors):
        for desc in descriptors:
            (self.ops / "registry.d"
             / f"{desc['id']}.json").write_text(
                json.dumps(desc), encoding="utf-8")

    def _base_registry(self, extra_deps=(), extra_services=()):
        self._write_registry([
            _dep("dep-present", 10, ["true"], ["true"]),
            _dep("dep-missing", 20,
                 ["test", "-f", "{VAR}/dep-installed"],
                 ["touch", "{VAR}/dep-installed"]),
            *extra_deps,
            _service("svc-a", 100, ["dep-missing"]),
            *extra_services,
        ])

    def _run(self):
        return self.module.Bootstrap(root=self.root).run()

    def test_second_run_is_silent_and_acts_on_nothing(self):
        self._base_registry()
        first = self._run()
        self.assertIn("start:svc-a", first["acted"])
        second = self._run()
        self.assertEqual(second["acted"], [])
        self.assertEqual(second["escalations"], [])
        self.assertTrue(second["ok"])

    def test_a_missing_dep_installs_before_services_start(self):
        self._base_registry()
        result = self._run()
        self.assertLess(result["acted"].index("dep:dep-missing"),
                        result["acted"].index("start:svc-a"))

    def test_a_missing_human_dep_blocks_its_dependents(self):
        self._base_registry(
            extra_deps=[_dep("dep-human", 30, ["false"], [],
                             human=True)],
            extra_services=[_service("svc-blocked", 110,
                                     ["dep-human"])])
        result = self._run()
        self.assertEqual(result["needs_human"], ["dep-human"])
        self.assertFalse(result["ok"])
        self.assertNotIn("start:svc-blocked", result["acted"])
        self.assertFalse(
            (self.state / "active-svc-blocked").exists())

    def test_a_ladder_escalation_is_reported(self):
        self._base_registry()
        (self.state / "ladder-fail-svc-a").touch()
        result = self._run()
        self.assertIn("svc-a", result["escalations"])
        self.assertFalse(result["ok"])

    def test_the_report_carries_exactly_the_documented_keys(self):
        self._base_registry()
        result = self._run()
        self.assertEqual(set(result),
                         set(self.module.REPORT_KEYS))

    def test_a_concurrent_run_stands_down(self):
        self._base_registry()
        var = self.root / "pipeline" / "platform" / "var"
        var.mkdir(parents=True, exist_ok=True)
        lock = open(var / "bootstrap.lock", "a",
                    encoding="utf-8")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code = self.module.main(["--report"], root=self.root)
        self.assertEqual(code, 0)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    unittest.main()
