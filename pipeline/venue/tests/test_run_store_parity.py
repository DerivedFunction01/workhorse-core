"""Run-store backend parity for the lease readers (step 6.5):
one fixture population planted as record files and as
database rows must give every moved reader identical
findings — same records, same order, same counts — under
both values of VENUE_RUNS_BACKEND.

The readers pinned: the lease seam itself
(lease.core.run_store), the pruned-jobs projection
(lease.core.records), orphan evidence (lease.state.orphans),
session load (lease.sessions.load), runtime-identity
affected work (lease.sessions.identity), sync-claim activity
(lease.sync.syncclaims), the extend guard's in-flight scan
(sync/extend_guard.py), and the venue-state single-record
read (lease.lifecycle.venue_state).

One divergence is pinned, not smoothed: a torn record file
reads as an "unknown" live entry under the file backend;
under the store a torn record cannot exist — the row
assembles or is absent, so the registration prunes.
"""

import importlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
import repo_fixture  # noqa: E402
from module_loader import load_lease  # noqa: E402

lease = load_lease("lease_parity")
run_store = importlib.import_module("lease_parity.core.run_store")
core_records = importlib.import_module("lease_parity.core.records")
orphans = importlib.import_module("lease_parity.state.orphans")
load = importlib.import_module("lease_parity.sessions.load")
identity = importlib.import_module("lease_parity.sessions.identity")
syncclaims = importlib.import_module("lease_parity.sync.syncclaims")
venue_state = importlib.import_module("lease_parity.lifecycle.venue_state")

sys.path.insert(0, str(REPO / "sync"))
import extend_guard  # noqa: E402

T0 = datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc)

POPULATION = [
    {"run_id": "run-c", "job": "j", "session": "sess-2", "caller": "alpha", "state": "polling", "started_at": T0.isoformat()},
    {"run_id": "run-a", "job": "j", "session": "sess-1", "caller": "alpha", "state": "running", "started_at": T0.isoformat()},
    {"run_id": "run-d", "job": "j", "caller": "gamma", "state": "running", "started_at": T0.isoformat()},
    {"run_id": "run-b", "job": "j", "session": "sess-1", "caller": "beta", "state": "complete", "started_at": T0.isoformat()},
]


class Backends:
    """The same population in two scratch repos; each read
    runs under its own backend flag, file form first."""

    def __init__(self, tmp_path, monkeypatch):
        self._mp = monkeypatch
        self.file_root = repo_fixture.scratch_repo(tmp_path / "fileform")
        runs = self.file_root / "results" / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        for rec in POPULATION:
            path = runs / f"{rec['run_id']}.json"
            path.write_text(json.dumps(rec))
            ts = T0.timestamp()
            os.utime(path, (ts, ts))
        self.db_root = repo_fixture.scratch_repo(tmp_path / "dbform")
        store = run_store.store(self.db_root)
        for rec in POPULATION:
            store.append_with_outbox(rec)

    def file(self, fn):
        self._mp.delenv("VENUE_RUNS_BACKEND", raising=False)
        return fn(self.file_root)

    def db(self, fn):
        self._mp.setenv("VENUE_RUNS_BACKEND", "db")
        return fn(self.db_root)


def test_seam_records_and_single_read_agree(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    file_records = b.file(run_store.records)
    db_records = b.db(run_store.records)
    assert db_records == file_records
    assert [r["run_id"] for r in file_records] == ["run-a", "run-b", "run-c", "run-d"]
    assert b.db(lambda root: run_store.record(root, "run-c")) == b.file(lambda root: run_store.record(root, "run-c"))
    assert b.db(lambda root: run_store.record(root, "run-absent")) is None
    assert b.file(lambda root: run_store.record(root, "run-absent")) is None
    assert b.db(run_store.record_entries) == b.file(run_store.record_entries)


def test_pruned_projection_agrees(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    rec = {"session": "sess-1", "jobs": ["run-a", "run-b", "run-missing"]}
    file_live = b.file(lambda root: core_records.live_jobs(root, rec))
    db_live = b.db(lambda root: core_records.live_jobs(root, rec))
    assert db_live == file_live
    assert [e["id"] for e in file_live] == ["run-a"]
    file_backing = b.file(lambda root: core_records.run_backing(root, "run-a"))
    db_backing = b.db(lambda root: core_records.run_backing(root, "run-a"))
    assert db_backing == file_backing and db_backing[1] is True
    assert b.db(lambda root: core_records.run_backing(root, "run-missing")) == (None, False)


def test_orphan_evidence_agrees(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    live_entry = {"session": "sess-2", "endpoint": None, "shape_class": "high_ram"}
    file_entry = b.file(lambda root: orphans.derive_orphan(root, live_entry))
    db_entry = b.db(lambda root: orphans.derive_orphan(root, live_entry))
    assert db_entry == file_entry
    assert file_entry["jobs_in_flight"] == 1
    assert file_entry["jobs_in_flight_entries"][0]["id"] == "run-c"


def test_session_load_agrees(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    now_dt = T0 + timedelta(minutes=10)
    file_load = b.file(lambda root: load.session_load(root, now_dt))
    db_load = b.db(lambda root: load.session_load(root, now_dt))
    assert db_load == file_load


def test_affected_work_agrees(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    rec = {"session": "sess-1", "jobs": ["run-a", "run-b"]}
    file_work = b.file(lambda root: identity._affected_work(root, rec))
    db_work = b.db(lambda root: identity._affected_work(root, rec))
    assert db_work == file_work


def test_syncclaims_agree(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    file_pairs = b.file(syncclaims._run_records)
    db_pairs = b.db(syncclaims._run_records)
    assert [r for r, _ in db_pairs] == [r for r, _ in file_pairs]
    for (_, file_stamp), (_, db_stamp) in zip(file_pairs, db_pairs):
        assert abs(db_stamp - file_stamp) < 0.01
    now_dt = T0 + timedelta(minutes=5)
    file_callers = b.file(lambda root: syncclaims.active_callers(root, "sess-1", now_dt))
    db_callers = b.db(lambda root: syncclaims.active_callers(root, "sess-1", now_dt))
    assert db_callers == file_callers


def test_extend_guard_inflight_agrees(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    file_sessions = b.file(extend_guard._inflight_sessions)
    db_sessions = b.db(extend_guard._inflight_sessions)
    assert db_sessions == file_sessions
    assert file_sessions == {"sess-1", "sess-2"}


def test_venue_state_single_read_agrees(tmp_path, monkeypatch):
    b = Backends(tmp_path, monkeypatch)
    file_rec = b.file(lambda root: venue_state.run_record_for(root, "run-a"))
    db_rec = b.db(lambda root: venue_state.run_record_for(root, "run-a"))
    assert db_rec == file_rec
    assert b.db(lambda root: venue_state.run_record_for(root, "run-absent")) is None
    assert b.file(lambda root: venue_state.run_record_for(root, "run-absent")) is None


def test_torn_record_is_a_file_backend_form(tmp_path, monkeypatch):
    file_root = repo_fixture.scratch_repo(tmp_path / "tornfile")
    runs = file_root / "results" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "run-torn.json").write_text("{torn")
    db_root = repo_fixture.scratch_repo(tmp_path / "torndb")
    rec = {"session": "sess-1", "jobs": ["run-torn"]}
    monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
    file_live = core_records.live_jobs(file_root, rec)
    assert [e["id"] for e in file_live] == ["run-torn"]
    assert file_live[0]["state"] == "unknown"
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    assert core_records.live_jobs(db_root, rec) == []
