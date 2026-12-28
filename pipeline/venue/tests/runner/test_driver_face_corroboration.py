"""The driver face: corroboration for the pid-decidable
settles (daemon-orphan, birth-lost).

The specimen class: a --poll against a daemonized run
that stood bound and uploading, its daemon child alive
and stamping its launch-window heartbeat minutes before,
ran the orphan sweep, whose daemon-orphan leg attempted
to settle the live run failed / launch-lost on the pid
reading alone — a reader whose process table could not
see the daemon (the poll rode the scheduler's ops route)
read the live pid as dead, and no face on the record
contradicted it, because the settle never read one. The
cure reads the driver face (driver_face) before either
pid-decidable settle lands: the pid leg plus the
heartbeat leg (the driver's own writing — its window
heartbeat stamps and its daemon log), composed as the
reaper's corroboration vocabulary composes its faces.
A face reading alive or unread withholds the settle and
stamps itself on the record; only a face that positively
reads death — pid dead AND no fresh driver writing —
settles, exactly as the settles did before.

These pins drive the settles against a stub foundation
rooted in a tmp dir, test_daemon_boot_stamp's loader
shape, with the package evicted per load so each test's
stub bindings stand alone.
"""

import json
import os
import subprocess as sp
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

PKG = "runner_driver_face_unit"
STALE = "2026-11-23T11:00:00+00:00"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def load_all(runs: Path, var: Path):
    evict_package(PKG)
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STALE
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.env = types.SimpleNamespace(mapping=lambda: {})
    sys.modules[f"{PKG}.foundation"] = foundation
    load_module(f"{PKG}.records", REPO / "sync" / "runner" / "records.py", register=True)
    claims = load_module(f"{PKG}.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    birth = load_module(f"{PKG}.birth", REPO / "sync" / "runner" / "birth.py", register=True)
    return claims, birth


def _dead_pid() -> int:
    p = sp.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _store(runs: Path):
    return sys.modules[f"{PKG}.records_store"].Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def test_dead_pid_with_fresh_window_heartbeat_withholds_the_daemon_settle(tmp_path):
    """The specimen: the pid reads dead (a reaped pid
    stands in for the reader whose table cannot see the
    daemon), but the daemon's own window heartbeat stands
    fresh on the record — the launch was mid-upload when
    the sweep came. The face reads alive, the settle is
    withheld, and the record stands unterminated with
    the face stamped on it. Pre-cure this record settled
    failed / launch-lost on the pid reading alone."""
    runs = tmp_path / "runs"
    claims, _birth = load_all(runs, tmp_path / "var")
    rid = "job-20261209T120000Z"
    _plant(runs, {"run_id": rid, "job": "job", "state": "starting", "started_at": STALE,
                  "birth_form": "daemonize", "daemon_child_pid": _dead_pid(),
                  "launch_phase": "uploading", "launch_window_at": _now()})
    assert claims.settle_daemon_orphans() == []
    rec = _read(runs, rid)
    assert rec["state"] == "starting"
    assert "launch_lost" not in rec
    assert rec["driver_face"]["reading"] == "alive"
    assert rec["driver_face"]["pid_alive"] is False
    assert rec["driver_face"]["heartbeat_fresh"] is True
    assert rec["driver_face"]["settle"] == "daemon-orphan"
    finding = claims.settle_daemon_orphan(rec)
    assert finding["withheld"] is True
    assert "withheld" in finding["action"]


def test_dead_pid_with_stale_faces_settles_as_today(tmp_path):
    """The control: the pid positively dead and every
    driver-written face positively stale — the adopted
    stamp and the window heartbeat old, the daemon log
    standing with an old mtime. The face reads dead, the
    settle is licensed, and the record terminalizes
    exactly as it did before the cure."""
    runs = tmp_path / "runs"
    claims, _birth = load_all(runs, tmp_path / "var")
    rid = "job-20261209T120100Z"
    _plant(runs, {"run_id": rid, "job": "job", "state": "starting", "started_at": STALE,
                  "birth_form": "daemonize", "daemon_child_pid": _dead_pid(),
                  "claim_adopted_at": STALE, "launch_window_at": STALE})
    log = tmp_path / f"{rid}.daemon.log"
    log.write_text("daemon log\n")
    old = datetime(2026, 11, 23, tzinfo=timezone.utc).timestamp()
    os.utime(log, (old, old))
    findings = claims.settle_daemon_orphans()
    assert [f["run_id"] for f in findings] == [rid]
    rec = _read(runs, rid)
    assert rec["state"] == "failed"
    assert rec["launch_lost"] is True
    assert "daemon driver" in rec["error"]
    assert "driver_face" not in rec


def test_stillborn_claim_with_an_untouched_empty_daemon_log_settles(tmp_path):
    """The tracker specimen: a daemonize pre-claim whose
    child died before writing anything — the claim
    deadline passed, the child pid provably dead, and
    the daemon log standing EMPTY at its spawn mtime.
    The empty log is the parent's spawn artifact, not
    the driver's writing: it corroborates nothing, the
    face reads dead on the pid leg, and the orphan
    settle lands on the claim's own clock instead of
    withholding for the stale-starting window."""
    runs = tmp_path / "runs"
    claims, _birth = load_all(runs, tmp_path / "var")
    rid = "job-20261227T223828Z"
    born = datetime.now(timezone.utc).timestamp() - 1800
    born_iso = datetime.fromtimestamp(born, tz=timezone.utc).isoformat()
    deadline_iso = datetime.fromtimestamp(born + 180, tz=timezone.utc).isoformat()
    _plant(runs, {"run_id": rid, "job": "job", "state": "claiming",
                  "started_at": born_iso, "birth_form": "daemonize",
                  "claim_by": "daemonize-parent", "claim_deadline": deadline_iso,
                  "daemon_child_pid": _dead_pid()})
    log = tmp_path / f"{rid}.daemon.log"
    log.write_bytes(b"")
    os.utime(log, (born, born))
    findings = claims.settle_daemon_orphans()
    assert [f["run_id"] for f in findings] == [rid]
    rec = _read(runs, rid)
    assert rec["state"] == "failed" and rec["launch_lost"] is True


def test_malformed_pid_stamp_reads_unread_and_never_settles(tmp_path):
    """The indeterminate face: the driver stamp is a
    string — a stamp that names no process. The pid
    predicate's standing speech still calls the record
    decidable (pid_alive refuses a malformed stamp as
    not-alive), but the face reads unread, and unknown
    is not orphan: the settle is withheld and the
    unread face is stamped on the record."""
    runs = tmp_path / "runs"
    claims, _birth = load_all(runs, tmp_path / "var")
    rid = "job-20261209T120200Z"
    rec = {"run_id": rid, "job": "job", "state": "starting", "started_at": STALE,
           "birth_form": "daemonize", "daemon_child_pid": "161309"}
    _plant(runs, rec)
    assert claims.daemon_orphan(rec) is True
    assert claims.settle_daemon_orphans() == []
    after = _read(runs, rid)
    assert after["state"] == "starting"
    assert "launch_lost" not in after
    assert after["driver_face"]["reading"] == "unread"
    assert after["driver_face"]["pid_alive"] is None


def test_birth_lost_with_fresh_window_heartbeat_withholds(tmp_path):
    """The birth face's twin specimen: a foreground
    record whose birth pid reads dead while its launch
    window's heartbeat stands fresh — the launcher was
    inside its window when the pass came, visible only
    to a reader whose table cannot see it. The birth
    predicate still decides the record lost on its face
    (the cure is the settle's, not the predicate's), and
    the settle is withheld on the corroborated face."""
    runs = tmp_path / "runs"
    _claims, birth = load_all(runs, tmp_path / "var")
    rid = "job-20261209T120300Z"
    rec = {"run_id": rid, "job": "job", "state": "starting", "started_at": STALE,
           "birth_form": "foreground", "birth_pid": _dead_pid(),
           "launch_window_at": _now()}
    _plant(runs, rec)
    assert birth.launch_lost(rec) is True
    assert birth.settle_launch_losts() == []
    after = _read(runs, rid)
    assert after["state"] == "starting"
    assert "launch_lost" not in after
    assert after["driver_face"]["reading"] == "alive"
    assert after["driver_face"]["settle"] == "birth-lost"
