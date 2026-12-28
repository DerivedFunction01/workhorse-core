"""Lifecycle pass parity: the retirement and census
walks read the same fixture store through the file
backend and the database backend, same findings."""

import json
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest

from module_loader import load_module

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
STARTED = "2026-12-08T11:00:00+00:00"
NOW = datetime.fromisoformat("2026-12-28T00:00:00+00:00").timestamp()
OLD = "2026-12-10T10:01:00+00:00"


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _rec(run_id, branch, *, state="complete", collected=True,
         verified=OLD, started="2026-12-10T09:00:00+00:00",
         error=None, push_failed=False):
    rec = {
        "run_id": run_id, "job": "job-x", "caller": "parity",
        "state": state, "started_at": started,
        "finished_at": "2026-12-10T10:00:00+00:00",
        "terminal_event_at": "2026-12-10T10:00:00+00:00",
        "results": {"route": "branch", "repo": f"repo-{branch}",
                    "branch": f"results/{branch}",
                    "clone_url": f"file:///origin-{branch}"},
    }
    if collected:
        rec["collected_at"] = "2026-12-10T10:05:00+00:00"
    if verified is not None:
        rec["results"]["verified_at"] = verified
    if push_failed:
        rec["error"] = "results-push-failed: remote rejected"
        rec["results"]["push_outcome"] = "push-failed"
    if error is not None:
        rec["error"] = error
    return rec


FIXTURE = [
    _rec("run-a1", "a", started="2026-12-11T09:00:00+00:00"),
    _rec("run-a2", "a", state="failed", verified=None,
         push_failed=True, started="2026-12-09T09:00:00+00:00"),
    _rec("run-b1", "b", collected=False),
    _rec("run-c1", "c", state="running", verified=None),
    _rec("run-d1", "d", verified="2026-12-27T12:00:00+00:00"),
    {"run_id": "run-p1", "job": "job-x", "state": "complete",
     "started_at": "2026-12-10T09:00:00+00:00",
     "results": {"route": "pull"}},
]

_PKG_SEQ = [0]


def _load(root):
    """The lifecycle module and its store, under one
    stub package rooted at root."""
    _PKG_SEQ[0] += 1
    pkg = f"runner_lifecycle_parity_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg] = package
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = root
    foundation.RUNS = root / "runs"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.JOBS = root / "jobs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg}.foundation"] = foundation
    mods = {}
    for name in ("outcome", "records_face", "records_shards",
                 "records_share", "records_history",
                 "records_store", "records", "results_lifecycle"):
        mods[name] = load_module(f"{pkg}.{name}", RUNNER / f"{name}.py",
                                 register=True)
    return mods


def _plant_files(root):
    for rec in FIXTURE:
        (root / "runs" / f"{rec['run_id']}.json").write_text(
            json.dumps(rec))


def _plant_db(mods, root):
    store = mods["records_store"].Store(root / "runs.db")
    for rec in FIXTURE:
        store.append_with_outbox(rec)


def _passes(mods, monkeypatch):
    """Both lifecycle passes over the planted store,
    with the deletion act recorded, never run."""
    lifecycle = mods["results_lifecycle"]
    monkeypatch.setattr(
        lifecycle, "time",
        types.SimpleNamespace(time=lambda: NOW))
    acted = []
    monkeypatch.setattr(
        lifecycle, "_delete_branch",
        lambda url, branch: (acted.append((url, branch)),
                             ("retired", None))[1])
    due = lifecycle.retirement_due(
        lifecycle._all_records(), now_epoch=NOW, grace_s=24 * 60 * 60)
    cadence = lifecycle.retire_due_branches()
    settle = lifecycle.retire_branch_at_settle(FIXTURE[0])
    return due, cadence, settle, acted


def test_lifecycle_reads_agree_across_backends(tmp_path, monkeypatch):
    file_root = tmp_path / "file"
    file_root.mkdir()
    file_mods = _load(file_root)
    _plant_files(file_root)
    monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
    file_records = file_mods["results_lifecycle"]._all_records()

    db_root = tmp_path / "db"
    db_root.mkdir()
    db_mods = _load(db_root)
    _plant_db(db_mods, db_root)
    assert not list((db_root / "runs").glob("*.json"))
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    db_records = db_mods["results_lifecycle"]._all_records()

    assert db_records == file_records
    assert [rec["run_id"] for rec in db_records] == \
        sorted(rec["run_id"] for rec in FIXTURE)


def test_lifecycle_findings_agree_across_backends(tmp_path, monkeypatch):
    file_root = tmp_path / "file"
    file_root.mkdir()
    file_mods = _load(file_root)
    _plant_files(file_root)
    monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
    file_pass = _passes(file_mods, monkeypatch)

    db_root = tmp_path / "db"
    db_root.mkdir()
    db_mods = _load(db_root)
    _plant_db(db_mods, db_root)
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    db_pass = _passes(db_mods, monkeypatch)

    assert db_pass == file_pass
    due, cadence, settle, acted = file_pass
    assert [entry["branch"] for entry in due] == \
        ["results/a", "results/b"]
    assert [entry["branch"] for entry in cadence] == \
        ["results/a", "results/b"]
    assert settle["branch"] == "results/a"
    assert settle["runs"] == ["run-a1", "run-a2"]
    assert acted == [("file:///origin-a", "results/a"),
                     ("file:///origin-b", "results/b"),
                     ("file:///origin-a", "results/a")]
