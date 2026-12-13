"""The supervised-unit registry (keeper bootstrap GB-1):
descriptors under ops/registry.d/ are the unit set of
record, and the loader refuses a descriptor that drifts
from the shape — an unknown field, an id that disagrees
with its filename, a dangling or cyclic requirement, or
a systemd claim that units-spec.json does not carry (or
that no descriptor claims, the other direction). A
fixture registry with a fourth service proves both
consumers — the health probe's surface map and this
loader — pick a new service up as data, with no consumer
edit (the GB-2 spec lane).
"""

import copy
import importlib.util
import json
import shutil
import unittest
from pathlib import Path

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


unitreg = _load("unitreg", OPS_DIR / "unitreg.py")


def _service(id_, **overrides):
    desc = {
        "id": id_, "kind": "service", "enabled": True,
        "order": 100, "requires": [],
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
    desc.update(overrides)
    return desc


class RealRegistryTests(unittest.TestCase):
    def test_the_real_registry_validates(self):
        self.assertEqual(unitreg.validate_registry(OPS_DIR), [])

    def test_the_fleet_services_are_registered(self):
        registry = unitreg.load(OPS_DIR)
        for id_ in ("core", "workbench", "venue"):
            self.assertEqual(registry[id_]["kind"], "service")
        self.assertEqual(registry["wake-poller"]["kind"], "poller")
        # Enabled by GB-9: the descriptor landed disabled
        # in GB-1 and the status sweep's arrival flipped it.
        self.assertTrue(registry["wake-poller"]["enabled"])
        for id_ in ("python3", "root-venv", "frontend-dist",
                    "ssh-config", "ssh-key"):
            self.assertEqual(registry[id_]["kind"], "dep")
        self.assertTrue(registry["ssh-key"]["human"])

    def test_commands_come_from_the_templates(self):
        registry = unitreg.load(OPS_DIR)
        resolved = unitreg.resolve(
            registry["core"], {"ROOT": "/r", "PYTHON": "/p",
                               "HOME": "/h", "VAR": "/v"})
        self.assertEqual(resolved["command"],
                         ["/p", "/r/run.py", "serve"])
        self.assertEqual(
            registry["workbench"]["systemd"]["units"],
            ["workbench.service", "workbench-watchdog.service",
             "workbench-watchdog.timer"])

    def test_registry_sha_is_stable(self):
        self.assertEqual(unitreg.registry_sha(OPS_DIR),
                         unitreg.registry_sha(OPS_DIR))


class ValidationTests(unittest.TestCase):
    def test_unknown_field_is_refused(self):
        desc = _service("x", bogus=1)
        self.assertTrue(any("unknown field" in problem
                            for problem in unitreg.validate(desc)))

    def test_none_shaped_health_is_refused(self):
        desc = _service("x", health={})
        self.assertTrue(unitreg.validate(desc))

    def test_bad_restart_policy_is_refused(self):
        desc = _service("x")
        desc["restart"]["policy"] = "sometimes"
        self.assertTrue(unitreg.validate(desc))


class FixtureRegistryTests(unittest.TestCase):
    """A scratch registry.d beside a scratch units-spec:
    the cross-checks and the fourth-service pickup."""

    def setUp(self):
        import testsupport
        self.tmp = Path(testsupport.scratch_dir("unitreg-"))
        self.addCleanup(testsupport.release, self.tmp)
        self.ops = self.tmp / "ops"
        (self.ops / "registry.d").mkdir(parents=True)
        spec = [{"out": "alpha.service"}, {"out": "beta.service"}]
        (self.ops / "units-spec.json").write_text(
            json.dumps(spec), encoding="utf-8")
        self.alpha = _service(
            "alpha", systemd={"units": ["alpha.service"]})
        self.beta = _service(
            "beta", systemd={"units": ["beta.service"]})

    def _write(self, desc):
        (self.ops / "registry.d" / f"{desc['id']}.json").write_text(
            json.dumps(desc), encoding="utf-8")

    def test_id_must_equal_filename(self):
        self._write(self.alpha)
        (self.ops / "registry.d" / "beta.json").write_text(
            json.dumps(dict(self.beta, id="gamma")),
            encoding="utf-8")
        problems = unitreg.validate_registry(self.ops)
        self.assertTrue(any("filename" in problem
                            for problem in problems), problems)

    def test_requires_must_name_an_existing_id(self):
        self._write(dict(self.alpha, requires=["ghost"]))
        self._write(self.beta)
        problems = unitreg.validate_registry(self.ops)
        self.assertTrue(any("unknown id" in problem
                            for problem in problems), problems)

    def test_requires_cycle_is_refused(self):
        self._write(dict(self.alpha, requires=["beta"]))
        self._write(dict(self.beta, requires=["alpha"]))
        problems = unitreg.validate_registry(self.ops)
        self.assertTrue(any("cycle" in problem
                            for problem in problems), problems)

    def test_unclaimed_spec_entry_fails(self):
        self._write(self.alpha)
        problems = unitreg.validate_registry(self.ops)
        self.assertTrue(any("claimed by no descriptor" in problem
                            for problem in problems), problems)

    def test_double_claimed_spec_entry_fails(self):
        self._write(self.alpha)
        self._write(dict(self.beta,
                         systemd={"units": ["alpha.service",
                                            "beta.service"]}))
        problems = unitreg.validate_registry(self.ops)
        self.assertTrue(any("claimed by both" in problem
                            for problem in problems), problems)

    def test_a_fourth_service_is_picked_up_as_data(self):
        self._write(self.alpha)
        self._write(self.beta)
        self.assertEqual(unitreg.validate_registry(self.ops), [])
        extra = _service(
            "extra",
            surfaces=[{"name": "extra", "path": "/health",
                       "expect": "ok-true",
                       "port": {"env": "EXTRA_PORT",
                                "default": 8910}}])
        (self.ops / "units-spec.json").write_text(
            json.dumps([{"out": "alpha.service"},
                        {"out": "beta.service"},
                        {"out": "extra.service"}]),
            encoding="utf-8")
        self._write(dict(extra,
                         systemd={"units": ["extra.service"]}))
        self.assertEqual(unitreg.validate_registry(self.ops), [])
        registry = unitreg.load(self.ops)
        self.assertIn("extra", registry)
        self.assertEqual(
            registry["extra"]["surfaces"][0]["name"], "extra")


if __name__ == "__main__":
    unittest.main()
