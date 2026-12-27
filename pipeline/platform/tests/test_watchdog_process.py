"""The watchdog ladder under the process actuator
(keeper bootstrap GB-5): the ladder scenarios of
test_watchdog_ladder.py run with WORKHORSE_ACTUATOR=
process against the same copied ops tree, with the
health probe simulated behind the ladder's
WORKHORSE_PYTHON seam and the supervised command a fake
run.py that answers (touches the healed flag) once the
supervisor starts it. Each scenario must land on the
same exit code and message class as its systemd twin.
No process outlives the class.
"""

import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path

import testsupport

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"

FAKE_PYTHON = """\
#!/usr/bin/env bash
case "$*" in
    *healthcheck.py*)
        [ -f "$STUB_DIR/healed" ] && exit 0 || exit 1 ;;
    *)
        echo "fake-python: unexpected: $*" >&2
        exit 1 ;;
esac
"""

FAKE_RUN = """\
import os
import time
from pathlib import Path

Path(os.environ["STUB_DIR"], "healed").touch()
while True:
    time.sleep(1)
"""


class WatchdogProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(testsupport.scratch_dir("watchdog-process-"))
        cls.root = cls.tmp / "repo"
        cls.ops = cls.root / "pipeline" / "platform" / "ops"
        shutil.copytree(
            OPS_DIR, cls.ops,
            ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("paths.py", "writer.py", "argv.sh",
                     "argv.py", "env.py"):
            shutil.copy2(OPS_DIR.parent / name,
                         cls.ops.parent / name)
        (cls.root / "run.py").write_text(FAKE_RUN,
                                         encoding="utf-8")
        cls.stub_dir = cls.tmp / "stub"
        cls.stub_dir.mkdir()
        cls.bin_dir = cls.tmp / "bin"
        cls.bin_dir.mkdir()
        fake = cls.bin_dir / "fake-python"
        fake.write_text(FAKE_PYTHON, encoding="utf-8")
        fake.chmod(0o755)
        cls.var = cls.root / "pipeline" / "platform" / "var"
        cls.var.mkdir(parents=True, exist_ok=True)
        cls.proc_dir = cls.var / "proc"

    @classmethod
    def tearDownClass(cls):
        cls.act("act_stop core || true; act_stop workbench "
                "|| true; act_stop venue || true")
        testsupport.release(cls.tmp)

    @classmethod
    def _env(cls):
        env = dict(os.environ)
        env["HOME"] = str(cls.tmp / "home")
        env["STUB_DIR"] = str(cls.stub_dir)
        env["WORKHORSE_ACTUATOR"] = "process"
        env["WORKHORSE_PYTHON"] = str(cls.bin_dir / "fake-python")
        # The process form's restore window prices real
        # supervisor startup (an interpreter pass over
        # the descriptor), where the systemd stub heals
        # synchronously inside its start verb.
        env["WORKHORSE_WATCHDOG_RESTORE_WINDOW_S"] = "15"
        return env

    @classmethod
    def act(cls, verbs):
        script = (f". {cls.ops}/actuators/process.sh\n{verbs}\n")
        return subprocess.run(
            ["bash", "-c", script], env=cls._env(),
            capture_output=True, text=True, timeout=120)

    def setUp(self):
        self.act("act_stop core || true; act_stop workbench "
                 "|| true; act_stop venue || true")
        (self.stub_dir / "healed").unlink(missing_ok=True)
        if self.var.exists():
            for path in self.var.glob("watchdog-*"):
                path.unlink()
            for path in self.proc_dir.glob("*"):
                path.unlink()

    def run_ladder(self, unit, env_extra=None):
        env = self._env()
        env["CORE_UNIT"] = unit
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            ["bash", str(self.ops / "watchdog.sh")],
            env=env, capture_output=True, text=True,
            timeout=300)

    def wait_healed(self, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if (self.stub_dir / "healed").exists():
                return
            time.sleep(0.2)
        raise AssertionError("the fake serve never answered")

    def supervisor_pid(self, unit):
        pidfile = self.proc_dir / f"{unit}.pid"
        if not pidfile.exists():
            return None
        return pidfile.read_text(encoding="utf-8").strip()

    def boot_env(self, boot_id):
        boot_file = self.stub_dir / "boot_id"
        boot_file.write_text(boot_id + "\n", encoding="utf-8")
        return {"WORKHORSE_WATCHDOG_BOOT_ID_FILE":
                str(boot_file)}

    def test_healthy_unit_is_silent(self):
        self.act("act_start venue")
        proc = self.run_ladder("venue")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")

    def test_never_started_unit_is_started_on_first_pass(self):
        proc = self.run_ladder("core")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("not active", proc.stderr)
        self.assertIn("restored", proc.stderr)
        self.assertIsNotNone(self.supervisor_pid("core"))

    def test_failed_unit_recovers_via_reset(self):
        self.proc_dir.mkdir(parents=True, exist_ok=True)
        (self.proc_dir / "venue.failed").touch()
        proc = self.run_ladder("venue")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("failed state", proc.stderr)
        self.assertIn("restored", proc.stderr)
        self.assertFalse((self.proc_dir / "venue.failed").exists())

    def test_foreign_process_is_refused(self):
        (self.stub_dir / "healed").touch()
        proc = self.run_ladder("venue")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("foreign process", proc.stderr)
        self.assertIsNone(self.supervisor_pid("venue"))

    def test_slow_but_alive_is_never_restarted(self):
        self.act("act_start workbench")
        pid_before = self.supervisor_pid("workbench")
        self.wait_healed()
        (self.stub_dir / "healed").unlink()
        for _ in range(2):
            proc = self.run_ladder("workbench")
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("not acting", proc.stderr)
            self.assertEqual(
                self.supervisor_pid("workbench"), pid_before)
        # The third consecutive failure reaches the down
        # act: the supervisor is replaced (and its fresh
        # command answers again, so the run restores).
        proc = self.run_ladder("workbench")
        self.assertNotEqual(
            self.supervisor_pid("workbench"), pid_before)

    def test_down_streak_is_consecutive_not_cumulative(self):
        self.act("act_start workbench")
        pid_before = self.supervisor_pid("workbench")
        self.wait_healed()
        (self.stub_dir / "healed").unlink()
        self.run_ladder("workbench")
        self.run_ladder("workbench")
        (self.stub_dir / "healed").touch()
        proc = self.run_ladder("workbench")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(
            (self.var / "watchdog-downstreak-workbench").exists())
        (self.stub_dir / "healed").unlink()
        self.run_ladder("workbench")
        self.run_ladder("workbench")
        self.assertEqual(
            self.supervisor_pid("workbench"), pid_before)

    def test_episode_marker_from_this_boot_gates(self):
        marker = self.var / "watchdog-episode-venue"
        marker.write_text(f"{int(time.time())} boot-current\n",
                          encoding="utf-8")
        proc = self.run_ladder(
            "venue", self.boot_env("boot-current"))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("escalating", proc.stderr)
        self.assertIsNone(self.supervisor_pid("venue"))

    def test_episode_marker_from_another_boot_never_gates(self):
        marker = self.var / "watchdog-episode-venue"
        marker.write_text(f"{int(time.time())} boot-previous\n",
                          encoding="utf-8")
        proc = self.run_ladder(
            "venue", self.boot_env("boot-current"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("restored", proc.stderr)
        self.assertTrue(marker.read_text(
            encoding="utf-8").rstrip().endswith(" boot-current"))


if __name__ == "__main__":
    unittest.main()
