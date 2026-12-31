import importlib.util
"""The poll face of the held state (held-state plan,
step 5; Decision 4, row 6): verbs.poll_run learns the
state. A held record was never launched — no
launch_session, no remote_out — so before this build
its poll fell through to the not-staged read ("record
predates launch"), and a held shard parent's poll took
the parent derivation over shards it never fired
(row 12). The build adds the held read immediately
after the terminal branch, with the parent branch
guarded on the state: the poll prints the state and
the hold block entire, returns 3 (not terminal), and
settles nothing — the record byte-identical, the
driver's fires the hold's only writers.

Dummy-first, in the stub-foundation form of
test_collector_consumption.py: the runner graph loads
against a stub foundation rooted in a tmp dir, the
records are hand-built in held.compose_hold's shape,
and no live venue is ever touched. Fictional sessions
throughout.
"""

import json
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

PKG = "runner_held_poll_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


START = datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc)
SAMPLED = "2026-12-01T00:00:00+00:00"


class _Lease:
    local_venue = None

    def load_config(self, repo):
        return {"enabled": False}

    def live_sessions(self, colab, repo):
        return None

    def finish_job(self, repo, run_id):
        pass


def _now_factory():
    ticks = [0]

    def _now():
        ticks[0] += 1
        return (START + timedelta(seconds=7 * ticks[0])).isoformat()

    return _now


def load_package(tmp_path):
    """The runner graph under a stub foundation rooted in
    tmp (the test_collector_consumption loader shape):
    the record store, the job trees, and the token all
    land in the tmp tree."""
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    os.environ["VENUE_RUNNER_VAR"] = str(tmp_path / "var")
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = runs
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = _now_factory()
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.colab = None
    foundation.lease = _Lease()
    foundation.TOKEN = tmp_path / "token"
    foundation.TOKEN.write_text("x")
    foundation.JOBS = tmp_path / "colab-jobs"
    foundation.LOCAL_JOBS = tmp_path / "local-jobs"
    foundation.mirror = lambda *a, **k: None
    foundation.json_object_from_output = lambda text: None
    foundation.transfer = None
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    mods = {}
    for name in ("records", "claims", "reader", "pull", "sweep", "verbs", "local_pull"):
        mods[name] = load_module(f"{PKG}.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    return mods


def hold_block(**over):
    """A hold block in held.compose_hold's shape: a
    pinned fire parked post-acquire on a saturated
    session face."""
    block = {
        "target": "violet",
        "face": "session",
        "state_key": "violet",
        "verdict": "saturated",
        "pids_current": 90,
        "pids_capacity": 100,
        "sampled_at": SAMPLED,
        "held_at": "2026-12-01T00:00:00+00:00",
        "held_count": 1,
        "attempts": 0,
        "last_read_at": "2026-12-01T00:00:00+00:00",
        "last_reading": {
            "verdict": "saturated",
            "venue": "violet",
            "pids_current": 90,
            "pids_capacity": 100,
            "sampled_at": SAMPLED,
            "memory_current_bytes": None,
            "memory_max_bytes": None,
        },
        "exit": None,
    }
    block.update(over)
    return block


def held_record(run_id, **over):
    """A held record in the shape the seams leave: born
    of a pinned fire, parked — the session field
    cleared, no launch_session, no remote_out."""
    rec = {
        "run_id": run_id,
        "job": "smoke",
        "venue": "colab",
        "caller": "lane-a",
        "session": None,
        "session_pin": "violet",
        "state": "held",
        "started_at": "2026-12-01T00:00:00+00:00",
        "last_evidence_at": "2026-12-01T00:00:00+00:00",
        "hold": hold_block(),
    }
    rec.update(over)
    return rec


def _store(tmp_path):
    return sys.modules[f"{PKG}.records_store"].Store(tmp_path / "runs.db")


def _read(tmp_path, run_id):
    return _store(tmp_path).read(run_id)


def plant_world(tmp_path, rec, manifest=None):
    jobs = tmp_path / "colab-jobs" / rec["job"]
    jobs.mkdir(parents=True, exist_ok=True)
    (jobs / "job.json").write_text(
        json.dumps(manifest or {"script": "x.py", "timeout_s": 60}))
    _store(tmp_path).append_with_outbox(rec)
    return rec["run_id"]


def test_poll_of_a_held_record_prints_the_hold_face_and_settles_nothing(
        tmp_path, monkeypatch, capsys):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    rid = "held-poll-20261201T000000Z"
    rec = held_record(rid)
    plant_world(tmp_path, rec)
    before = _read(tmp_path, rec["run_id"])
    assert verbs.poll_run(rid) == 3
    face = json.loads(capsys.readouterr().out)
    # The face entire: the state and the hold block,
    # in the held faces' own form — the target, the
    # verdict, the hold's stamps and counters, the
    # last reading, and the exit slot standing open.
    assert face == {"run_id": rid, "state": "held", "hold": rec["hold"]}
    assert face["hold"]["target"] == "violet"
    assert face["hold"]["verdict"] == "saturated"
    assert face["hold"]["held_count"] == 1
    assert face["hold"]["attempts"] == 0
    assert face["hold"]["last_reading"]["verdict"] == "saturated"
    assert face["hold"]["exit"] is None
    # Nothing settles and nothing is stamped: the
    # record stands byte-identical.
    assert _read(tmp_path, rec["run_id"]) == before


def test_poll_of_a_held_record_with_ancient_evidence_reads_held_not_stale(
        tmp_path, monkeypatch, capsys):
    """At any evidence age a held record composes no
    frozen or stalled face: no absence settle, no
    collector_stale read — the held read at every age,
    the record untouched."""
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    rid = "held-poll-ancient-20261201T000000Z"
    rec = held_record(
        rid,
        started_at="2026-11-01T00:00:00+00:00",
        last_evidence_at="2026-11-01T00:00:00+00:00",
    )
    plant_world(tmp_path, rec)
    before = _read(tmp_path, rec["run_id"])
    assert verbs.poll_run(rid) == 3
    face = json.loads(capsys.readouterr().out)
    assert face["state"] == "held"
    assert face["hold"] == rec["hold"]
    assert "error" not in face
    assert "collector_stale" not in face
    assert _read(tmp_path, rec["run_id"]) == before


def test_poll_of_a_held_shard_parent_takes_the_held_read(
        tmp_path, monkeypatch, capsys):
    """Row 12: a held parent has fired no shards and
    derives nothing — its poll takes the held read,
    never the parent derivation (its shard ids stand
    as the seam's unfilled stamp, and no shard records
    stand at all)."""
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    rid = "held-poll-parent-20261201T000000Z"
    rec = held_record(rid, shard_run_ids=[None, None], shard_count=2)
    plant_world(tmp_path, rec)
    before = _read(tmp_path, rec["run_id"])
    assert verbs.poll_run(rid) == 3
    face = json.loads(capsys.readouterr().out)
    assert face == {"run_id": rid, "state": "held", "hold": rec["hold"]}
    assert _read(tmp_path, rec["run_id"]) == before


def test_poll_of_a_running_record_keeps_the_standing_face(
        tmp_path, monkeypatch, capsys):
    """The ordinary path unmoved: a polling record's
    poll prints the standing still-running face — the
    same keys, no hold key — and returns 3."""
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    rid = "held-poll-running-20261201T000000Z"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rec = {
        "run_id": rid,
        "job": "smoke",
        "venue": "colab",
        "caller": "lane-a",
        "session": "sess-1",
        "launch_session": "sess-1",
        "remote_out": "/content/out",
        "state": "polling",
        "started_at": now.isoformat(),
        "last_evidence_at": now.isoformat(),
    }
    plant_world(tmp_path, rec, manifest={"script": "x.py", "timeout_s": 3600})
    monkeypatch.setattr(
        verbs, "write_reader",
        lambda run_id, remote_out, outputs: tmp_path / "reader.py")
    state = {"job_pids": [4242], "heartbeat_tail": [], "checkpoint": {}}
    monkeypatch.setattr(
        verbs, "read_reader", lambda session, reader, timeout: (state, None))
    assert verbs.poll_run(rid) == 3
    face = json.loads(capsys.readouterr().out)
    assert set(face) == {"run_id", "state", "collector_stale", "collector"}
    assert face["run_id"] == rid
    assert face["state"] == "polling"
    assert "hold" not in face
