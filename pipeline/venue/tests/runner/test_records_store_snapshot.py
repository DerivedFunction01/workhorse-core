import importlib.util
"""The store's cured read forms: the share census as
snapshot reads, the streamed query, parity against
the pre-cure Python forms over one fixture store."""

import sys
import types
from datetime import datetime
from pathlib import Path

from module_loader import load_module

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
STARTED = "2026-12-08T11:00:00+00:00"
TERMINAL = ("complete", "failed", "orphaned")
BASE = {"job": "job-a", "caller": "test:lane", "state": "polling",
        "venue": "test-venue", "session": "sess-1",
        "started_at": STARTED}


def _epoch(value):
    """ISO stamp to epoch, else None."""
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


_PKG_SEQ = [0]


def _store(tmp_path):
    """A Store over a scratch database, loaded under
    its own stub package."""
    _PKG_SEQ[0] += 1
    pkg_name = f"store_snap_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg_name)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg_name] = package
    foundation = types.ModuleType(f"{pkg_name}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "runs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    sys.modules[f"{pkg_name}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module(f"{pkg_name}.records_shards",
                RUNNER / "records_shards.py", register=True)
    store_mod = load_module(f"{pkg_name}.records_store",
                            RUNNER / "records_store.py",
                            register=True)
    return store_mod.Store(tmp_path / "runs.db"), store_mod


def _share(workers):
    """One well-formed share stamp."""
    return {"workers": workers, "basis": "state",
            "free_fraction": 1.0}


def _plant(store):
    """The census fixture: binding, state, and stamp
    combinations across two bindings."""
    def put(run_id, **over):
        store.append_with_outbox({**BASE, "run_id": run_id, **over})

    put("r-t1", target="aux-host", session="sess-9",
        share=_share(4))
    put("r-t2", target="aux-host", state="claiming",
        share=_share(2))
    put("r-t3", target="aux-host")
    put("r-t4", target="aux-host", state="held", share=_share(7))
    put("r-t5", target="aux-host", state="complete",
        share=_share(9))
    put("r-s1", share=_share(3))
    put("r-s2", session="sess-2", share=_share(5))
    put("r-x1", target="other-host", share=_share(6))
    put("r-m1", target="aux-host",
        share={"workers": 5, "basis": 123})
    put("r-m2", target="aux-host",
        share={"workers": True, "basis": "state",
               "free_fraction": 1.0})
    put("r-m3", target="aux-host",
        share={"workers": "4", "basis": "state",
               "free_fraction": 1.0})
    put("r-f1", target="aux-host", share=_share(2.5))
    put("r-n1", target="aux-host", share=_share(-3))
    put("r-n2", target="aux-host", share=_share(0))
    put("r-stale", target="aux-host", share=_share(8))
    put("r-stale", target="aux-host",
        share={"workers": 1, "basis": 99})


def _standing_census(store, target=None, session=None,
                     exclude_run_id=None):
    """The pre-cure census: the Python filter over
    iter_all's assembled records."""
    census = {"workers": 0, "stamped": 0, "unstamped": 0,
              "unreadable": 0, "tenants": 0, "claiming": 0}
    for rec in store.iter_all():
        if rec.get("state") in TERMINAL \
                or rec.get("state") == "held":
            continue
        if exclude_run_id is not None \
                and rec.get("run_id") == exclude_run_id:
            continue
        if target is not None and rec.get("target") is not None:
            if rec.get("target") != target:
                continue
        elif session is not None:
            if rec.get("session") != session:
                continue
        elif target is not None:
            continue
        workers = (rec.get("share") or {}).get("workers")
        if isinstance(workers, (int, float)) and workers > 0:
            census["workers"] += int(workers)
            census["stamped"] += 1
        else:
            census["unstamped"] += 1
        census["tenants"] += 1
        if rec.get("state") == "claiming":
            census["claiming"] += 1
    return census


def test_share_census_parity(tmp_path):
    store, _ = _store(tmp_path)
    _plant(store)
    shapes = [{}, {"target": "aux-host"}, {"session": "sess-1"},
              {"target": "aux-host", "session": "sess-1"},
              {"target": "aux-host", "session": "sess-1",
               "exclude_run_id": "r-t1"},
              {"session": "sess-2"}, {"target": "other-host"}]
    for shape in shapes:
        assert store.share_census(**shape) == \
            _standing_census(store, **shape)
    assert store.share_census(
        target="aux-host", session="sess-1") == {
            "workers": 18, "stamped": 7, "unstamped": 4,
            "unreadable": 0, "tenants": 11, "claiming": 1}


def test_share_census_reads_one_snapshot(tmp_path):
    store, store_mod = _store(tmp_path)
    _plant(store)
    before = store.share_census(target="aux-host",
                                session="sess-1")
    writer = store_mod.connect(tmp_path / "runs.db")
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute(
            "UPDATE runs SET share_workers = 99"
            " WHERE run_id = 'r-t1'")
        during = store.share_census(target="aux-host",
                                    session="sess-1")
        writer.execute("COMMIT")
    finally:
        writer.close()
    after = store.share_census(target="aux-host",
                               session="sess-1")
    assert during == before
    assert after["workers"] == before["workers"] - 4 + 99
    assert after == _standing_census(store, "aux-host", "sess-1")


def test_query_readers_match_iter_all(tmp_path):
    store, _ = _store(tmp_path)
    for i in range(60):
        store.append_with_outbox(
            {**BASE, "run_id": f"run-{i:02d}",
             "job": f"job-{i % 2}"})
    everything = list(store.iter_all())
    newest_first = sorted(
        everything,
        key=lambda r: (r.get("started_at") or "", r["run_id"]),
        reverse=True)
    assert store.for_jobs_newest_first(["job-0", "job-1"]) == \
        newest_first
    assert store.runs_on(session="sess-1") == everything
    job0 = [r for r in newest_first if r["job"] == "job-0"]
    assert store.newest_for_job("job-0") == job0[0]


def test_outbox_after_streams_the_whole_tail(tmp_path):
    store, _ = _store(tmp_path)
    for i in range(25):
        store.append_with_outbox(
            {**BASE, "run_id": f"run-{i:02d}"},
            {"kind": "run-terminal", "detail": {"n": i}})
    after = store.outbox_after(0)
    assert [e["detail"]["n"] for e in after] == list(range(25))
    assert [e["seq"] for e in store.outbox_after(20)] == \
        [21, 22, 23, 24, 25]
