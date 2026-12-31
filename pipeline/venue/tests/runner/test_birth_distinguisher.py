import importlib.util
"""The birth face: a starting record whose claiming
launcher is provably dead settles launch-lost on its
birth stamps alone.

The specimen class: foreground fires killed
after the claim but before any launch stamp landed —
killed by a bounded firing context's cleanup during a
minutes-long pre-acquire stretch — froze at "starting"
carrying no pid, no form, no deadline: indistinguishable
from a machinery freeze, reachable only by the
stale-starting clock's two-hour time proxy behind a venue
session read. The claim now stamps the birth face
(birth_pid / birth_form, records.claim_first_save), and
birth.launch_lost decides the class on pid evidence
alone, at any record age. The negative specimens are the
boundaries: a live launcher is healthy at any age (the
pre-acquire stretch is legitimately minutes long), a
daemonize record is claims' classes' alone, a record
past any launch stamp is the reconciles', a resumed
record is its new incarnation's (the birth pid no longer
names the driver), a shard set's parent is driven by its
set, and a pre-change record carrying no birth stamps is
never decided here. A session stamp decides nothing in
either direction: assignment precedes the launch on
every leg, and the bake-off specimen — a warm session
assigned, the kill landing inside the first upload —
wears one over a dead birth pid and settles here. These
pins drive birth.py against a stub foundation rooted in
a tmp dir, test_claims' loader shape.
"""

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

PKG = "runner_birth_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
STARTED = "2026-12-04T16:23:41+00:00"


def load_birth(runs: Path, var: Path):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STARTED
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module(f"{PKG}.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module(f"{PKG}.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    return load_module(f"{PKG}.birth", REPO / "sync" / "runner" / "birth.py", register=True)


def _dead_pid() -> int:
    p = sp.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _store(runs: Path):
    return sys.modules["runner_birth_unit.records_store"].Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _starting(run_id: str, **over) -> dict:
    rec = {"run_id": run_id, "job": "job", "venue": "colab", "state": "starting",
           "started_at": STARTED, "birth_form": "foreground", "birth_pid": _dead_pid()}
    rec.update(over)
    return rec


def test_launch_lost_decides_on_the_birth_face_alone(tmp_path):
    """The azure2 shape, seconds old: starting, no launch
    stamps, no session, a foreground birth whose pid is
    provably dead. The time proxy cannot fire at this
    age — only the birth face decides it, and it does."""
    birth = load_birth(tmp_path / "runs", tmp_path / "var")
    assert birth.launch_lost(_starting("job-20261204T162341Z"))


def test_launch_lost_negative_specimens(tmp_path):
    """Every boundary of the class, one record each: a
    live birth pid (healthy at any age — including with
    a session stamp, which is assignment, not life); the
    daemonize form (its birth pid is the parent's, dead
    by design — claims' classes govern it); a daemon
    child stamp riding the record; any launch stamp
    landed (launch_at, launch_confirmed_at — the launch
    began, and its truth is the reconciles'); a resumed
    record (the re-drive keeps the dead birth pid while
    a live resume process drives — the birth face no
    longer names the driver, and the stale-starting
    clock, which reads resumed_at, governs the new
    incarnation); a shard set's parent (driven by its
    set, its submitter dead by design); a non-starting
    state; a malformed birth pid (not a dead process, an
    undecidable one); and the pre-change record,
    carrying no birth stamps at all — the time proxy
    remains its only verdict."""
    birth = load_birth(tmp_path / "runs", tmp_path / "var")
    assert not birth.launch_lost(_starting("job-live", birth_pid=os.getpid()))
    assert not birth.launch_lost(_starting("job-live-session", birth_pid=os.getpid(), session="some-session"))
    assert not birth.launch_lost(_starting("job-daemonize", birth_form="daemonize"))
    assert not birth.launch_lost(_starting("job-daemon-child", daemon_child_pid=_dead_pid()))
    assert not birth.launch_lost(_starting("job-launch-at", launch_at=STARTED))
    assert not birth.launch_lost(_starting("job-confirmed", launch_confirmed_at=STARTED))
    assert not birth.launch_lost(_starting("job-resumed", resumed_at=STARTED, session="some-session"))
    assert not birth.launch_lost(_starting("job-shard-parent", shard_run_ids=["job-1", "job-2"]))
    assert not birth.launch_lost(_starting("job-claiming", state="claiming"))
    assert not birth.launch_lost(_starting("job-malformed", birth_pid="424242"))
    pre_change = {"run_id": "job-pre-change", "job": "job", "venue": "colab",
                  "state": "starting", "started_at": STARTED}
    assert not birth.launch_lost(pre_change)


def test_launch_lost_decides_the_bakeoff_shape(tmp_path):
    """The bake-off record's exact shape: starting, a
    warm session already assigned, frozen in the
    uploading phase, no launch stamps, a foreground
    birth whose pid is dead. The session stamp excluded
    this record when the verdict read one — assignment
    is not a launch, and the record settles on its birth
    face alone."""
    birth = load_birth(tmp_path / "runs", tmp_path / "var")
    rec = _starting("run-20261101-0001T211859Z",
                    session="harbor-fable-63-r1000000063", launch_phase="uploading",
                    resumed=False)
    assert birth.launch_lost(rec)


def test_settle_launch_losts_closes_only_the_birth_lost(tmp_path):
    """The standing pass over the store: the birth-lost
    record terminalizes failed / launch-lost naming its
    dead pid and form, classified with the never-ran
    causes; its live-birth and pre-change neighbours in
    the same store stand untouched."""
    runs = tmp_path / "runs"
    birth = load_birth(runs, tmp_path / "var")
    dead = _starting("job-20261204T162341Z")
    _plant(runs, dead)
    _plant(runs, _starting("job-live", birth_pid=os.getpid()))
    _plant(runs, {"run_id": "job-pre-change", "job": "job", "venue": "colab",
                  "state": "starting", "started_at": STARTED})
    findings = birth.settle_launch_losts()
    assert [f["run_id"] for f in findings] == ["job-20261204T162341Z"]
    assert "birth-lost" in findings[0]["action"]
    rec = _read(runs, "job-20261204T162341Z")
    assert rec["state"] == "failed"
    assert rec["launch_lost"] is True
    assert rec["outcome_class"] == "launch"
    assert str(dead["birth_pid"]) in rec["error"]
    assert "foreground" in rec["error"]
    assert _read(runs, "job-live")["state"] == "starting"
    assert _read(runs, "job-pre-change")["state"] == "starting"


def test_settle_launch_losts_closes_the_session_stamped_corpse(tmp_path):
    """The bake-off shape in the store: session-stamped,
    phase uploading, birth pid dead — the pass settles
    it in one pass, while its resumed twin (same dead
    birth pid, a resumed_at the re-drive stamped) stands
    for the stale-starting clock."""
    runs = tmp_path / "runs"
    birth = load_birth(runs, tmp_path / "var")
    _plant(runs, _starting("job-bakeoff", session="harbor-fable-63-r1000000063",
                           launch_phase="uploading"))
    _plant(runs, _starting("job-resumed", resumed_at=STARTED, session="harbor-fable-63-r1000000063"))
    findings = birth.settle_launch_losts()
    assert [f["run_id"] for f in findings] == ["job-bakeoff"]
    assert _read(runs, "job-bakeoff")["state"] == "failed"
    assert _read(runs, "job-bakeoff")["launch_lost"] is True
    assert _read(runs, "job-resumed")["state"] == "starting"
