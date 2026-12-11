"""Cutover wiring tests: the folded workers in the
workbench serve.

server/attention_workers.workers() is the registration
server/serving.build_mount merges into the workbench
serve's supervised workers (the cutover wiring for
fold plan B2): the measure loop on the legacy capacity
cadence and the digest loop in the legacy save-epoch
form, over the store at attention_store_path. The pins:

- workers() names exactly the two folded workers,
  under their legacy names;
- build_mount's worker table carries both, beside the
  workbench's own loops;
- the measure loop passes immediately, then waits
  max(60 s, capacity_collect_minutes) between passes;
- the digest loop passes when the store epoch moves
  and at the max-age bound, and only polls otherwise
  (a pass is counted through the module's own seam);
- store_epoch moves when a store write lands and is
  stable when nothing writes.

The proof runs in a fresh interpreter (the
test_attention_api form): the server package reads its
config at import, so the fixture config must be
installed before the import. Offline, temp-dir only.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WORKRECORD_ROOT = Path(__file__).resolve().parents[2]

DRIVER = r'''
import json
import os
import sys
import threading
from pathlib import Path

base = Path(sys.argv[1])
root = Path(sys.argv[2])
sys.path.insert(0, str(root))
sys.path.insert(0, str(root.parent))

result = {}


def check(name, fn):
    try:
        result[name] = {"ok": bool(fn())}
    except Exception as exc:
        result[name] = {"ok": False,
                        "detail": f"{type(exc).__name__}: {exc}"}


base.mkdir(parents=True, exist_ok=True)
state_dir = base / "state"
state_dir.mkdir(parents=True, exist_ok=True)
cfg = {"workspace_root": str(base), "sweep_roots": [str(base)],
       "state_dir": str(state_dir)}
cfg_path = state_dir / "config.json"
cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
os.environ["WB_VIEWER_CONFIG"] = str(cfg_path)

from attention.settings import Settings
from lib import attention as att
from server import attention_workers as workers_mod
from server import serving

DB = base / "attention.db"
att.put_kv(DB, "tap_counts", {})


def workers_named():
    return set(workers_mod.workers(DB)) == {
        "attention-capacity", "attention-digest"}


def mount_carries_the_workers():
    _mount, mount_workers, _host, _port = serving.build_mount()
    return {"attention-capacity", "attention-digest"} <= set(
        mount_workers)


class FakeStop:
    """A stop event that ends the loop after `waits`
    waits, recording every wait's seconds."""

    def __init__(self, waits):
        self._waits_left = waits
        self.waits = []

    def is_set(self):
        return self._waits_left <= 0

    def wait(self, seconds):
        self.waits.append(seconds)
        self._waits_left -= 1
        return self._waits_left <= 0


def measure_cadence():
    calls = []
    original = workers_mod.measure_pass
    workers_mod.measure_pass = (
        lambda db_path, settings=None: calls.append(db_path))
    try:
        stop = FakeStop(2)
        workers_mod.measure_loop(
            stop, DB, settings=Settings(capacity_collect_minutes=5.0))
    finally:
        workers_mod.measure_pass = original
    return len(calls) == 2 and stop.waits == [300.0, 300.0]


def digest_epoch_form():
    calls = []
    original = workers_mod.digest_pass
    workers_mod.digest_pass = (
        lambda db_path, settings=None, now=None: calls.append(now))
    try:
        stop = FakeStop(6)
        settings = Settings(digest_poll_s=0.5, digest_max_age_s=3600.0)
        # Between the second and third polls a store
        # write lands, moving the epoch.
        real_wait = stop.wait

        def wait(seconds):
            outcome = real_wait(seconds)
            if len(stop.waits) == 2:
                att.put_kv(DB, "tap_counts", {"moved": 1})
            return outcome

        stop.wait = wait
        workers_mod.digest_loop(stop, DB, settings=settings)
    finally:
        workers_mod.digest_pass = original
    # Pass 1: the first look. Pass 2: the epoch moved.
    # The remaining polls find nothing due.
    return len(calls) == 2 and stop.waits == [0.5] * 6


def epoch_moves_on_write():
    before = workers_mod.store_epoch(DB)
    stable = workers_mod.store_epoch(DB) == before
    att.put_shape(DB, "presence", {"mode": "active"})
    moved = workers_mod.store_epoch(DB) != before
    return stable and moved


check("workers_named", workers_named)
check("mount_carries_the_workers", mount_carries_the_workers)
check("measure_cadence", measure_cadence)
check("digest_epoch_form", digest_epoch_form)
check("epoch_moves_on_write", epoch_moves_on_write)

print(json.dumps(result))
'''


def _python():
    venv = WORKRECORD_ROOT / ".venv" / "bin" / "python"
    return str(venv) if venv.is_file() else sys.executable


class AttentionServeWiringTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name) / "fx"
        proc = subprocess.run(
            [_python(), "-c", DRIVER, str(base),
             str(WORKRECORD_ROOT)],
            capture_output=True, text=True, timeout=280)
        if proc.returncode != 0:
            raise AssertionError(
                f"driver failed:\n{proc.stdout}\n"
                f"{proc.stderr}")
        cls.result = json.loads(
            proc.stdout.strip().splitlines()[-1])

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def assertCheck(self, name):
        outcome = self.result[name]
        self.assertTrue(outcome["ok"],
                        f"{name}: {outcome.get('detail')}")

    def test_workers_named(self):
        self.assertCheck("workers_named")

    def test_mount_carries_the_workers(self):
        self.assertCheck("mount_carries_the_workers")

    def test_measure_cadence(self):
        self.assertCheck("measure_cadence")

    def test_digest_epoch_form(self):
        self.assertCheck("digest_epoch_form")

    def test_epoch_moves_on_write(self):
        self.assertCheck("epoch_moves_on_write")


if __name__ == "__main__":
    unittest.main()
