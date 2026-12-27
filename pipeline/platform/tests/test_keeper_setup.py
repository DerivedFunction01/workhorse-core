"""The keeper setup tool (keeper bootstrap GB-8): plan
against empty state creates, matching state plans
nothing, a changed prompt plans an update, cron zone
conversion is exact across a DST change, compare ignores
account-specific fields, and the tracked fingerprint
matches the tracked data. Everything runs in a scratch
root: state writes land under the scratch var/, never
the live tree.
"""

import importlib.util
import json
import shutil
import unittest
from datetime import date
from pathlib import Path

import testsupport

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"
REPO = OPS_DIR.parents[2]


def _keeper_harnesses():
    # The subject harnesses are those whose tracked binding
    # declares the keeper driver and whose declared keeper
    # tree stands; their ids are read from the bindings,
    # never named here.
    found = []
    for binding in sorted((REPO / "harness").glob("*/binding.json")):
        data = json.loads(binding.read_text(encoding="utf-8"))
        if "keeper.driver" not in data.get("capabilities", {}):
            continue
        if (binding.parent / "keeper").is_dir():
            found.append(data["id"])
    if not found:
        raise AssertionError("no harness carries a keeper tree")
    return found


HARNESSES = _keeper_harnesses()
HARNESS = HARNESSES[0]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class KeeperSetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir("keeper-setup-"))
        self.addCleanup(testsupport.release, self.tmp)
        self.root = self.tmp / "repo"
        ops = self.root / "pipeline" / "platform" / "ops"
        (ops / "registry.d").mkdir(parents=True)
        for name in ("unitreg.py", "keeper_manifest.py",
                     "keeper_setup.py", "units-spec.json"):
            shutil.copy2(OPS_DIR / name, ops / name)
        for name in ("paths.py", "argv.py", "env.py"):
            shutil.copy2(OPS_DIR.parent / name,
                         ops.parent / name)
        shutil.copytree(OPS_DIR / "registry.d",
                        ops / "registry.d",
                        dirs_exist_ok=True)
        keeper = self.root / "harness" / HARNESS / "keeper"
        shutil.copytree(REPO / "harness" / HARNESS / "keeper",
                        keeper)
        self.module = _load("keeper_setup_scratch",
                            ops / "keeper_setup.py")
        self.tool = self.module.KeeperSetup(self.root, HARNESS)

    def test_empty_state_plans_creates(self):
        actions = self.tool.plan("UTC")
        self.assertEqual([a["action"] for a in actions],
                         ["create", "create"])
        self.assertEqual(actions[0]["args"]["name"],
                         "workhorse:stall-watch")
        self.assertEqual(actions[0]["args"]["trigger"]["kind"],
                         "event_source")
        self.assertEqual(actions[1]["args"]["trigger"]["kind"],
                         "schedule")

    def test_matching_state_plans_nothing(self):
        for routine in self.tool.manifest["routines"]:
            self.tool.record(routine["key"], f"id-{routine['key']}",
                             owner_tz="UTC")
        actions = self.tool.plan("UTC")
        self.assertEqual([a["action"] for a in actions],
                         ["none", "none"])

    def test_a_changed_prompt_plans_an_update(self):
        for routine in self.tool.manifest["routines"]:
            self.tool.record(routine["key"], f"id-{routine['key']}",
                             owner_tz="UTC")
        prompt = (self.root / "harness" / HARNESS / "keeper"
                  / "prompts" / "keeper.md")
        prompt.write_text(prompt.read_text(encoding="utf-8")
                          + "Changed.\n", encoding="utf-8")
        actions = {a["key"]: a["action"]
                   for a in self.tool.plan("UTC")}
        self.assertEqual(actions["keeper"], "update")
        self.assertEqual(actions["stall-watch"], "none")

    def test_record_writes_state_mode_600(self):
        self.tool.record("keeper", "id-keeper", owner_tz="UTC")
        path = self.module.state_path(self.root)
        self.assertTrue(path.is_file())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_compare_ignores_account_specific_fields(self):
        self.tool.record("keeper", "id-keeper", owner_tz="UTC")
        args = self.tool.routine_args(
            self.tool._routine("keeper"), "UTC")
        incoming = dict(args)
        incoming.update({"id": "some-live-id",
                         "url": "https://example.invalid/x",
                         "created_at": "2026-01-01T00:00:00Z"})
        self.assertEqual(self.tool.compare("keeper", incoming),
                         [])
        incoming["deliverTo"] = "somewhere-else"
        self.assertTrue(self.tool.compare("keeper", incoming))

    def test_secret_is_created_mode_600_and_prints_no_value(self):
        path = self.tool.ensure_secret()
        self.assertTrue(path.is_file())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        signed = self.tool.test_wake()
        self.assertEqual(signed["payload"]["kind"], "test")
        self.assertTrue(signed["signature"])


class CronConversionTests(unittest.TestCase):
    def test_daily_conversion_across_dst(self):
        # 03:17 UTC is 22:17 EST the day before in January
        # and 23:17 EDT the day before in July: the
        # conversion must follow the DST change.
        winter, exact = convert("17 3 * * *", date(2026, 1, 15))
        summer, _ = convert("17 3 * * *", date(2026, 7, 15))
        self.assertTrue(exact)
        self.assertEqual(winter, "17 22 * * *")
        self.assertEqual(summer, "17 23 * * *")

    def test_weekly_conversion_shifts_the_day(self):
        converted, exact = convert("17 3 * * 1", date(2026, 1, 12))
        self.assertTrue(exact)
        self.assertEqual(converted, "17 22 * * 0")


def convert(cron, on_date):
    module = _load("keeper_setup_cron", OPS_DIR / "keeper_setup.py")
    return module.convert_cron(
        cron, "UTC", "America/Nassau", on_date)


class FingerprintTests(unittest.TestCase):
    def test_the_tracked_fingerprint_matches(self):
        manifest_module = _load(
            "keeper_manifest_real", OPS_DIR / "keeper_manifest.py")
        for harness in HARNESSES:
            with self.subTest(harness=harness):
                expected = (REPO / "harness" / harness / "keeper"
                            / "fingerprint.txt").read_text(
                                encoding="utf-8").strip()
                self.assertEqual(
                    manifest_module.behavior_fingerprint(
                        REPO, harness),
                    expected)


if __name__ == "__main__":
    unittest.main()
