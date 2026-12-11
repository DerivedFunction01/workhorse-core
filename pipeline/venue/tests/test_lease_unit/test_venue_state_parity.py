"""Colab venue-state parity (sync/lease/lifecycle/venue_state.py):
the reap pass's classification of Colab sessions from its
existing reads, into the local mechanism's state-file shape.

The pins drive pass_colab over a fixture repo: a lease
record whose live-jobs projection is backed by run records
on disk, the session snapshot's verdict passed in as the
live map — no Colab traffic, exactly the reap pass's own
inputs. The verdicts must be the classifier's own, in the
evidence vocabulary this leg's quantity supports:
evidence advancing across two passes is evidence-advancing,
evidence frozen at any age is evidence-frozen and never
wedged, no live jobs is idle, an absent session's jobs are
gone. The fleet aggregate lands
at the "colab" key the dispatch entry reads. A session
whose lease record has left the store terminalizes gone
in place, and a file already gone is not rewritten.
"""

import importlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from unit_harness import lease, repo  # noqa: F401

venue_state = importlib.import_module("lease.lifecycle.venue_state")
foundation = importlib.import_module("lease.core.foundation")

BASE = datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc)
SESSION = "sess-parity"


def _iso(dt):
    return dt.isoformat()


def _run_record(repo, run_id, *, evidence_at, started_at=None):
    runs = Path(repo) / "results" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    rec = {
        "run_id": run_id,
        "job": "gatejob",
        "caller": "lane-a",
        "state": "running",
        "started_at": _iso(started_at or (BASE - timedelta(hours=1))),
        "last_evidence_at": _iso(evidence_at),
    }
    (runs / f"{run_id}.json").write_text(json.dumps(rec))
    return rec


def _lease_rec(run_ids):
    return {"session": SESSION, "venue": "colab", "jobs": list(run_ids)}


def _state(repo, key):
    path = foundation.var_dir(Path(repo)) / f"venue-state-{key}.json"
    return json.loads(path.read_text())


def test_advancing_evidence_verdicts_evidence_advancing(repo):
    run_id = "gatejob-20261126T190000Z"
    _run_record(repo, run_id, evidence_at=BASE - timedelta(seconds=60))
    rec = _lease_rec([run_id])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE))
    first = _state(repo, SESSION)
    assert first["venue"] == SESSION
    assert first["state"] == "advancing"
    assert first["jobs"][0]["verdict"] == "stalled"  # first sample: no delta yet
    _run_record(repo, run_id, evidence_at=BASE + timedelta(seconds=540))
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=600))
    )
    second = _state(repo, SESSION)
    assert second["state"] == "advancing"
    job = second["jobs"][0]
    assert job["verdict"] == "evidence-advancing"
    assert job["evidence_delta_s"] == 600.0
    assert job["caller"] == "lane-a"
    fleet = _state(repo, "colab")
    assert fleet["venue"] == "colab" and fleet["state"] == "advancing"
    assert fleet["pids_current"] == 1


def test_evidence_s_is_the_span_and_no_cpu_face_stands(repo):
    # The diagnosis's arithmetic, pinned in record form: a
    # record whose evidence stamps froze at launch (started
    # BASE-1h, latest evidence BASE-60s) composes the exact
    # span — 3540 seconds, never the epoch — under the
    # evidence name, and no cpu face stands on the leg.
    run_id = "gatejob-20261126T190000Z"
    _run_record(repo, run_id, evidence_at=BASE - timedelta(seconds=60))
    rec = _lease_rec([run_id])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE))
    job = _state(repo, SESSION)["jobs"][0]
    assert job["evidence_s"] == 3540.0
    assert "cpu_s" not in job and "cpu_delta_s" not in job
    assert "tree_alive" not in job
    assert job["session_live"] is True
    assert job["record_standing"] is True


def test_frozen_evidence_verdicts_evidence_frozen_at_any_age(repo):
    run_id = "gatejob-20261126T190000Z"
    _run_record(repo, run_id, evidence_at=BASE - timedelta(seconds=60))
    rec = _lease_rec([run_id])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE))
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=700))
    )
    state = _state(repo, SESSION)
    assert state["state"] == "evidence-frozen"
    assert state["jobs"][0]["verdict"] == "evidence-frozen"
    assert state["jobs"][0]["evidence_delta_s"] == 0.0
    # Hours past the grace the reading is the same: a
    # frozen evidence clock never escalates to wedged.
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(hours=5))
    )
    state = _state(repo, SESSION)
    assert state["state"] == "evidence-frozen"
    assert state["jobs"][0]["verdict"] == "evidence-frozen"


def test_heartbeat_stamp_advances_the_evidence_counter(repo):
    # The actuator's heartbeat proof is evidence of the
    # same standing as the evidence clock: a run whose
    # last_evidence_at stands frozen while its heartbeat_at
    # advances across two passes verdicts evidence-advancing,
    # not evidence-frozen — the sleeping-by-design job's case.
    run_id = "gatejob-20261126T190000Z"
    _run_record(repo, run_id, evidence_at=BASE - timedelta(seconds=60))
    rec = _lease_rec([run_id])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE))
    record = _run_record(repo, run_id, evidence_at=BASE - timedelta(seconds=60))
    record["heartbeat_at"] = _iso(BASE + timedelta(seconds=540))
    runs = Path(repo) / "results" / "runs"
    (runs / f"{run_id}.json").write_text(json.dumps(record))
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=600))
    )
    state = _state(repo, SESSION)
    assert state["state"] == "advancing"
    job = state["jobs"][0]
    assert job["verdict"] == "evidence-advancing"
    assert job["evidence_delta_s"] == 600.0


def test_no_live_jobs_verdicts_idle(repo):
    rec = _lease_rec([])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE))
    state = _state(repo, SESSION)
    assert state["state"] == "idle"
    assert state["jobs"] == []
    assert state["pids_current"] == 0
    assert state["pids_capacity"] is None


def test_absent_session_trees_are_gone(repo):
    run_id = "gatejob-20261126T190000Z"
    _run_record(repo, run_id, evidence_at=BASE - timedelta(seconds=60))
    rec = _lease_rec([run_id])
    venue_state.pass_colab(repo, [rec], {SESSION: False}, _iso(BASE))
    state = _state(repo, SESSION)
    assert state["state"] == "idle"
    assert state["jobs"][0]["session_live"] is False
    assert "tree_alive" not in state["jobs"][0]
    assert state["jobs"][0]["verdict"] == "gone"


def _write_state_file(repo, session, state):
    var_dir = foundation.var_dir(Path(repo))
    var_dir.mkdir(parents=True, exist_ok=True)
    (var_dir / f"venue-state-{session}.json").write_text(
        json.dumps(state))


def test_gone_terminal_carries_the_memory_face(repo):
    # The gone state is written in the state file's exact
    # schema: the previous file's memory readings carry
    # into it beside pids_capacity, so the face a session
    # died on stays readable in its terminal state.
    _write_state_file(repo, "sess-phantom", {
        "venue": "sess-phantom",
        "state": "wedged",
        "sampled_at": _iso(BASE - timedelta(hours=1)),
        "pids_current": 3,
        "pids_capacity": None,
        "memory_current_bytes": 1_500_000_000,
        "memory_max_bytes": 16_000_000_000,
        "jobs": [{
            "run_id": "gatejob-20261126T180000Z",
            "caller": "lane-a",
            "root_pid": None,
            "tree_alive": True,
            "cpu_s": 12.0,
            "cpu_delta_s": 0.0,
            "rss_bytes": 900_000_000,
            "verdict": "wedged",
        }],
    })
    rec = _lease_rec([])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE))
    phantom = _state(repo, "sess-phantom")
    assert phantom["state"] == "gone"
    assert phantom["memory_current_bytes"] == 1_500_000_000
    assert phantom["memory_max_bytes"] == 16_000_000_000
    assert phantom["jobs"][0]["rss_bytes"] == 900_000_000


def test_recordless_session_terminalizes_gone(repo):
    _write_state_file(repo, "sess-phantom", {
        "venue": "sess-phantom",
        "state": "wedged",
        "sampled_at": _iso(BASE - timedelta(hours=1)),
        "pids_current": 3,
        "pids_capacity": None,
        "jobs": [{
            "run_id": "gatejob-20261126T180000Z",
            "caller": "lane-a",
            "root_pid": None,
            "tree_alive": True,
            "cpu_s": 12.0,
            "cpu_delta_s": 0.0,
            "verdict": "wedged",
        }],
    })
    rec = _lease_rec([])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE))
    phantom = _state(repo, "sess-phantom")
    assert phantom["state"] == "gone"
    assert phantom["sampled_at"] == _iso(BASE)
    assert phantom["pids_current"] == 0
    assert phantom["jobs"][0]["tree_alive"] is False
    assert phantom["jobs"][0]["verdict"] == "gone"
    assert phantom["jobs"][0]["cpu_s"] == 12.0
    # The recorded session classified normally in the same pass.
    assert _state(repo, SESSION)["state"] == "idle"
    # A file already gone is not rewritten by a later pass.
    venue_state.pass_colab(
        repo, [rec], {SESSION: True},
        _iso(BASE + timedelta(seconds=600)))
    assert _state(repo, "sess-phantom")["sampled_at"] == _iso(BASE)
