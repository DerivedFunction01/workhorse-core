"""Step 5 specimens: the attach, history, verdict,
settle-enumeration, and route readers over the
database backend."""

import importlib.util
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

from module_loader import load_module

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
NOW = datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat()


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


_PKG_SEQ = [0]


def _package(tmp_path):
    """A stub package over a scratch store: foundation
    bound to tmp, the records chain loaded under it."""
    _PKG_SEQ[0] += 1
    pkg = f"sq5_unit_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg] = package
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "runs"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.VENUE = "test-venue"
    foundation.now = lambda: _iso(NOW)
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    env_spec = importlib.util.spec_from_file_location(
        "sq5_venue_env", REPO / "env.py")
    env = importlib.util.module_from_spec(env_spec)
    sys.modules[env_spec.name] = env
    env_spec.loader.exec_module(env)
    foundation.env = env
    sys.modules[f"{pkg}.foundation"] = foundation
    mods = {}
    for name in ("outcome", "records_face", "records_shards",
                 "records_history", "records_store",
                 "records_share", "records", "gate_verdicts",
                 "collection_settle", "routecheck"):
        mods[name] = load_module(
            f"{pkg}.{name}", RUNNER / f"{name}.py", register=True)
    return mods


def _seed(store, rec):
    store.append_with_outbox(rec)


def _rec(run_id, job, venue, state, started, **extra):
    rec = {"run_id": run_id, "job": job, "venue": venue,
           "state": state, "started_at": _iso(started)}
    rec.update(extra)
    return rec


def test_attach_newest_reads_the_db_query(tmp_path):
    mods = _package(tmp_path)
    store = mods["records_store"].Store(tmp_path / "runs.db")
    _seed(store, _rec("job-a-1", "job-a", "local", "complete",
                      NOW - timedelta(hours=2)))
    _seed(store, _rec("job-a-2", "job-a", "local", "running",
                      NOW - timedelta(hours=1)))
    _seed(store, _rec("job-a-3", "job-a", "colab", "running", NOW))
    _seed(store, _rec("job-c-1", "job-c", "colab", "running", NOW))
    attach = load_module("sq5_attach", RUNNER / "local_attach.py")
    seams = {"job_records":
             lambda job: store.for_jobs_newest_first([job])}
    newest = attach.newest_record_for_job("job-a", seams)
    assert newest is not None and newest["run_id"] == "job-a-2"
    assert attach.newest_record_for_job("job-c", seams) is None
    assert attach.newest_record_for_job("job-none", seams) is None


def test_history_reads_the_db_store(tmp_path, monkeypatch):
    mods = _package(tmp_path)
    store = mods["records_store"].Store(tmp_path / "runs.db")
    day = NOW - timedelta(days=1)
    _seed(store, _rec("job-a-1", "job-a", "local", "failed", day))
    _seed(store, _rec("job-a-2", "job-a", "local", "failed", day))
    _seed(store, _rec("job-a-3", "job-a", "local", "orphaned", day))
    _seed(store, _rec("job-a-4", "job-a", "local", "complete", day))
    history = mods["records_history"]
    runs_dir = tmp_path / "runs"
    assert not list(runs_dir.glob("*.json"))
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    reading = history.store_failure_history(
        runs_dir, job="job-a", venue="local", now_dt=NOW)
    assert reading["runs"] == 4
    assert reading["failed"] == 2 and reading["orphaned"] == 1
    assert reading["history_class"] == "fragile"
    monkeypatch.delenv("VENUE_RUNS_BACKEND")
    control = history.store_failure_history(
        runs_dir, job="job-a", venue="local", now_dt=NOW)
    assert control["runs"] == 0
    assert control["history_class"] == "no-history"


def test_routecheck_reads_the_db_store(tmp_path, monkeypatch):
    mods = _package(tmp_path)
    store = mods["records_store"].Store(tmp_path / "runs.db")
    _seed(store, _rec("r-live", "job-a", "colab", "running",
                      NOW - timedelta(minutes=5),
                      session="s1", observed_at=_iso(NOW)))
    _seed(store, _rec("r-done", "job-a", "colab", "failed",
                      NOW - timedelta(minutes=5),
                      session="s1", observed_at=_iso(NOW)))
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    routecheck = mods["routecheck"]
    now_epoch = NOW.timestamp()
    assert routecheck._live_runs(tmp_path / "runs", now_epoch) == \
        {"s1": ["r-live.json"]}
    assert routecheck._run_terminal(tmp_path / "runs", "r-done")
    assert not routecheck._run_terminal(tmp_path / "runs", "r-live")
    live = routecheck._live_run_records(tmp_path / "runs", now_epoch)
    assert [rec["run_id"] for _session, rec in live] == ["r-live"]


def test_gate_verdicts_read_the_db_store(tmp_path, monkeypatch):
    mods = _package(tmp_path)
    store = mods["records_store"].Store(tmp_path / "runs.db")
    verdicts = mods["gate_verdicts"]
    rec = _rec("r-gate", "job-a", "colab", "complete",
               NOW - timedelta(hours=1))
    stamp = verdicts.stamp_verdict(
        rec, tree_sha="abc123", check_form=["check.py"], check_rc=0)
    assert stamp is not None
    _seed(store, rec)
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    found = verdicts.store_lookup_verdict(
        tree_sha="abc123", check_form=["check.py"])
    assert found is not None and found["check_rc"] == 0
    assert len(verdicts.store_list_verdicts()) == 1


def test_collection_settle_enumerates_the_db_store(
        tmp_path, monkeypatch):
    mods = _package(tmp_path)
    store = mods["records_store"].Store(tmp_path / "runs.db")
    _seed(store, _rec("r-hold", "job-a", "colab", "polling",
                      NOW - timedelta(hours=2),
                      collection_pending="results",
                      collection_since=_iso(NOW - timedelta(hours=2))))
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    records = list(mods["collection_settle"]._store_records())
    assert [rec["run_id"] for rec in records] == ["r-hold"]


def test_entry_dispatch_scans_the_db_seam(tmp_path):
    dispatch = load_module(
        "sq5_entry_dispatch", RUNNER / "entry_dispatch.py")
    rec = {"run_id": "job-x-1", "job": "job-x", "venue": "colab"}
    seams = {
        "load_run_record": lambda run_id: None,
        "iter_records": lambda: [rec],
        "runs": tmp_path,
        "local_jobs": tmp_path / "local-jobs",
        "colab_jobs": tmp_path / "colab-jobs",
    }
    assert dispatch._attach_kind("job-x", seams) == "colab"
    assert dispatch._attach_kind("job-x-1", seams) == "colab"
