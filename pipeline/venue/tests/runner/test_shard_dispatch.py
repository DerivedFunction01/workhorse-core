"""Shard-set composition pins (shard-composition build,
steps 2-4): the submission leaf, the parent reading, and
selective re-fire, driven against in-memory record stores
and a scripted fire seam — the fake-venue form.

- Submission claims the parent first (its run id is the
  set's name), fires every shard as a solo dispatch under
  the VENUE_SHARD_* trio, and stamps the claimed run ids
  onto the parent in index order; a shard whose fire
  fails to launch leaves a null slot, its error on the
  parent, and the parent born failed.
- The parent reading polls each live shard through the
  standing single-run poll and derives the set from the
  shard records alone: complete only when every shard is
  complete; a settled failure marks the parent failed
  with "shard k of M failed" naming the first failure.
- Re-fire touches only the incomplete shards — missing,
  failed, orphaned; complete and running shards keep
  their runs — and returns the parent to running with
  its terminal-event stamp cleared, so a set that
  settles again announces afresh.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

from sync.runner import records  # noqa: E402

shard_dispatch = load_module("shard_dispatch_unit", REPO / "sync" / "runner" / "shard_dispatch.py")

from sync.runner import verbs  # noqa: E402

NOW = "2026-11-29T12:00:00+00:00"


class Store:
    """The record machinery over an in-memory store."""

    def __init__(self):
        self.recs = {}

    def claim_first_save(self, rec):
        run_id = rec["run_id"]
        n = 1
        while run_id in self.recs:
            n += 1
            run_id = f"{rec['run_id']}-{n}"
        rec["run_id"] = run_id
        self.recs[run_id] = rec
        return run_id

    def save_record(self, rec):
        self.recs[rec["run_id"]] = rec

    def mark_terminal(self, rec, state, **fields):
        rec.update(state=state, **fields)
        self.recs[rec["run_id"]] = rec

    def stamp_consumption(self, rec, note, collector=None, save=True):
        # The in-memory form of records.stamp_consumption:
        # terminal-only, first stamp wins, the record dict
        # itself is the store so there is nothing to save.
        if rec.get("state") not in records.TERMINAL_STATES:
            return False
        if rec.get("collected_at"):
            return False
        rec["collected_at"] = NOW
        rec["closure_note"] = note
        if collector:
            rec["collector"] = collector
        return True

    def load_run_record(self, run_id):
        return self.recs.get(run_id)


def _seams(store, fires):
    return {
        "fail": lambda msg, code=2: code,
        "jobs_dir": Path("/nonexistent-jobs"),
        "repo": REPO,
        "bin_path": REPO / "bin" / "venue-run",
        "load_manifest": lambda path: {"venue": None},
        "manifest_unreadable": KeyError,
        "save_record": store.save_record,
        "claim_first_save": store.claim_first_save,
        "mark_terminal": store.mark_terminal,
        "load_run_record": store.load_run_record,
        "stamp_parent": records.stamp_parent,
        "is_shard_parent": records.is_shard_parent,
        "terminal_states": records.TERMINAL_STATES,
        "now": lambda: NOW,
        "caller_env": "workhorse",
        "venue_kind": "colab",
        "venue_fragility": records.venue_fragility,
        "failure_history": lambda job, venue: records.failure_history([]),
    }


def _script_fires(monkeypatch, outcomes):
    """Replace the leaf's solo fire with a scripted one:
    outcomes maps shard index -> run id or an error."""
    calls = []

    def fake_fire(job_name, index, count, parent_id, flags, seams):
        calls.append((index, parent_id))
        outcome = outcomes[index]
        if outcome is None:
            return None, f"shard {index}: dispatch failed (exit 1): boom"
        return outcome, None

    monkeypatch.setattr(shard_dispatch, "_fire_shard", fake_fire)
    return calls


def _flags(**over):
    flags = {"shards": "3", "refire": None, "caller": None}
    flags.update(over)
    return flags


def test_submission_stamps_the_parent_and_fires_every_shard(monkeypatch, tmp_path):
    store = Store()
    seams = _seams(store, None)
    seams["jobs_dir"] = tmp_path
    (tmp_path / "gatejob").mkdir()
    (tmp_path / "gatejob" / "job.json").write_text("{}")
    calls = _script_fires(monkeypatch, {0: "gatejob-t0", 1: "gatejob-t1", 2: "gatejob-t2"})
    rc = shard_dispatch.dispatch("gatejob", _flags(), seams)
    assert rc == 0
    assert [index for index, _ in calls] == [0, 1, 2]
    parent = next(r for r in store.recs.values() if records.is_shard_parent(r))
    assert parent["shard_run_ids"] == ["gatejob-t0", "gatejob-t1", "gatejob-t2"]
    assert parent["shard_count"] == 3
    assert parent["state"] == "running"
    assert all(parent_id == parent["run_id"] for _, parent_id in calls)


def test_a_set_of_one_is_a_declared_form(monkeypatch, tmp_path):
    # Granularity is caller pricing, not machinery
    # preference: the leaf imposes no minimum count.
    store = Store()
    seams = _seams(store, None)
    seams["jobs_dir"] = tmp_path
    (tmp_path / "gatejob").mkdir()
    (tmp_path / "gatejob" / "job.json").write_text("{}")
    _script_fires(monkeypatch, {0: "gatejob-t0"})
    rc = shard_dispatch.dispatch("gatejob", _flags(shards="1"), seams)
    assert rc == 0
    parent = next(r for r in store.recs.values() if records.is_shard_parent(r))
    assert parent["shard_run_ids"] == ["gatejob-t0"]
    assert parent["shard_count"] == 1


def test_a_failed_launch_leaves_a_hole_and_a_failed_parent(monkeypatch, tmp_path):
    store = Store()
    seams = _seams(store, None)
    seams["jobs_dir"] = tmp_path
    (tmp_path / "gatejob").mkdir()
    (tmp_path / "gatejob" / "job.json").write_text("{}")
    _script_fires(monkeypatch, {0: "gatejob-t0", 1: None, 2: "gatejob-t2"})
    rc = shard_dispatch.dispatch("gatejob", _flags(), seams)
    assert rc == 1
    parent = next(r for r in store.recs.values() if records.is_shard_parent(r))
    assert parent["shard_run_ids"] == ["gatejob-t0", None, "gatejob-t2"]
    assert parent["state"] == "failed"
    assert "1 of 3 shards failed to launch" in parent["error"]


def test_set_state_derivations():
    done = {"state": "complete"}
    bad = {"state": "failed"}
    live = {"state": "running"}
    assert records.shard_set_state([done, done])["state"] == "complete"
    out = records.shard_set_state([done, bad, done])
    assert out["state"] == "failed" and out["failed_indices"] == [1]
    out = records.shard_set_state([done, live, bad])
    assert out["state"] == "running" and out["running"] == 1
    out = records.shard_set_state([done, None])
    assert out["state"] == "running" and out["missing_indices"] == [1]


def test_fragility_classes_and_the_persistent_refusal(monkeypatch, tmp_path):
    # The trigger is the venue's fragility class: local
    # (standing hosts, no session deadline) is persistent
    # and never takes the form; colab is fragile.
    assert records.venue_fragility("local") == "persistent"
    assert records.venue_fragility("colab") == "fragile"
    assert records.venue_fragility("anything-else") == "persistent"
    store = Store()
    seams = _seams(store, None)
    seams["jobs_dir"] = tmp_path
    (tmp_path / "gatejob").mkdir()
    (tmp_path / "gatejob" / "job.json").write_text("{}")
    seams["venue_kind"] = "local"
    _script_fires(monkeypatch, {0: "gatejob-t0"})
    assert shard_dispatch.dispatch("gatejob", _flags(shards="1"), seams) == 2
    assert store.recs == {}


def _parent_with_shards(store, states):
    run_ids = []
    for i, state in enumerate(states):
        run_id = f"gatejob-t{i}"
        store.recs[run_id] = {
            "run_id": run_id, "job": "gatejob", "venue": "colab",
            "state": state}
        run_ids.append(run_id)
    parent = {"run_id": "gatejob-shardset-t", "job": "gatejob",
              "venue": "colab", "state": "running"}
    records.stamp_parent(parent, run_ids)
    store.recs[parent["run_id"]] = parent
    return parent


def test_parent_derivation_and_settle(monkeypatch):
    # The Colab reading: the derivation over the shard
    # records, settling the parent the first time the
    # set settles — a failure names its first shard.
    store = Store()
    parent = _parent_with_shards(store, ["complete", "failed", "complete"])
    monkeypatch.setattr(verbs, "load_run_record", store.load_run_record)
    monkeypatch.setattr(verbs, "mark_terminal", store.mark_terminal)
    monkeypatch.setattr(verbs, "stamp_consumption", store.stamp_consumption)
    monkeypatch.setattr(verbs, "now", lambda: NOW)
    derived = verbs._parent_derivation(parent)
    assert derived["state"] == "failed" and derived["failed_indices"] == [1]
    verbs._settle_parent(parent, derived)
    assert parent["state"] == "failed"
    assert parent["error"] == "shard 1 of 3 failed"
    assert parent["failed_shards"] == [1]
    assert parent["collected_at"] == NOW
    assert "failed shard indices [1]" in parent["closure_note"]


def test_refire_touches_only_the_incomplete_shards(monkeypatch):
    store = Store()
    parent = _parent_with_shards(store, ["complete", "failed", "running"])
    parent.update(state="failed", error="shard 1 of 3 failed",
                  finished_at=NOW, terminal_event_state="failed")
    seams = _seams(store, None)
    calls = _script_fires(monkeypatch, {1: "gatejob-t1-second"})
    rc = shard_dispatch.refire("gatejob", parent["run_id"], _flags(shards=None), seams)
    assert rc == 0
    assert [index for index, _ in calls] == [1]
    assert parent["shard_run_ids"] == ["gatejob-t0", "gatejob-t1-second", "gatejob-t2"]
    assert parent["state"] == "running"
    assert "terminal_event_state" not in parent
    assert parent["refires"] == 1


def test_refire_of_a_missing_record_and_noop_when_settled(monkeypatch):
    store = Store()
    parent = _parent_with_shards(store, ["complete", "complete"])
    seams = _seams(store, None)
    calls = _script_fires(monkeypatch, {})
    rc = shard_dispatch.refire("gatejob", parent["run_id"], _flags(shards=None), seams)
    assert rc == 0 and calls == []
    # A slot whose record is gone is incomplete: it re-fires.
    del store.recs["gatejob-t1"]
    calls = _script_fires(monkeypatch, {1: "gatejob-t1-second"})
    rc = shard_dispatch.refire("gatejob", parent["run_id"], _flags(shards=None), seams)
    assert rc == 0
    assert [index for index, _ in calls] == [1]


def test_refire_refusals():
    store = Store()
    seams = _seams(store, None)
    assert shard_dispatch.refire("gatejob", "nope", _flags(shards=None), seams) == 2
    store.recs["plain"] = {"run_id": "plain", "job": "gatejob", "state": "complete"}
    assert shard_dispatch.refire("gatejob", "plain", _flags(shards=None), seams) == 2


from datetime import datetime, timedelta, timezone  # noqa: E402

HISTORY_NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def _hist_rec(job, state, days_ago=1, venue="local", session=None):
    return {
        "job": job, "venue": venue, "session": session, "state": state,
        "started_at": (HISTORY_NOW - timedelta(days=days_ago)).isoformat(),
    }


def test_failure_history_derivations():
    # No records in the window: no-history, and an old
    # record does not leak into the window.
    out = records.failure_history([], job="gatejob", venue="local", now_dt=HISTORY_NOW)
    assert out["history_class"] == "no-history"
    out = records.failure_history(
        [_hist_rec("gatejob", "failed", days_ago=30)], job="gatejob", now_dt=HISTORY_NOW)
    assert out["runs"] == 0 and out["history_class"] == "no-history"
    # Repeated drops of the same family price fragile:
    # orphanings are the pure venue signal, failures
    # count beside them; a sibling variant job is the
    # same family.
    recs = [
        _hist_rec("gatejob", "orphaned"),
        _hist_rec("gatejob2", "failed"),
        _hist_rec("gatejob", "complete"),
        _hist_rec("otherjob", "orphaned"),
    ]
    out = records.failure_history(recs, job="gatejob", venue="local", now_dt=HISTORY_NOW)
    assert out["runs"] == 3 and out["orphaned"] == 1 and out["failed"] == 1
    assert out["history_class"] == "fragile"
    # A clean run of completions prices steady; venue
    # scoping excludes the other venue's drops.
    recs = [_hist_rec("gatejob", "complete") for _ in range(3)]
    recs.append(_hist_rec("gatejob", "orphaned", venue="colab"))
    out = records.failure_history(recs, job="gatejob", venue="local", now_dt=HISTORY_NOW)
    assert out["runs"] == 3 and out["history_class"] == "steady"
    assert records.job_family("straggler-gate2") == "straggler-gate"
    assert records.job_family("union-gate") == "union-gate"


def test_a_fragile_history_admits_a_set_on_a_persistent_venue(monkeypatch, tmp_path):
    # Evidence outranks the prior: a persistent-class
    # venue whose family history reads fragile admits
    # the set, and the parent carries the reading.
    store = Store()
    seams = _seams(store, None)
    seams["jobs_dir"] = tmp_path
    (tmp_path / "gatejob").mkdir()
    (tmp_path / "gatejob" / "job.json").write_text("{}")
    seams["venue_kind"] = "local"
    seams["failure_history"] = lambda job, venue: {
        "history_class": "fragile", "runs": 3, "failed": 1, "orphaned": 1}
    _script_fires(monkeypatch, {0: "gatejob-t0", 1: "gatejob-t1"})
    rc = shard_dispatch.dispatch("gatejob", _flags(shards="2"), seams)
    assert rc == 0
    parent = next(r for r in store.recs.values() if records.is_shard_parent(r))
    assert parent["pricing_history"]["history_class"] == "fragile"
