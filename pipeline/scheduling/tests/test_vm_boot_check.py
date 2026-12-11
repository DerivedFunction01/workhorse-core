"""Suite coverage for the VM boot check's scheduler
surface probe (ops/server-care/vm_boot_check.sh): the
probed port is the scheduler's own resolved port
(SCHEDULER_PORT override, then the live config's port
at the scheduling root), never a standing literal. An
unresolved port leaves the surface unprobed and the
boot report names it in the LOST vocabulary.

The script runs against a fixture root (its own copy,
paths.sh, the argv adapter) with the boot-id source and
the state file pointed at fixture files through the
script's env seams; the fictional ports answer nothing,
so a probed surface reports LOST with the resolved URL
in the line — the URL is the assertion.
"""
import os
import shutil
import subprocess
import unittest

import testsupport

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VmBootCheckCase(unittest.TestCase):
    def setUp(self):
        self.tmp = testsupport.scratch_dir('vm-boot-test-')
        self.addCleanup(testsupport.release, self.tmp)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.root, "ops", "server-care"))
        shutil.copy(
            os.path.join(REPO, "ops", "server-care", "vm_boot_check.sh"),
            os.path.join(self.root, "ops", "server-care",
                         "vm_boot_check.sh"))
        shutil.copy(os.path.join(REPO, "ops", "paths.sh"),
                    os.path.join(self.root, "ops", "paths.sh"))
        os.makedirs(os.path.join(self.tmp, "platform"))
        shutil.copy(os.path.join(REPO, "..", "platform", "argv.sh"),
                    os.path.join(self.tmp, "platform", "argv.sh"))
        self.boot_id = os.path.join(self.tmp, "boot_id")
        with open(self.boot_id, "w") as fh:
            fh.write("boot-b\n")
        self.state = os.path.join(self.tmp, "last_boot_id")
        with open(self.state, "w") as fh:
            fh.write("boot-a\n")
        for name in ("SCHEDULER_PORT",):
            saved = os.environ.pop(name, None)
            if saved is not None:
                self.addCleanup(
                    lambda n=name, v=saved: os.environ.__setitem__(n, v))

    def write_config(self, text):
        if text is None:
            return
        with open(os.path.join(self.root, "config.json"), "w") as fh:
            fh.write(text)

    def run_check(self, extra_env=None):
        env = dict(os.environ)
        env.update({
            "SCHEDULER_VM_BOOT_STATE": self.state,
            "SCHEDULER_VM_BOOT_ID_FILE": self.boot_id,
        })
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", os.path.join(self.root, "ops", "server-care",
                                  "vm_boot_check.sh")],
            capture_output=True, text=True, env=env, timeout=60)

    def test_scheduler_probe_port_comes_from_the_config(self):
        self.write_config('{"port": 8911}')
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("RESTART:", result.stdout)
        self.assertIn(
            "LOST: surface not answering: scheduler "
            "http://127.0.0.1:8911/health", result.stdout)
        self.assertNotIn("8906", result.stdout)

    def test_scheduler_probe_port_env_override_still_wins(self):
        self.write_config('{"port": 8911}')
        result = self.run_check({"SCHEDULER_PORT": "8912"})
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(
            "LOST: surface not answering: scheduler "
            "http://127.0.0.1:8912/health", result.stdout)

    def test_unresolvable_port_is_named_not_probed(self):
        self.write_config(None)
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(
            "LOST: scheduler surface not probed: port unresolved",
            result.stdout)
        self.assertNotIn("surface not answering: scheduler",
                         result.stdout)

    def test_same_boot_is_silent(self):
        self.write_config('{"port": 8911}')
        with open(self.state, "w") as fh:
            fh.write("boot-b\n")
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout, "")

    def test_no_stale_port_literal_stands_in_the_script(self):
        with open(os.path.join(
                REPO, "ops", "server-care", "vm_boot_check.sh")) as fh:
            self.assertNotIn("8906", fh.read())


if __name__ == "__main__":
    unittest.main()
