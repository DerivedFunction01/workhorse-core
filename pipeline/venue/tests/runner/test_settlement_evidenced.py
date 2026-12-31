import importlib.util
"""Evidenced settlement (venue unification, W5 item 1): the
settlement table's evidenced row. An EVIDENCED record past
its own bound whose venue read stays unresolved is never a
verdict below the consecutive-failure bound — the count
stamps on the record and the record stands — and at the
bound (the reader's own poll-failure bound, 3) it
terminalizes failed with the bound named.

The specimen is teal-delta-62's hole: an evidenced Colab
record whose session stood listed but unreadable had no
terminal seam — the census verdict needs absence, and the
reader's poll-failure leg classifies only toward absence.
Local evidenced records take the same row through the
reconcile (their every-read path); a resolved reading
clears the count on either venue.

Drives sweep.py against a stub foundation rooted in a tmp
dir (test_local_record_truth's loader shape), with the
Colab read patched at the sweep's own reading seam — the
adapter's mapping itself is pinned in test_colab_adapter.
"""

import json
import os
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

NOW = "2026-11-24T17:40:00+00:00"
PKG = "runner_settlement_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class _LeaseFoundation:
    ABSENT_CONFIRM_S = 900

    def clear_absent_stamp(self, repo, session):
        pass

    def absent_since(self, repo, session):
        return None

    def stamp_absent(self, repo, session, since, at):
        pass


class _LocalVenue:
    def __init__(self, readings):
        self._readings = readings

    def read_run_state(self, repo, rec, target=None):
        return self._readings[rec["run_id"]]


class _Lease:
    foundation = _LeaseFoundation()

    def __init__(self, readings):
        self.local_venue = _LocalVenue(readings)

    def live_sessions(self, colab, repo):
        return []


def load_sweep(runs: Path, var: Path, readings):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: NOW
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.colab = None
    foundation.json_object_from_output = _json_object_from_output
    foundation.lease = _Lease(readings)
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module(f"{PKG}.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module(f"{PKG}.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    load_module(f"{PKG}.reader", REPO / "sync" / "runner" / "reader.py", register=True)
    return load_module(f"{PKG}.sweep", REPO / "sync" / "runner" / "sweep.py", register=True)


def _store(runs: Path):
    return sys.modules["runner_settlement_unit.records_store"].Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _colab_evidenced(run_id: str) -> dict:
    # Evidence advanced (last_evidence_at past started_at),
    # the run's own 600 s bound long expired against the
    # wall clock, and no collector has attended in hours.
    return {
        "run_id": run_id, "job": "job", "venue": "colab", "session": "sess-1",
        "state": "running", "started_at": "2026-11-24T10:00:00+00:00",
        "last_evidence_at": "2026-11-24T12:00:00+00:00", "timeout_s": 600,
        "caller": "specimen",
    }


def test_evidenced_colab_record_terminalizes_at_the_failure_bound(tmp_path):
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-20261124T100000Z"
    _plant(runs, _colab_evidenced(rid))
    sweep._colab_reading = lambda rec: {"reading": "unknown"}
    # Below the bound: counted, never a verdict.
    assert sweep.terminal_stale_never_evidenced() == []
    rec = _read(runs, rid)
    assert rec["state"] == "running" and rec["settlement_read_failures"] == 1
    assert sweep.terminal_stale_never_evidenced() == []
    rec = _read(runs, rid)
    assert rec["state"] == "running" and rec["settlement_read_failures"] == 2
    # At the bound: failed, with the bound named.
    findings = sweep.terminal_stale_never_evidenced()
    rec = _read(runs, rid)
    assert rec["state"] == "failed"
    assert "bound 3" in rec["error"] and "--resume" in rec["error"]
    assert [f["run_id"] for f in findings] == [rid]


def test_resolved_reading_clears_the_failure_count(tmp_path):
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-20261124T100000Z"
    rec = _colab_evidenced(rid)
    rec["settlement_read_failures"] = 2
    _plant(runs, rec)
    sweep._colab_reading = lambda r: {"reading": "exit", "exit_code": 0, "finished_at": None, "output_tail": ""}
    assert sweep.terminal_stale_never_evidenced() == []
    after = _read(runs, rid)
    # The exit reading stands for the poll path (no finalize
    # from a bare read); the count is cleared.
    assert after["state"] == "running" and after["settlement_read_failures"] == 0


def test_evidenced_local_record_counts_through_the_reconcile(tmp_path):
    runs, var = tmp_path / "runs", tmp_path / "var"
    rid = "job-20261124T100000Z"
    sweep = load_sweep(runs, var, {rid: {"reading": "unknown"}})
    rec = {
        "run_id": rid, "job": "job", "venue": "local", "session": "local-fixture",
        "state": "running", "started_at": "2026-11-24T10:00:00+00:00",
        "last_evidence_at": "2026-11-24T12:00:00+00:00", "timeout_s": 600,
        "caller": "specimen", "detached_launch": True,
    }
    _plant(runs, rec)
    live = _read(runs, rid)
    assert sweep._local_reconcile(live) is None
    after1 = _read(runs, rid)
    assert after1["state"] == "running" and after1["settlement_read_failures"] == 1
    assert sweep._local_reconcile(after1) is None
    finding = sweep._local_reconcile(_read(runs, rid))
    after3 = _read(runs, rid)
    assert after3["state"] == "failed" and "bound 3" in after3["error"]
    assert finding is not None and finding["run_id"] == rid
