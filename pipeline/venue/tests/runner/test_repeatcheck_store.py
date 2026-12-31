import importlib.util
"""Repeat check and co-tenancy census over the
database: the reader family reads one fixture store
through the records wrapper."""

import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-01-05T11:00:00+00:00"
BASE = datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc)
NOW = BASE.timestamp()
SHA_A = "a" * 40


def _epoch(value):
    if value is None:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


_SEQ = [0]


def _load_pkg(tmp_path):
    """One stub package rooted at a scratch tree, with
    the runner's reader family loaded into it."""
    _SEQ[0] += 1
    name = f"runner_store_{_SEQ[0]}"
    root = tmp_path / name
    package = types.ModuleType(name)
    package.__path__ = [str(RUNNER)]
    sys.modules[name] = package
    foundation = types.ModuleType(f"{name}.foundation")
    foundation.REPO = root
    foundation.RUNS = root / "runs"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{name}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    mods = {}
    for mod_name in ("outcome", "records_face", "records_shards",
                     "records_history", "records_store",
                     "records_share", "records",
                     "repeatcheck_store", "repeatcheck"):
        mods[mod_name] = load_module(
            f"{name}.{mod_name}", RUNNER / f"{mod_name}.py",
            register=True)
    mods["runs_dir"] = foundation.RUNS
    mods["root"] = root
    return mods


def _stamp(hour, minute=0):
    return f"2026-01-05T{hour:02d}:{minute:02d}:00+00:00"


def _failure(run_id, started, finished, error="boom 12 widgets"):
    return {"run_id": run_id, "job": "widget-gate",
            "state": "failed", "exit_code": 3, "error": error,
            "transport": {"sha": SHA_A},
            "extra_args": ["--run", "gate"],
            "started_at": started, "finished_at": finished}


HISTORY = [
    {"run_id": "w0", "job": "widget-gate", "state": "failed",
     "finished_at": _stamp(11)},
    _failure("w1", _stamp(12), _stamp(12, 10)),
    _failure("w2", _stamp(12, 20), _stamp(12, 30),
             error="boom 99 widgets"),
    {"run_id": "w3", "job": "widget-gate", "state": "complete",
     "exit_code": 0, "started_at": _stamp(12, 40),
     "finished_at": _stamp(12, 50)},
    _failure("w4", _stamp(13), _stamp(13, 5), error="boom 7 widgets"),
    _failure("w5", _stamp(13, 10), _stamp(13, 15),
             error="boom 8 widgets"),
    {"run_id": "g1", "job": "gadget-gate", "state": "failed",
     "exit_code": 1, "error": "other",
     "started_at": _stamp(12, 5), "finished_at": _stamp(12, 6)},
]

CENSUS = [
    {"run_id": "c1", "job": "census-job", "state": "running",
     "target": "aux-host", "session": "sess-1",
     "share": {"workers": 2}, "started_at": _stamp(12)},
    {"run_id": "c2", "job": "census-job", "state": "running",
     "session": "sess-1", "share": {"workers": 3},
     "started_at": _stamp(12, 1)},
    {"run_id": "c3", "job": "census-job", "state": "claiming",
     "session": "sess-1", "started_at": _stamp(12, 2)},
    {"run_id": "c4", "job": "census-job", "state": "held",
     "session": "sess-1", "share": {"workers": 9},
     "started_at": _stamp(12, 3)},
    {"run_id": "c5", "job": "census-job", "state": "complete",
     "session": "sess-1", "share": {"workers": 9},
     "started_at": _stamp(12, 4)},
    {"run_id": "c6", "job": "census-job", "state": "running",
     "target": "other-host", "share": {"workers": 5},
     "started_at": _stamp(12, 5)},
]


def _plant(mods, records):
    store = mods["records_store"].Store(mods["root"] / "runs.db")
    for rec in records:
        store.append_with_outbox(rec)


@pytest.fixture()
def mods(tmp_path):
    loaded = _load_pkg(tmp_path)
    _plant(loaded, HISTORY + CENSUS)
    return loaded


def test_load_history_and_verdict(mods):
    hist = mods["repeatcheck"].load_history(
        mods["runs_dir"], "widget-gate")
    assert [r["run_id"] for r in hist] == [
        "w0", "w1", "w2", "w3", "w4", "w5"]

    job = {"transport": {"sha": SHA_A},
           "extra_args": ["--run", "gate"], "timeout_s": 100}
    verdict = mods["repeatcheck"].verdict_for(
        "widget-gate", job, runs_dir=mods["runs_dir"],
        now=NOW + 7200)
    assert verdict["verdict"] == "CONVICTED"
    assert verdict["prior_run_ids"] == ["w4", "w5"]

    convictions = mods["repeatcheck"].convictions_for(mods["runs_dir"])
    assert len(convictions) == 1
    assert convictions[0]["prior_run_ids"] == ["w4", "w5"]


def test_override_lifecycle(mods):
    store = mods["repeatcheck_store"]
    runs = mods["runs_dir"]
    granted = store.grant_override(
        runs, job_name="widget-gate", fingerprint="fp123",
        reason="known flake", now=NOW)
    found = dict(store.find_override(
        runs, job_name="widget-gate", fingerprint="fp123",
        now=NOW + 10))
    listed = store.list_overrides(runs, now=NOW + 10)
    consumed = store.mark_consumed(
        runs, dict(found), now=NOW + 20)
    after = store.find_override(
        runs, job_name="widget-gate", fingerprint="fp123",
        now=NOW + 30)
    second = store.grant_override(
        runs, job_name="widget-gate", fingerprint="fp123",
        reason="second", now=NOW + 40)
    revoked = store.revoke_override(
        runs, run_id=second["run_id"], now=NOW + 50)
    store.grant_override(
        runs, job_name="widget-gate", fingerprint="fp123",
        reason="third", ttl_s=10, now=NOW + 60)
    expired = store.expire_overrides(runs, now=NOW + 100)
    assert granted is not None and listed
    assert found["state"] == "granted"
    assert after is None
    assert consumed["state"] == "consumed"
    assert revoked["state"] == "revoked"
    assert [r["reason"] for r in expired] == ["third"]


def test_share_census(mods):
    combos = [{}, {"target": "aux-host"}, {"session": "sess-1"},
              {"target": "aux-host", "session": "sess-1"},
              {"session": "sess-1", "exclude_run_id": "c1"}]
    share = mods["records_share"]
    out = [share.live_share_census(mods["runs_dir"], **combo)
           for combo in combos]
    assert out[0] == {"workers": 10, "stamped": 3,
                      "unstamped": 1, "unreadable": 0,
                      "tenants": 4, "claiming": 1}
    assert out[1]["workers"] == 2
    assert out[2]["workers"] == 5
    assert out[3]["workers"] == 5
    assert out[4]["workers"] == 3
