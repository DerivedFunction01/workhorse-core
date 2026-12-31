import importlib.util
"""Venue-parity settles (census rows 4.5 and 4.4): the
daemon-orphan settle and the stale-running rescue reach
the legs they never reached.

Row 4.5: the daemon-orphan test lived only in the sweep's
census branches, which a local record never reaches (the
sweep routes venue "local" to the local reconcile first,
and the census branch's session gate excludes "local-fixture"
anyway) — and the census itself has no standing driver, so
a claim the collector's cadence never drove sat forever:
the peel4 stub (a daemonize claim mis-stamped venue
"colab", session None, its claim already decidable as
lost) stood "claiming" past its deadline with its child
dead. The cure takes the verdict record-by-record inside
_local_reconcile and rides a closing pass
(claims.settle_daemon_orphans) on the standing collector
beside the never-evidenced one.

Row 4.4: the stale-"running" rescue was the census
branch's alone, gated on remote_out — a field the local
leg never stamps — so a local "running" record whose
launcher died after stamping the state but before
confirming the launch had no reader-pass rescue. The cure
ports the same verdict into the local reconcile over the
adapter's confirm_launch: footprint confirms in place,
readable absence settles launch-lost, an unreadable pass
is never a verdict, and a confirmed record never enters.

Drives sweep.py against a stub foundation rooted in a
tmp dir (test_local_starting_settle's loader shape), with
the adapter patched at the sweep's own _adapter seam.
"""

import json
import os
import subprocess as sp
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

NOW = "2026-12-01T12:00:00+00:00"
PKG = "runner_local_parity_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


PAST = "2000-01-01T00:00:00+00:00"


def _dead_pid() -> int:
    p = sp.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class _LeaseFoundation:
    ABSENT_CONFIRM_S = 900

    def clear_absent_stamp(self, repo, session):
        pass

    def absent_since(self, repo, session):
        return None

    def stamp_absent(self, repo, session, since, at):
        pass


class _LocalVenue:
    def __init__(self, readings):
        self._readings = readings

    def read_run_state(self, repo, rec, target=None):
        return self._readings[rec["run_id"]]


class _Lease:
    foundation = _LeaseFoundation()

    def __init__(self, readings):
        self.local_venue = _LocalVenue(readings)

    def live_sessions(self, colab, repo):
        return []


class _Reading:
    def __init__(self, reading):
        self._reading = reading

    def as_dict(self):
        return self._reading


class _FakeAdapter:
    """The local adapter's two seams the reconcile reads,
    both scripted: confirm_launch (the footprint verdict)
    and read_run (the container reading). Confirm calls
    are counted, so a test can pin that a record outside
    a branch's gate never enters it."""

    def __init__(self, verdict, reading, root_pid=None):
        self._verdict = verdict
        self._reading = reading
        self._root_pid = root_pid
        self.confirm_calls = 0

    def confirm_launch(self, rec, target=None):
        self.confirm_calls += 1
        return {"verdict": self._verdict, "root_pid": self._root_pid}

    def read_run(self, rec, target=None):
        return _Reading(self._reading)


def load_sweep(runs: Path, var: Path, readings):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: NOW
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.colab = None
    foundation.json_object_from_output = _json_object_from_output
    foundation.lease = _Lease(readings)
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module(f"{PKG}.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module(f"{PKG}.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    load_module(f"{PKG}.birth", REPO / "sync" / "runner" / "birth.py", register=True)
    load_module(f"{PKG}.reader", REPO / "sync" / "runner" / "reader.py", register=True)
    sweep = load_module(f"{PKG}.sweep", REPO / "sync" / "runner" / "sweep.py", register=True)
    verbs = types.ModuleType(f"{PKG}.verbs")
    verbs.poll_run = lambda run_id: 3
    sys.modules[f"{PKG}.verbs"] = verbs
    return sweep


def _store(runs: Path):
    return sys.modules["runner_local_parity_unit.records_store"].Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _fresh() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stale() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()


# -- (1) the daemon-orphan settle inside _local_reconcile ---


def test_local_claiming_dead_daemon_past_deadline_settles(tmp_path):
    """A local claiming record whose claim is decidable as
    lost (deadline passed, child pid dead) settles failed /
    launch-lost through the local reconcile — the settle
    the census branches could never give a local record."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261201T071821Z"
    pid = _dead_pid()
    _plant(runs, {"run_id": rid, "job": "job", "venue": "local", "session": "local-fixture",
                  "state": "claiming", "started_at": _fresh(), "claim_by": "daemonize-parent",
                  "claim_deadline": PAST, "daemon_child_pid": pid, "caller": "specimen"})
    fake = _FakeAdapter("unknown", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is not None and finding["run_id"] == rid
    assert "daemon-orphaned" in finding["action"]
    after = _read(runs, rid)
    assert after["state"] == "failed"
    assert after["launch_lost"] is True
    assert f"daemon driver (pid {pid}) dead" in after["error"]
    assert f"--resume {rid}" in after["error"]


def test_local_starting_dead_daemon_settles_before_the_launch_test(tmp_path):
    """A local starting record with a dead daemon pid and
    no launch stamps settles on the daemon verdict alone —
    the stronger verdict, taken first: the record is
    seconds old (the stale-starting clock cannot fire) and
    the footprint pass never runs."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261201T071900Z"
    pid = _dead_pid()
    _plant(runs, {"run_id": rid, "job": "job", "venue": "local", "session": "local-fixture",
                  "state": "starting", "started_at": _fresh(), "last_evidence_at": _fresh(),
                  "daemon_child_pid": pid, "caller": "specimen", "detached_launch": True})
    fake = _FakeAdapter("footprint", {"reading": "running"}, root_pid=4242)
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is not None and "daemon-orphaned" in finding["action"]
    assert fake.confirm_calls == 0
    after = _read(runs, rid)
    assert after["state"] == "failed"
    assert after["launch_lost"] is True
    assert f"daemon driver (pid {pid}) dead" in after["error"]


def test_local_claiming_live_daemon_never_settles(tmp_path):
    """The negative half: the deadline has passed but the
    daemon child is alive — a slow claim is not a dead one,
    and the reconcile leaves the record exactly as it stood,
    governed by the ordinary reading handling."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261201T072000Z"
    _plant(runs, {"run_id": rid, "job": "job", "venue": "local", "session": "local-fixture",
                  "state": "claiming", "started_at": _fresh(), "claim_by": "daemonize-parent",
                  "claim_deadline": PAST, "daemon_child_pid": os.getpid(), "caller": "specimen"})
    fake = _FakeAdapter("unknown", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is None
    after = _read(runs, rid)
    assert after["state"] == "claiming"
    assert "launch_lost" not in after


# -- (2) the daemon-orphan pass on the collector ride -------


def test_collector_ride_settles_the_peel4_stub_shape(tmp_path):
    """The peel4 stub's exact shape: a claiming record that
    is NOT detached_launch, venue "colab", session None —
    outside the collector's candidate set and outside the
    never-evidenced pass's states — settles on the
    collector ride's daemon-orphan pass, because its claim
    is already decidable as lost. A live claim in the same
    pass stands untouched."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid_stub = "job-20261201T071821Z"
    rid_live = "job-20261201T072100Z"
    _plant(runs, {"run_id": rid_stub, "job": "job", "venue": "colab", "session": None,
                  "state": "claiming", "started_at": _fresh(), "claim_by": "daemonize-parent",
                  "claim_deadline": PAST, "daemon_child_pid": _dead_pid(), "caller": "specimen"})
    _plant(runs, {"run_id": rid_live, "job": "job", "venue": "colab", "session": None,
                  "state": "claiming", "started_at": _fresh(), "claim_by": "daemonize-parent",
                  "claim_deadline": PAST, "daemon_child_pid": os.getpid(), "caller": "specimen"})
    summary = sweep.collect_stale_detached()
    assert summary["terminaled_daemon_orphaned"] == [rid_stub]
    stub = _read(runs, rid_stub)
    assert stub["state"] == "failed"
    assert stub["launch_lost"] is True
    live = _read(runs, rid_live)
    assert live["state"] == "claiming"
    assert "launch_lost" not in live


# -- (2b) the birth-lost pass on the collector ride --------

def test_collector_ride_settles_a_birth_lost_record(tmp_path):
    """The azure2 shape on the collector ride: a foreground
    fire's record, seconds old, no launch stamps, no
    session, its birth pid provably dead — outside the
    collector's candidate set (not detached_launch) and
    below every time proxy — settles on the ride's
    birth-lost pass from its birth face alone, under the
    summary's own key. Its live-birth twin in the same
    pass stands untouched: a launcher still inside its
    pre-acquire stretch is healthy exactly as long as it
    lives."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid_dead = "job-20261204T162341Z"
    rid_live = "job-20261204T162500Z"
    _plant(runs, {"run_id": rid_dead, "job": "job", "venue": "colab",
                  "state": "starting", "started_at": _fresh(),
                  "birth_form": "foreground", "birth_pid": _dead_pid(), "caller": "specimen"})
    _plant(runs, {"run_id": rid_live, "job": "job", "venue": "colab",
                  "state": "starting", "started_at": _fresh(),
                  "birth_form": "foreground", "birth_pid": os.getpid(), "caller": "specimen"})
    summary = sweep.collect_stale_detached()
    assert summary["terminaled_birth_lost"] == [rid_dead]
    dead = _read(runs, rid_dead)
    assert dead["state"] == "failed"
    assert dead["launch_lost"] is True
    live = _read(runs, rid_live)
    assert live["state"] == "starting"
    assert "launch_lost" not in live


# -- (3) the stale-running rescue in _local_reconcile -------


def _running_rec(run_id: str, started_at: str, **over) -> dict:
    rec = {"run_id": run_id, "job": "job", "venue": "local", "session": "local-fixture",
           "state": "running", "started_at": started_at, "last_evidence_at": started_at,
           "timeout_s": 18000, "caller": "specimen", "detached_launch": True}
    rec.update(over)
    return rec


def test_stale_running_footprint_rescues_in_place(tmp_path):
    """A running local record with no launch confirmation,
    stale on both clocks, whose container pass reads a
    footprint: the launch is confirmed in place (the pid
    adopted), and the same pass's reading handling then
    governs the record — here a running reading freshens
    its evidence."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261201T100000Z"
    _plant(runs, _running_rec(rid, _stale()))
    fake = _FakeAdapter("footprint", {"reading": "running"}, root_pid=4242)
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is None
    assert fake.confirm_calls == 1
    after = _read(runs, rid)
    assert after["state"] == "running"
    assert after["launch_confirmed_at"] == NOW
    assert after["root_pid"] == 4242
    assert after["last_evidence_at"] == NOW
    assert "launch_lost" not in after


def test_stale_running_absent_settles_launch_lost(tmp_path):
    """The proven no-launch: the container pass reads a
    readable absence, so the stale-running write-off
    proceeds in the census branch's form — failed,
    launch-lost, the error naming the read."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261201T100100Z"
    _plant(runs, _running_rec(rid, _stale()))
    fake = _FakeAdapter("absent", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is not None and finding["run_id"] == rid
    assert "launch-lost" in finding["action"]
    assert fake.confirm_calls == 1
    after = _read(runs, rid)
    assert after["state"] == "failed"
    assert after["launch_lost"] is True
    assert "record still 'running'" in after["error"]
    assert "no job footprint" in after["error"]
    assert f"--resume {rid}" in after["error"]


def test_stale_running_unknown_pass_leaves_the_record(tmp_path):
    """An unreadable container pass is never a verdict: the
    record stands at "running", unconfirmed and unwritten
    off, and the ordinary reading handling freshens it for
    a later pass to decide."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261201T100200Z"
    _plant(runs, _running_rec(rid, _stale()))
    fake = _FakeAdapter("unknown", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is None
    assert fake.confirm_calls == 1
    after = _read(runs, rid)
    assert after["state"] == "running"
    assert "launch_confirmed_at" not in after
    assert "launch_lost" not in after
    assert after["last_evidence_at"] == NOW


def test_running_confirmed_or_young_never_enters_the_test(tmp_path):
    """The branch's gates: a running record WITH a launch
    confirmation never takes the pass, however stale; and
    a young unconfirmed record is inside both clocks, so
    its launcher is still confirming — the confirm seam is
    never called for either."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid_confirmed = "job-local-20261201T100300Z"
    rid_young = "job-local-20261201T100400Z"
    _plant(runs, _running_rec(rid_confirmed, _stale(), launch_confirmed_at=_stale()))
    _plant(runs, _running_rec(rid_young, _fresh()))
    fake = _FakeAdapter("absent", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    assert sweep._local_reconcile(_read(runs, rid_confirmed)) is None
    assert sweep._local_reconcile(_read(runs, rid_young)) is None
    assert fake.confirm_calls == 0
    confirmed = _read(runs, rid_confirmed)
    assert confirmed["state"] == "running" and "launch_lost" not in confirmed
    young = _read(runs, rid_young)
    assert young["state"] == "running" and "launch_lost" not in young
