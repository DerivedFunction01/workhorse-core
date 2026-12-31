import importlib.util
"""The daemon driver's birth boot: the environment-kill
face of the daemon-orphan settle.

Daemon drivers die with machine-instance restarts: the
instance is replaced and every daemonized launch in
flight dies with it, no traceback, no cause on any face
of its own record. The settle test (daemon_orphan)
already closes such a record on its dead pid alone, but
its text was the generic launch-lost form advising a
--resume — a form that does not govern a dead instance's
run (a resume attaches to a record; the re-drive is a
fresh daemonize fire). The cure stamps the record at
its driver's birth with the machine's boot identity
(daemon_boot_id: spawn_daemon beside the pid stamp,
stamp_takeover where the pid stamp moves), and
settle_daemon_orphan reads the stamp against the
settling machine's own boot: a mismatch names the
environment kill and the fresh-fire form. An absent or
matching stamp settles with the standing text,
byte-unchanged — and an unstamped record never reaches
the boot read at all (the bind is call-time, guarded by
the stamp's presence: the stub foundations the claim
harnesses load carry no boot_id). These pins drive
claims.py against a stub foundation rooted in a tmp
dir, test_claims' loader shape.
"""

import json
import os
import subprocess as sp
import sys
import types
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

RID = "job-20261123T110000Z"

@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")

STARTED = "2026-11-23T11:00:00+00:00"
BORN_BOOT = "11111111-2222-3333-4444-555555555555"
LIVE_BOOT = "99999999-8888-7777-6666-555555555555"
ABSENT = object()


def _read(tmp_path):
    store = sys.modules["runner_boot_unit.records_store"].Store(
        tmp_path / "runs.db")
    return store.read(RID)


def load_claims(runs: Path, boot=ABSENT):
    package = types.ModuleType("runner_boot_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_boot_unit"] = package
    foundation = types.ModuleType("runner_boot_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs / "runs.db"
    foundation.now = lambda: STARTED

    def _epoch(value):
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            return None

    foundation.epoch = _epoch
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    if boot is not ABSENT:
        foundation.boot_id = lambda: boot
    sys.modules["runner_boot_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_boot_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    return load_module("runner_boot_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)


def _dead_pid() -> int:
    p = sp.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _starting_rec(pid: int, **over) -> dict:
    rec = {"run_id": RID, "job": "job", "state": "starting", "started_at": STARTED, "daemon_child_pid": pid}
    rec.update(over)
    return rec


def _standing_error(pid: int) -> str:
    return f"record still 'starting' with its daemon driver (pid {pid}) dead and no launch begun: the daemonized launch died before the launch landed; relaunch with --resume {RID} to retry"


STANDING_ACTION = "marked failed (launch-lost): daemon-orphaned 'starting' record whose daemon driver died pre-launch; relaunch with --resume RUN_ID"


def test_mismatched_boot_settles_as_environment_kill(tmp_path):
    """The driver's birth boot names a different instance
    than the settling machine's: the settle names the
    environment kill, both boot prefixes stand on the
    face, and the re-drive is the fresh-fire form — no
    --resume anywhere in the branch's text."""
    claims = load_claims(tmp_path, boot=LIVE_BOOT)
    pid = _dead_pid()
    rec = _starting_rec(pid, daemon_boot_id=BORN_BOOT)
    finding = claims.settle_daemon_orphan(rec)
    assert rec["state"] == "failed"
    assert rec["launch_lost"] is True
    error = rec["error"]
    assert "the daemon driver died with the machine instance (boot 11111111 -> 99999999)" in error
    assert "re-fire as a fresh daemonize fire of the sealed job" in error
    assert "--resume" not in error
    assert "machine instance" in finding["action"]
    assert "fresh daemonize fire" in finding["action"]
    assert "--resume" not in finding["action"]
    on_disk = _read(tmp_path)
    assert on_disk["error"] == error


def test_matching_boot_settles_with_the_standing_text(tmp_path):
    """Birth boot and settling boot are one instance: the
    driver died inside its window, and the settle is the
    standing form, byte-unchanged."""
    claims = load_claims(tmp_path, boot=BORN_BOOT)
    pid = _dead_pid()
    rec = _starting_rec(pid, daemon_boot_id=BORN_BOOT)
    finding = claims.settle_daemon_orphan(rec)
    assert rec["state"] == "failed"
    assert rec["error"] == _standing_error(pid)
    assert finding["action"] == STANDING_ACTION


def test_absent_boot_stamp_settles_with_the_standing_text(tmp_path):
    """No stamp on the record: the standing form — and
    the boot read is never reached, proven by a stub
    foundation carrying no boot_id at all."""
    claims = load_claims(tmp_path)
    pid = _dead_pid()
    rec = _starting_rec(pid)
    finding = claims.settle_daemon_orphan(rec)
    assert rec["state"] == "failed"
    assert rec["error"] == _standing_error(pid)
    assert finding["action"] == STANDING_ACTION


def test_takeover_restamps_the_birth_boot(tmp_path):
    """The takeover moves the driver stamp to the taking-
    over process; the birth boot moves with it, so a
    later settle reads the stamp against the new driver's
    own instance, not its predecessor's."""
    claims = load_claims(tmp_path, boot=LIVE_BOOT)
    dead = _dead_pid()
    rec = _starting_rec(dead, daemon_boot_id=BORN_BOOT)
    claims.stamp_takeover(rec)
    assert rec["daemon_child_pid"] == os.getpid()
    assert rec["claim_takeover_from"] == dead
    assert rec["daemon_boot_id"] == LIVE_BOOT
