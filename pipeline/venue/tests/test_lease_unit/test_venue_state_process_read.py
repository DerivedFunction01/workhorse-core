"""Colab venue-state process read (cure (2)):
sync/lease/lifecycle/venue_state.py's merge of the
kernel-exec process read (sync/runner/colab_sample.py)
"""

import importlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from unit_harness import lease, plant_run, repo  # noqa: F401

venue_state = importlib.import_module("lease.lifecycle.venue_state")
foundation = importlib.import_module("lease.core.foundation")

BASE = datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc)
SESSION = "sess-process-read"


def _iso(dt):
    return dt.isoformat()


def _epoch(dt):
    return int(dt.timestamp())


class _Result:
    def __init__(self, stdout, returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


class _FakeColab:
    """The funnel as a stub: each call pops one canned
    outcome — probe output text, a nonzero result, or an
    """

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append(args)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, _Result):
            return outcome
        return _Result(outcome)


def _probe(run_id, ticks, *, alive=1, progress=None):
    lines = ["HZ 100", f"JOB {run_id} 4242 {alive} {ticks} 2048"]
    if progress is not None:
        lines.append(f"PROGRESS {run_id} {_epoch(progress)}")
    return "\n".join(lines) + "\n"


def _run_record(
    repo,
    run_id,
    *,
    started_at,
    evidence_at,
    state="running",
    remote_out=None,
    launch_confirmed_at=None,
):
    rec = {
        "run_id": run_id,
        "job": "gatejob",
        "caller": "lane-a",
        "state": state,
        "started_at": _iso(started_at),
        "last_evidence_at": _iso(evidence_at),
    }
    if remote_out is not None:
        rec["remote_out"] = remote_out
    if launch_confirmed_at is not None:
        rec["launch_confirmed_at"] = _iso(launch_confirmed_at)
    plant_run(repo, rec)
    return rec


def _lease_rec(run_ids):
    return {"session": SESSION, "venue": "colab", "jobs": list(run_ids)}


def _state(repo, key=SESSION):
    path = foundation.var_dir(Path(repo)) / f"venue-state-{key}.json"
    return json.loads(path.read_text())


def _sample_errors(repo):
    path = foundation.var_dir(Path(repo)) / f"venue-samples-{SESSION}.jsonl"
    lines = path.read_text().strip().splitlines()
    return json.loads(lines[-1])["errors"]


def test_advancing_tree_verdicts_on_real_ticks(repo):
    run_id = "gatejob-20261126T180000Z"
    _run_record(
        repo,
        run_id,
        started_at=BASE - timedelta(hours=2),
        evidence_at=BASE - timedelta(hours=2),
    )
    rec = _lease_rec([run_id])
    colab = _FakeColab([_probe(run_id, 500000), _probe(run_id, 560000)])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    first = _state(repo)
    (job,) = first["jobs"]
    assert job["tree_alive"] is True
    assert job["cpu_s"] == 5000.0
    assert "evidence_s" not in job and "session_live" not in job
    assert job["verdict"] == "stalled"  # first sample: no delta yet
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=600)), colab=colab
    )
    second = _state(repo)
    (job,) = second["jobs"]
    assert job["verdict"] == "advancing"
    assert job["cpu_delta_s"] == 600.0
    assert second["state"] == "advancing"
    assert len(colab.calls) == 2  # one exec per pass
    fleet_job = _state(repo, "colab")["jobs"][0]
    assert fleet_job["tree_alive"] is True
    assert fleet_job["verdict"] == "advancing"


def test_frozen_tree_past_grace_verdicts_wedged(repo):
    run_id = "gatejob-20261126T180000Z"
    _run_record(
        repo,
        run_id,
        started_at=BASE - timedelta(hours=2),
        evidence_at=BASE - timedelta(hours=2),
    )
    rec = _lease_rec([run_id])
    colab = _FakeColab([_probe(run_id, 500000), _probe(run_id, 500000)])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    # The classifier's age anchor is the first sample that
    # saw the run, so the frozen pair is read again past
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=1200)), colab=colab
    )
    state = _state(repo)
    assert state["state"] == "wedged"
    assert state["signal"] == "process"
    (job,) = state["jobs"]
    assert job["verdict"] == "wedged"
    assert job["cpu_delta_s"] == 0.0


def test_failed_read_keeps_the_evidence_face_entire(repo):
    run_id = "gatejob-20261126T180000Z"
    _run_record(
        repo,
        run_id,
        started_at=BASE - timedelta(hours=2),
        evidence_at=BASE - timedelta(minutes=30),
    )
    rec = _lease_rec([run_id])
    colab = _FakeColab([RuntimeError("channel stall"), RuntimeError("channel stall")])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=600)), colab=colab
    )
    state = _state(repo)
    (job,) = state["jobs"]
    assert "tree_alive" not in job and "cpu_s" not in job
    assert job["verdict"] == "evidence-frozen"
    assert state["signal"] == "evidence"
    assert any("process read failed" in e for e in _sample_errors(repo))


def test_no_candidate_takes_no_exec(repo):
    run_id = "gatejob-20261126T195900Z"
    _run_record(
        repo,
        run_id,
        started_at=BASE - timedelta(seconds=60),
        evidence_at=BASE - timedelta(seconds=30),
    )
    rec = _lease_rec([run_id])
    colab = _FakeColab([])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    assert colab.calls == []
    (job,) = _state(repo)["jobs"]
    assert "tree_alive" not in job


def test_two_candidates_take_one_exec(repo):
    ids = ["gatejob-20261126T180000Z", "gatejob-20261126T180100Z"]
    for run_id in ids:
        _run_record(
            repo,
            run_id,
            started_at=BASE - timedelta(hours=2),
            evidence_at=BASE - timedelta(hours=2),
        )
    rec = _lease_rec(ids)
    both = "\n".join(
        ["HZ 100"] + [f"JOB {run_id} 4242 1 500000 2048" for run_id in ids]
    ) + "\n"
    colab = _FakeColab([both])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    assert len(colab.calls) == 1
    jobs = _state(repo)["jobs"]
    assert all(job["tree_alive"] is True for job in jobs)


def test_d2d4_specimen_faces_read_as_measured(repo):
    # Record+read form of the d2d4 determination: the
    # record's evidence froze at launch (its latest
    run_id = "gatejob-20261126T170000Z"
    started = BASE - timedelta(hours=3)
    _run_record(
        repo,
        run_id,
        started_at=started,
        evidence_at=started + timedelta(seconds=120),
        launch_confirmed_at=started + timedelta(seconds=120),
        remote_out=f"gatejob-out-{run_id}",
    )
    rec = _lease_rec([run_id])
    progress = BASE - timedelta(seconds=60)
    colab = _FakeColab(
        [
            _probe(run_id, 800000, progress=progress),
            _probe(run_id, 830000, progress=progress),
        ]
    )
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=600)), colab=colab
    )
    (job,) = _state(repo)["jobs"]
    assert job["verdict"] == "advancing"
    assert job["payload_progress_at"] == _epoch(progress)
    assert "evidence_s" not in job


def test_d2d4_companion_payload_advance_does_not_soften_a_frozen_tree(repo):
    run_id = "gatejob-20261126T170000Z"
    started = BASE - timedelta(hours=3)
    _run_record(
        repo,
        run_id,
        started_at=started,
        evidence_at=started + timedelta(seconds=120),
        launch_confirmed_at=started + timedelta(seconds=120),
        remote_out=f"gatejob-out-{run_id}",
    )
    rec = _lease_rec([run_id])
    progress = BASE - timedelta(seconds=60)
    colab = _FakeColab(
        [
            _probe(run_id, 800000, progress=progress),
            _probe(run_id, 800000, progress=progress),
        ]
    )
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    venue_state.pass_colab(
        repo, [rec], {SESSION: True}, _iso(BASE + timedelta(seconds=1200)), colab=colab
    )
    (job,) = _state(repo)["jobs"]
    assert job["verdict"] == "wedged"
    assert job["payload_progress_at"] == _epoch(progress)


def test_prelaunch_candidate_keeps_its_evidence_face(repo):
    # A run that never launched has no root.pid for the
    # read to report: the read answers with its ERR line
    run_id = "gatejob-20261126T180000Z"
    _run_record(
        repo,
        run_id,
        started_at=BASE - timedelta(hours=2),
        evidence_at=BASE - timedelta(hours=2),
        state="starting",
    )
    rec = _lease_rec([run_id])
    colab = _FakeColab([f"HZ 100\nERR {run_id} root.pid unreadable\n"])
    venue_state.pass_colab(repo, [rec], {SESSION: True}, _iso(BASE), colab=colab)
    assert len(colab.calls) == 1
    (job,) = _state(repo)["jobs"]
    assert "tree_alive" not in job
    assert job["verdict"] == "pre-launch"
