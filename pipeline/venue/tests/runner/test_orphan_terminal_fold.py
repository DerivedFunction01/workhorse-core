"""The orphan terminal fold: every terminal transition
lands a finished_at.
The defect: records.mark_terminal stamped no finished_at
"""

import importlib.util
import json
import os
import subprocess as sp
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

_PKG = "runner_orphan_fold_unit"
NOW = "2026-11-23T00:00:00+00:00"
T0 = datetime(2026, 11, 23, tzinfo=timezone.utc).timestamp()
STARTED = "2026-11-22T22:00:00+00:00"
SUPPLIED = "2026-11-22T23:30:00+00:00"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _iso(at_epoch):
    return datetime.fromtimestamp(at_epoch, tz=timezone.utc).isoformat()


def _dead_pid() -> int:
    p = sp.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class _LeaseFoundation:
    ABSENT_CONFIRM_S = 900

    def clear_absent_stamp(self, repo, session):
        pass

    def absent_since(self, repo, session):
        return None

    def stamp_absent(self, repo, session, since, at):
        pass


class _Lease:
    foundation = _LeaseFoundation()

    def live_sessions(self, colab, repo):
        return []


def _load(tmp_path):
    os.environ["VENUE_RUNNER_VAR"] = str(tmp_path / "var")
    package = types.ModuleType(_PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[_PKG] = package
    foundation = types.ModuleType(f"{_PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = tmp_path / "runs"
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: NOW
    foundation.epoch = lambda v: (
        datetime.fromisoformat(str(v)).timestamp() if v else None
    )
    foundation.staged_write = lambda path, data: Path(path).write_bytes(
        data if isinstance(data, bytes) else data.encode()
    )

    def _json_object_from_output(stdout):
        data, _end = json.JSONDecoder().raw_decode(stdout[stdout.index("{"):])
        if not isinstance(data, dict):
            raise ValueError("CLI output's first JSON value is not an object")
        return data

    foundation.json_object_from_output = _json_object_from_output
    foundation.colab = None
    foundation.lease = _Lease()
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    sys.modules[f"{_PKG}.foundation"] = foundation
    mods = {}
    for name in ("records", "claims", "driver_face", "unknown_settle", "sweep"):
        mods[name] = load_module(
            f"{_PKG}.{name}", REPO / "sync" / "runner" / f"{name}.py",
            register=True,
        )
    return mods


def _plant(mods, **extra):
    rec = {
        "run_id": "widget-fold-20261122T220000Z",
        "job": "widget-fold",
        "caller": "test:lane",
        "state": "running",
        "started_at": STARTED,
        "last_evidence_at": STARTED,
    }
    rec.update(extra)
    mods["records"].save_record(rec)
    return rec


def _standing(mods, run_id="widget-fold-20261122T220000Z"):
    return mods["records"].load_run_record(run_id)


def test_orphan_settle_lands_finished_at_and_class(tmp_path):
    mods = _load(tmp_path)
    rec = _plant(mods, launch_confirmed_at=STARTED)
    mods["sweep"]._orphan(rec)
    standing = _standing(mods)
    assert standing["state"] == "orphaned"
    assert standing["orphan_noted_at"] == NOW
    assert standing["finished_at"] == NOW
    assert standing["outcome_class"] == "launch"
    assert standing["terminal_event_state"] == "orphaned"


def test_daemon_orphan_settle_lands_finished_at_and_class(tmp_path):
    mods = _load(tmp_path)
    rec = _plant(
        mods, state="starting", daemon_child_pid=_dead_pid(),
    )
    result = mods["driver_face"].settle_daemon_orphan(rec)
    assert "withheld" not in result
    standing = _standing(mods)
    assert standing["state"] == "failed"
    assert standing["launch_lost"] is True
    assert standing["finished_at"] == NOW
    assert standing["outcome_class"] == "dispatch-blocked"


def test_dead_letter_settle_lands_finished_at_and_class(tmp_path):
    mods = _load(tmp_path)
    rec = _plant(
        mods,
        last_evidence_at=_iso(T0 - 60),
        unknown_since=_iso(T0),
        unknown_windows=1,
        unknown_extended_at=_iso(T0 + 901),
    )
    decision = mods["unknown_settle"].settle_unknown(rec, at_epoch=T0 + 1802)
    assert decision["action"] == "dead-letter"
    standing = _standing(mods)
    assert standing["state"] == "orphaned"
    assert standing["verdict"] == "UNKNOWN_DEAD_LETTER"
    assert standing["dead_lettered_at"] == _iso(T0 + 1802)
    assert standing["finished_at"] == NOW
    assert standing["outcome_class"] == "dispatch-blocked"


def test_supplied_finished_at_is_never_overwritten(tmp_path):
    mods = _load(tmp_path)
    records = mods["records"]
    rec = _plant(mods)
    records.mark_terminal(rec, "failed", error="boom", finished_at=SUPPLIED)
    assert _standing(mods)["finished_at"] == SUPPLIED


def test_carried_finished_at_survives_a_default_transition(tmp_path):
    mods = _load(tmp_path)
    records = mods["records"]
    rec = _plant(mods, finished_at=SUPPLIED)
    records.mark_terminal(rec, "failed", error="boom")
    assert _standing(mods)["finished_at"] == SUPPLIED


def test_same_state_rewrite_without_finished_at_keeps_the_stamp(tmp_path):
    mods = _load(tmp_path)
    records = mods["records"]
    rec = _plant(mods)
    records.mark_terminal(rec, "failed", error="boom")
    delivery_copy = _standing(mods)
    del delivery_copy["finished_at"]
    delivery_copy["closure_note"] = "closed by venue-runner: delivered"
    records.save_record(delivery_copy)
    assert _standing(mods)["finished_at"] == NOW


def test_same_state_rewrite_with_null_finished_at_keeps_the_stamp(tmp_path):
    mods = _load(tmp_path)
    records = mods["records"]
    rec = _plant(mods)
    records.mark_terminal(rec, "failed", error="boom")
    delivery_copy = _standing(mods)
    delivery_copy["finished_at"] = None
    records.save_record(delivery_copy)
    assert _standing(mods)["finished_at"] == NOW


def test_same_state_rewrite_carrying_a_stamp_wins(tmp_path):
    mods = _load(tmp_path)
    records = mods["records"]
    rec = _plant(mods)
    records.mark_terminal(rec, "failed", error="boom")
    rewrite = _standing(mods)
    rewrite["finished_at"] = SUPPLIED
    records.save_record(rewrite)
    assert _standing(mods)["finished_at"] == SUPPLIED
