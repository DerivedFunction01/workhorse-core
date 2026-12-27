"""The health probe's registry pickup (keeper bootstrap
GB-2): the probe builds its per-unit surface map from
ops/registry.d/, so a fourth service descriptor — in a
scratch copy of the ops tree — is probed with no edit to
healthcheck.py. The scratch copy also carries a scratch
units-spec.json, because the registry loader cross-checks
the descriptors against it.
"""

import importlib.util
import json
import shutil
import unittest
from pathlib import Path

import testsupport

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RegistryPickupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir("healthreg-"))
        self.addCleanup(testsupport.release, self.tmp)
        self.ops = self.tmp / "ops"
        self.ops.mkdir(parents=True)
        for name in ("healthcheck.py", "unitreg.py",
                     "units-spec.json"):
            shutil.copy2(OPS_DIR / name, self.ops / name)
        shutil.copytree(OPS_DIR / "registry.d",
                        self.ops / "registry.d")
        for name in ("paths.py", "argv.py", "env.py"):
            shutil.copy2(OPS_DIR.parent / name,
                         self.tmp / name)

    def test_a_fourth_service_is_probed_as_data(self):
        extra = {
            "id": "extra", "kind": "service", "enabled": True,
            "order": 200, "requires": [],
            "command": ["{PYTHON}", "{ROOT}/run.py", "serve"],
            "cwd": "{ROOT}", "log": "{VAR}/extra.log",
            "health": {"probe": "healthcheck", "unit": "extra"},
            "surfaces": [{"name": "extra", "path": "/health",
                          "expect": "ok-true",
                          "port": {"env": "EXTRA_PORT",
                                   "default": 8910}}],
            "ports": [8910],
            "restart": {"policy": "always", "backoff_s": 2,
                        "burst": 5, "interval_s": 300},
            "ladder": {"episode_s": 900, "down_streak": 3,
                       "restore_window_s": 60,
                       "fresh_window_s": 180},
            "systemd": {"units": []},
        }
        (self.ops / "registry.d" / "extra.json").write_text(
            json.dumps(extra), encoding="utf-8")
        module = _load("healthcheck_extra",
                       self.ops / "healthcheck.py")
        self.assertIn("extra", module.UNIT_SURFACES)
        names = [surface[0]
                 for surface in module.surfaces_for("extra")]
        self.assertEqual(names, ["extra"])
        urls = [surface[1]
                for surface in module.surfaces_for("extra")]
        self.assertEqual(urls, ["http://127.0.0.1:8910/health"])
        fleet = [surface[0] for surface in module.surfaces_for()]
        self.assertEqual(
            fleet, ["scheduling", "workbench", "lease-panel",
                    "extra"])

    def test_a_poller_is_probed_through_its_declared_unit(self):
        module = _load("healthcheck_poller",
                       self.ops / "healthcheck.py")
        self.assertIn("wake-poller", module.UNIT_SURFACES)
        self.assertIn(
            "wake-poller",
            module.DECL["flags"]["unit"]["choices"])
        names = [surface[0]
                 for surface in module.surfaces_for("wake-poller")]
        self.assertEqual(names, ["scheduling"])
        fleet = [surface[0] for surface in module.surfaces_for()]
        self.assertEqual(
            fleet, ["scheduling", "workbench", "lease-panel"])


if __name__ == "__main__":
    unittest.main()
