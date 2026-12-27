"""The process actuator (keeper bootstrap GB-4):
actuators/process.sh + supervise.sh supervise a fake
service in a scratch root — start and active, crash and
relaunch, burst exhaustion writing the failed marker,
stop killing the whole process group, and a stale
pidfile whose pid now belongs to another program
reading not-active. No process outlives the class: the
teardown stops every unit it started and reaps the
decoys it spawned.
"""

import json
import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path

import testsupport

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"

FAKE_SERVICE = """\
import os
import subprocess
import sys
import time
from pathlib import Path

home = Path(os.environ["FAKE_DIR"])
mode_file = home / "mode"
mode = mode_file.read_text(encoding="utf-8").strip() \\
    if mode_file.exists() else "run"
if mode == "crash":
    sys.exit(1)
child = subprocess.Popen(["sleep", "300"])
(home / "child.pid").write_text(str(child.pid),
                                encoding="utf-8")
(home / "started").touch()
while True:
    time.sleep(1)
"""


def _descriptor(id_):
    return {
        "id": id_, "kind": "service", "enabled": True,
        "order": 100, "requires": [],
        "command": ["{PYTHON}", "{ROOT}/fake_service.py"],
        "cwd": "{ROOT}", "log": "{VAR}/fake.log",
        "health": {"probe": "healthcheck", "unit": id_},
        "ports": [],
        "restart": {"policy": "always", "backoff_s": 0,
                    "burst": 3, "interval_s": 60},
        "ladder": {"episode_s": 900, "down_streak": 3,
                   "restore_window_s": 60, "fresh_window_s": 180},
        "systemd": {"units": []},
    }


class ProcessActuatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(testsupport.scratch_dir("actuator-"))
        cls.root = cls.tmp / "repo"
        cls.ops = (cls.root / "pipeline" / "platform" / "ops")
        (cls.ops / "actuators").mkdir(parents=True)
        (cls.ops / "registry.d").mkdir(parents=True)
        for name in ("unitreg.py", "supervise.sh"):
            shutil.copy2(OPS_DIR / name, cls.ops / name)
        shutil.copy2(OPS_DIR.parent / "env.py",
                     cls.ops.parent / "env.py")
        shutil.copy2(OPS_DIR / "actuators" / "process.sh",
                     cls.ops / "actuators" / "process.sh")
        (cls.ops / "units-spec.json").write_text(
            "[]", encoding="utf-8")
        (cls.ops / "registry.d" / "fakesvc.json").write_text(
            json.dumps(_descriptor("fakesvc")), encoding="utf-8")
        (cls.root / "fake_service.py").write_text(
            FAKE_SERVICE, encoding="utf-8")
        cls.fake_dir = cls.tmp / "fake"
        cls.fake_dir.mkdir()
        cls.proc_dir = cls.tmp / "proc"
        cls.decoys = []

    @classmethod
    def tearDownClass(cls):
        cls.run_verbs("act_stop fakesvc || true")
        for proc in cls.decoys:
            proc.kill()
        testsupport.release(cls.tmp)

    @classmethod
    def run_verbs(cls, verbs):
        env = dict(os.environ)
        env["FAKE_DIR"] = str(cls.fake_dir)
        env["WORKHORSE_PROC_DIR"] = str(cls.proc_dir)
        script = (f". {cls.ops}/actuators/process.sh\n"
                  f"{verbs}\n")
        return subprocess.run(
            ["bash", "-c", script], env=env,
            capture_output=True, text=True, timeout=120)

    def set_mode(self, mode):
        (self.fake_dir / "mode").write_text(mode,
                                            encoding="utf-8")

    def wait_for(self, predicate, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.2)
        return predicate()

    def pidfile_pid(self):
        pidfile = self.proc_dir / "fakesvc.pid"
        if not pidfile.exists():
            return None
        return int(pidfile.read_text(encoding="utf-8").strip())

    def test_start_active_stop(self):
        self.set_mode("run")
        proc = self.run_verbs(
            "act_start fakesvc && act_active fakesvc")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.wait_for(
            lambda: (self.fake_dir / "started").exists()))
        pid = self.pidfile_pid()
        self.assertIsNotNone(pid)
        child_pid = int((self.fake_dir / "child.pid").read_text(
            encoding="utf-8"))
        proc = self.run_verbs("act_stop fakesvc")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.wait_for(
            lambda: not _alive(pid), timeout=5))
        self.assertTrue(self.wait_for(
            lambda: not _alive(child_pid), timeout=5),
            "stop must kill the whole process group")
        proc = self.run_verbs("act_active fakesvc")
        self.assertNotEqual(proc.returncode, 0)

    def test_crash_relaunch_and_burst_marker(self):
        self.set_mode("crash")
        self.run_verbs("act_start fakesvc")
        marker = self.proc_dir / "fakesvc.failed"
        self.assertTrue(
            self.wait_for(marker.exists, timeout=30),
            "burst exhaustion must write the failed marker")
        proc = self.run_verbs("act_failed fakesvc")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.wait_for(
            lambda: self.pidfile_pid() is None, timeout=10),
            "the supervisor exits once the burst is spent")
        self.run_verbs("act_reset_failed fakesvc")
        self.assertFalse(marker.exists())
        self.set_mode("run")

    def test_stale_pidfile_of_a_foreign_process(self):
        decoy = subprocess.Popen(["sleep", "300"])
        self.decoys.append(decoy)
        self.proc_dir.mkdir(parents=True, exist_ok=True)
        (self.proc_dir / "fakesvc.pid").write_text(
            f"{decoy.pid}\n", encoding="utf-8")
        proc = self.run_verbs("act_active fakesvc")
        self.assertNotEqual(
            proc.returncode, 0,
            "a pid recycled by another program is not active")
        decoy.kill()


def _alive(pid):
    # A zombie is not alive: its supervisor parent is
    # gone and the orphan may linger unreaped in this
    # sandbox, so the /proc state is the verdict.
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            state = fh.read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state != "Z"


if __name__ == "__main__":
    unittest.main()
