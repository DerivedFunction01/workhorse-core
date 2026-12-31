import importlib.util
"""The local timeout reap (the timeout-reap cure): the
standing collector's leg that executes a local run's
declared timeout.

The defect: a local run's declared timeout_s was
executed by nothing — the sweep's reconcile settled a
record from its container's faces, but a run whose tree
stood alive and advancing past its own timeout had no
executioner, and detached runs completed at several
times their timeout_s with no reap and no verdict. The
contract's rule is that a timeout reaps: grace, then
the tree is killed and the reaper issues the verdict
with the last progress counter attached.

Dummy-first, in the stub-foundation form of
test_stop_verb.py: the runner graph loads against a
stub foundation rooted in a tmp dir, the container
reads and the tree stop are faked at the lease seam,
and no live venue is ever touched. Fictional sessions
and targets throughout.

The pins:
- a running local record past timeout_s + the 900s
  grace with no exit face read is reaped in the sweep's
  local pass: its tree is stopped, and the record
  settles failed/143 carrying the timeout_reap
  provenance (the declared timeout, the grace, the
  last progress counter) — never an operator_stop —
  with the consumption stamp naming the reap.
- inside the grace the record stands; with no
  declared timeout it stands however old it is.
- a record whose exit face the reconcile reads settles
  by the poll leg and is never reaped.
- advancing evidence does not spare a run past its
  declared bound — the timeout is the job form's own
  declaration, not the write-off clock.
- an unconfirmed stop settles nothing: the record
  stands for a later pass.
- a shard parent past its bound reaps its standing
  local shards under the parent's declaration; the
  parent itself is left to the derivation.
- a Colab record is never priced by the leg.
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

PKG = "runner_local_timeout_unit"

@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")

START = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
TARGET = {"host": "fixture.invalid", "user": "agent"}
STOPPED = {"stopped": True, "pids": [4242], "reading": "dead",
           "detail": "stopped 1 process(es)"}
RUNNING = {"reading": "running"}


def _ago(seconds):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


class _LeaseFoundation:
    ABSENT_CONFIRM_S = 900

    def clear_absent_stamp(self, repo, session):
        pass

    def absent_since(self, repo, session):
        return None

    def stamp_absent(self, repo, session, since, at):
        pass


class _LocalVenue:
    """The lease core's local_venue seam: scripted
    container readings and one programmed tree-stop
    verdict, its stop calls recorded."""

    def __init__(self, readings, stop_verdict):
        self._readings = readings
        self._stop_verdict = stop_verdict
        self.stop_calls = []

    def read_run_state(self, repo, rec, target=None):
        return dict(self._readings[rec["run_id"]])

    def ensure_transport(self, target):
        return True

    def stop_run_tree(self, repo, rec, target=None):
        self.stop_calls.append(rec["run_id"])
        return dict(self._stop_verdict)

    def venue_target(self, repo, target_id=None):
        return dict(TARGET)

    def shape_target(self, repo, shape_id):
        return None, None, dict(TARGET)


class _Lease:
    foundation = _LeaseFoundation()

    def __init__(self, venue):
        self.local_venue = venue

    def load_config(self, repo):
        return {"enabled": False}

    def live_sessions(self, colab, repo):
        return []

    def finish_job(self, repo, run_id):
        pass


class _Reading:
    def __init__(self, reading):
        self._reading = reading

    def as_dict(self):
        return self._reading


class _FakeAdapter:
    """The sweep's local adapter seam: scripted
    container readings in the reconcile's dict form."""

    def __init__(self, readings):
        self._readings = readings

    def read_run(self, rec, target=None):
        return _Reading(self._readings[rec["run_id"]])


def _now_factory():
    ticks = [0]

    def _now():
        ticks[0] += 1
        return (START + timedelta(seconds=7 * ticks[0])).isoformat()

    return _now


def load_package(tmp_path, readings, stop_verdict):
    """The runner graph under a stub foundation rooted
    in tmp, with the fake venue at the lease seam and
    the sweep's adapter seam patched to scripted
    readings. local_timeout loads (registered) ahead of
    the sweep, so the sweep binds the instance these
    tests patch."""
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    os.environ["VENUE_RUNNER_VAR"] = str(tmp_path / "var")
    venue = _LocalVenue(readings, stop_verdict)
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
    foundation.lease = _Lease(venue)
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
    for name in ("records", "claims", "reader", "pull", "local_attach",
                 "local_timeout", "sweep", "local_pull"):
        mods[name] = load_module(f"{PKG}.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    verbs = types.ModuleType(f"{PKG}.verbs")
    verbs.poll_run = lambda run_id: 3
    sys.modules[f"{PKG}.verbs"] = verbs
    mods["sweep"]._adapter = lambda venue_kind: _FakeAdapter(readings)
    return mods, venue


def plant(tmp_path, rec):
    store = sys.modules[f"{PKG}.records_store"].Store(tmp_path / "runs.db")
    store.append_with_outbox(rec)
    return rec["run_id"]


def local_record(run_id, **over):
    rec = {
        "run_id": run_id,
        "job": "smoke",
        "venue": "local",
        "caller": "lane-a",
        "session": "local-fixture",
        "state": "running",
        "started_at": _ago(3 * 3600),
        "timeout_s": 3600,
        "last_evidence_at": _ago(3 * 3600),
        "launch_confirmed_at": _ago(3 * 3600),
        "root_pid": 4242,
        "progress_units": 45,
    }
    rec.update(over)
    return rec


def saved(mods, run_id):
    return mods["records"].load_run_record(run_id)


def reap_findings(findings, run_id):
    return [f for f in findings
            if f["run_id"] == run_id and "timeout reap" in f["action"]]


def test_reap_settles_past_timeout_with_reaper_provenance(tmp_path):
    rid = "reap-due-20261224T000000Z"
    mods, venue = load_package(tmp_path, {rid: RUNNING}, STOPPED)
    plant(tmp_path, local_record(rid))
    findings, live_ok = mods["sweep"].orphan_sweep()
    assert live_ok
    assert venue.stop_calls == [rid]
    rec = saved(mods, rid)
    assert rec["state"] == "failed"
    assert rec["exit_code"] == 143
    stamp = rec["timeout_reap"]
    assert stamp["timeout_s"] == 3600
    assert stamp["grace_s"] == 900
    assert stamp["progress_units"] == 45
    assert stamp["at"]
    # A machine act never carries an operator's name.
    assert "operator_stop" not in rec
    # The delivery is the consumption, and its note
    # names the timeout reap.
    assert rec.get("collected_at")
    assert "timeout reap" in rec["closure_note"]
    found = reap_findings(findings, rid)
    assert len(found) == 1
    assert "3600" in found[0]["action"] and "(45)" in found[0]["action"]


def test_record_inside_the_grace_stands(tmp_path):
    rid = "reap-grace-20261224T000000Z"
    mods, venue = load_package(tmp_path, {rid: RUNNING}, STOPPED)
    plant(tmp_path, local_record(rid, started_at=_ago(3600 + 899)))
    findings, _live_ok = mods["sweep"].orphan_sweep()
    assert venue.stop_calls == []
    assert reap_findings(findings, rid) == []
    rec = saved(mods, rid)
    assert rec["state"] == "running"
    assert "timeout_reap" not in rec


def test_exit_face_settles_by_the_poll_leg_never_the_reap(tmp_path):
    rid = "reap-exited-20261224T000000Z"
    reading = {"reading": "exit", "exit_code": 0,
               "finished_at": _now_iso(), "output_tail": ""}
    mods, venue = load_package(tmp_path, {rid: reading}, STOPPED)
    plant(tmp_path, local_record(rid))
    findings, _live_ok = mods["sweep"].orphan_sweep()
    assert venue.stop_calls == []
    assert reap_findings(findings, rid) == []
    rec = saved(mods, rid)
    assert rec["state"] == "complete"
    assert rec["exit_code"] == 0
    assert "timeout_reap" not in rec
    assert any("finalized complete" in f["action"] for f in findings
               if f["run_id"] == rid)


def test_record_with_no_declared_timeout_stands(tmp_path):
    rid = "reap-undeclared-20261224T000000Z"
    mods, venue = load_package(tmp_path, {rid: RUNNING}, STOPPED)
    rec = local_record(rid, started_at=_ago(5 * 3600))
    del rec["timeout_s"]
    plant(tmp_path, rec)
    findings, _live_ok = mods["sweep"].orphan_sweep()
    assert venue.stop_calls == []
    assert reap_findings(findings, rid) == []
    after = saved(mods, rid)
    assert after["state"] == "running"
    assert "timeout_reap" not in after


def test_advancing_evidence_is_still_reaped(tmp_path):
    rid = "reap-advancing-20261224T000000Z"
    mods, venue = load_package(tmp_path, {rid: RUNNING}, STOPPED)
    plant(tmp_path, local_record(
        rid, last_evidence_at=_now_iso(), collector_at=_now_iso(),
        progress_units=99))
    findings, _live_ok = mods["sweep"].orphan_sweep()
    assert venue.stop_calls == [rid]
    rec = saved(mods, rid)
    assert rec["state"] == "failed"
    assert rec["timeout_reap"]["progress_units"] == 99
    assert len(reap_findings(findings, rid)) == 1


def test_unconfirmed_stop_settles_nothing(tmp_path):
    rid = "reap-lost-20261224T000000Z"
    verdict = {"stopped": False, "pids": [], "reading": "unknown",
               "detail": "the container's process listing could not be read"}
    mods, venue = load_package(tmp_path, {rid: RUNNING}, verdict)
    plant(tmp_path, local_record(rid))
    findings, _live_ok = mods["sweep"].orphan_sweep()
    assert venue.stop_calls == [rid]
    assert reap_findings(findings, rid) == []
    rec = saved(mods, rid)
    assert rec["state"] == "running"
    assert "timeout_reap" not in rec
    assert not rec.get("collected_at")


def test_parent_reaps_its_standing_shards_and_is_left_to_derivation(tmp_path):
    parent = "reap-parent-20261224T000000Z"
    shard = "reap-shard-20261224T000000Z"
    done = "reap-shard-done-20261224T000000Z"
    mods, venue = load_package(
        tmp_path, {parent: RUNNING, shard: RUNNING}, STOPPED)
    plant(tmp_path, local_record(
        parent, shard_run_ids=[shard, done], shard_count=2, progress_units=7))
    # The shard stands inside its OWN declared timeout:
    # only the parent's bound prices its reap.
    plant(tmp_path, local_record(
        shard, started_at=_ago(600), last_evidence_at=_ago(600),
        launch_confirmed_at=_ago(600), progress_units=11))
    plant(tmp_path, local_record(done, state="complete", exit_code=0))
    findings, _live_ok = mods["sweep"].orphan_sweep()
    assert venue.stop_calls == [shard]
    shard_rec = saved(mods, shard)
    assert shard_rec["state"] == "failed"
    assert shard_rec["exit_code"] == 143
    assert shard_rec["timeout_reap"]["timeout_s"] == 3600
    assert shard_rec["timeout_reap"]["progress_units"] == 11
    found = reap_findings(findings, shard)
    assert len(found) == 1 and parent in found[0]["action"]
    # The parent itself is not settled by the leg: its
    # verdict is the derivation the next poll serves.
    parent_rec = saved(mods, parent)
    assert parent_rec["state"] == "running"
    assert "timeout_reap" not in parent_rec


def test_colab_record_is_never_priced(tmp_path):
    rid = "reap-colab-20261224T000000Z"
    mods, venue = load_package(tmp_path, {}, STOPPED)
    plant(tmp_path, {
        "run_id": rid, "job": "smoke", "venue": "colab", "caller": "lane-a",
        "session": "violet-meadow-12", "launch_session": "violet-meadow-12",
        "remote_out": "/content/out", "state": "running",
        "started_at": _ago(3 * 3600), "timeout_s": 3600,
        "last_evidence_at": _ago(3 * 3600),
    })
    mods["sweep"].orphan_sweep()
    assert venue.stop_calls == []
    rec = saved(mods, rid)
    assert rec["state"] == "running"
    assert "timeout_reap" not in rec


def test_timeout_due_prices_the_bound_and_the_grace(tmp_path):
    mods, _venue = load_package(tmp_path, {}, STOPPED)
    leaf = mods["local_timeout"]
    base = datetime(2026, 12, 24, tzinfo=timezone.utc).timestamp()
    rec = {"timeout_s": 3600, "started_at": datetime.fromtimestamp(base, timezone.utc).isoformat()}
    # At the bound plus the grace exactly: not yet due
    # (the reap fires past it, not at it).
    assert leaf.timeout_due(rec, at_epoch=base + 3600 + 900) is None
    assert leaf.timeout_due(rec, at_epoch=base + 3600 + 901) == 3600
    # No declaration, no price — however old the record.
    assert leaf.timeout_due({"started_at": rec["started_at"]}, at_epoch=base + 10 * 3600) is None
    assert leaf.timeout_due({"timeout_s": 3600}, at_epoch=base + 10 * 3600) is None
    assert leaf.TIMEOUT_GRACE_S == 900


def test_reap_with_no_resolvable_target_stands(tmp_path):
    rid = "reap-notarget-20261224T000000Z"
    mods, _venue = load_package(tmp_path, {rid: RUNNING}, STOPPED)
    plant(tmp_path, local_record(rid))
    before = mods["records"].load_run_record(rid)
    leaf = mods["local_timeout"]
    seams = leaf._attach_seams()
    seams["record_target"] = lambda rec: None
    assert leaf.reap_record(mods["records"].load_run_record(rid), seams=seams) == []
    assert mods["records"].load_run_record(rid) == before
