"""The operator stop (the per-run stop cure): verbs.stop_run
over both kinds, the adapters' stop_run verdicts, and the
local tree selection the stop act stands on.

Dummy-first, in the stub-foundation form of
test_held_poll.py: the runner graph loads against a stub
foundation rooted in a tmp dir, the stop seams are faked
at the binding the verb itself consults, and no live
venue is ever touched. Fictional sessions and targets
throughout.

The pins:
- a confirmed local stop whose own poll leaves the run
  non-terminal settles through the one stop settle:
  failed/143, the operator_stop provenance (caller,
  reason, form), the consumption stamp, the pull and
  close-out legs ridden.
- an unconfirmed stop returns 3 and the record stands
  byte-identical — a lost read is never a verdict.
- a terminal record serves poll's face (0 complete, 1
  otherwise) and no stop is attempted; a held record
  refuses at 2 — it was never launched.
- a stop whose poll settles the run complete returns 0
  and stamps no operator_stop: the run finished on its
  own face in the same window.
- the Colab form settles through the same settle home
  with the session-stop form.
- select_tree_pids: the cwd match, the root pid, and
  descent from either — nothing else.
- ColabAdapter.stop_run: the lease's stop verdict maps
  to the contract verdict; no session, no stop.
- LocalAdapter.stop_run: the leaf maps the lease core's
  tree verdict; no target, no stop.
"""

import importlib.util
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

# The real env home, loaded by path: the production
# foundation binds env the same way.
def _real_env():
    spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", REPO / "env.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PKG = "runner_stop_verb_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


START = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
STOP_AT = "2026-12-24T05:00:00+00:00"
TARGET = {"host": "fixture.invalid", "user": "agent"}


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
    tmp (the test_held_poll loader shape)."""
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
    foundation.env = _real_env()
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
    mods = {}
    for name in ("records", "claims", "reader", "pull", "sweep", "verbs", "local_pull"):
        mods[name] = load_module(f"{PKG}.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    return mods


def _store(tmp_path):
    return sys.modules[f"{PKG}.records_store"].Store(tmp_path / "runs.db")


def _read(tmp_path, run_id):
    return _store(tmp_path).read(run_id)


def plant(tmp_path, rec):
    _store(tmp_path).append_with_outbox(rec)
    return rec["run_id"]


def local_record(run_id, **over):
    rec = {
        "run_id": run_id,
        "job": "smoke",
        "venue": "local",
        "caller": "lane-a",
        "state": "running",
        "started_at": "2026-12-24T00:00:00+00:00",
        "last_evidence_at": "2026-12-24T00:00:00+00:00",
        "root_pid": 4242,
    }
    rec.update(over)
    return rec


def fake_local_seams(mods, stop_verdict, poll):
    """The attach seams verbs.stop_run's local leg reads,
    bound to the loaded records machinery with the stop
    act and the poll faked; the pull and close-out legs
    record their calls."""
    records = mods["records"]
    calls = {"pulled": [], "closed": []}
    seams = {
        "fail": mods["verbs"]._attach_fail,
        "repo": Path("/fixture-repo"),
        "venue": types.SimpleNamespace(ensure_transport=lambda target: True),
        "runs": None,
        "terminal_states": records.TERMINAL_STATES,
        "load_run_record": records.load_run_record,
        "finalize_local_record": mods["sweep"].finalize_local_record,
        "newest_record_for_job": records.newest_record_for_job,
        "mark_terminal": records.mark_terminal,
        "now": lambda: STOP_AT,
        "is_shard_parent": records.is_shard_parent,
        "shard_set_state": records.shard_set_state,
        "stamp_consumption": records.stamp_consumption,
        "stamp_evidence": records.stamp_evidence,
        "save_record": records.save_record,
        "caller": "lane-test",
        "record_target": lambda rec: dict(TARGET),
        "stop_run_tree": lambda rec, target: dict(stop_verdict),
        "poll": poll,
        "finalize_pull": lambda rec: calls["pulled"].append(rec["run_id"]),
        "close_out": lambda rec: calls["closed"].append(rec["run_id"]),
    }
    return seams, calls


def test_local_stop_settles_failed_143_with_operator_stop(tmp_path, monkeypatch, capsys):
    mods = load_package(tmp_path)
    verbs, records = mods["verbs"], mods["records"]
    rid = "stop-local-20261224T000000Z"
    plant(tmp_path, local_record(rid))
    seams, calls = fake_local_seams(
        mods,
        {"stopped": True, "pids": [4242], "reading": "dead", "detail": "stopped 1 process(es)"},
        lambda rec, target: {"state": "running", "venue_dead": True})
    monkeypatch.setattr(verbs, "_local_attach_seams", lambda: seams)
    assert verbs.stop_run(rid, reason="owner cancel") == 1
    saved = records.load_run_record(rid)
    assert saved["state"] == "failed"
    assert saved["exit_code"] == 143
    assert saved["operator_stop"] == {
        "by": "lane-test", "reason": "owner cancel",
        "at": STOP_AT, "form": "tree-term"}
    # The delivery is the consumption, and the pull and
    # close-out legs rode the settle.
    assert saved.get("collected_at")
    assert "operator stop" in saved["closure_note"]
    assert calls == {"pulled": [rid], "closed": [rid]}
    face = json.loads(capsys.readouterr().out)
    assert face["state"] == "failed" and face["stopped"] is True


def test_local_stop_unconfirmed_returns_3_and_touches_nothing(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    rid = "stop-local-lost-20261224T000000Z"
    plant(tmp_path, local_record(rid))
    before = _read(tmp_path, rid)
    seams, calls = fake_local_seams(
        mods,
        {"stopped": False, "pids": [], "reading": "unknown",
         "detail": "the container's process listing could not be read"},
        lambda rec, target: {"state": "running"})
    monkeypatch.setattr(verbs, "_local_attach_seams", lambda: seams)
    assert verbs.stop_run(rid) == 3
    assert _read(tmp_path, rid) == before
    assert calls == {"pulled": [], "closed": []}


def test_local_stop_terminal_record_serves_the_poll_face(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    seams, _calls = fake_local_seams(
        mods, {"stopped": True, "pids": [], "reading": "exit", "detail": ""},
        lambda rec, target: {"state": "running"})
    monkeypatch.setattr(verbs, "_local_attach_seams", lambda: seams)
    done = "stop-local-done-20261224T000000Z"
    plant(tmp_path, local_record(done, state="complete", exit_code=0))
    assert verbs.stop_run(done) == 0
    failed = "stop-local-failed-20261224T000000Z"
    plant(tmp_path, local_record(failed, state="failed", exit_code=9))
    assert verbs.stop_run(failed) == 1


def test_local_stop_held_record_refuses_at_2(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    rid = "stop-local-held-20261224T000000Z"
    plant(tmp_path, local_record(rid, state="held", hold={"verdict": "saturated"}))
    before = _read(tmp_path, rid)
    seams, _calls = fake_local_seams(
        mods, {"stopped": True, "pids": [], "reading": "exit", "detail": ""},
        lambda rec, target: {"state": "running"})
    monkeypatch.setattr(verbs, "_local_attach_seams", lambda: seams)
    assert verbs.stop_run(rid) == 2
    assert _read(tmp_path, rid) == before


def test_local_stop_poll_settling_complete_returns_0(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs, records = mods["verbs"], mods["records"]
    rid = "stop-local-raced-20261224T000000Z"
    plant(tmp_path, local_record(rid))

    def poll(rec, target):
        # The wrapper wrote its exit file under TERM: the
        # confirmed poll finalizes from it, as the shared
        # finalize does.
        records.mark_terminal(rec, "complete", exit_code=0, finished_at=STOP_AT)
        return {"state": "complete", "exit_code": 0}

    seams, calls = fake_local_seams(
        mods,
        {"stopped": True, "pids": [4242], "reading": "exit", "detail": "stopped 1 process(es)"},
        poll)
    monkeypatch.setattr(verbs, "_local_attach_seams", lambda: seams)
    assert verbs.stop_run(rid) == 0
    saved = records.load_run_record(rid)
    assert saved["state"] == "complete"
    assert "operator_stop" not in saved
    assert calls == {"pulled": [], "closed": []}


class _FakeColabAdapter:
    def __init__(self, verdict):
        self.verdict = verdict
        self.stopped = []

    def stop_run(self, rec, target=None):
        self.stopped.append(rec["run_id"])
        return dict(self.verdict)


def colab_record(run_id, **over):
    rec = {
        "run_id": run_id,
        "job": "smoke",
        "venue": "colab",
        "caller": "lane-a",
        "state": "running",
        "session": "violet-meadow-12",
        "launch_session": "violet-meadow-12",
        "remote_out": "/content/out",
        "started_at": "2026-12-24T00:00:00+00:00",
        "last_evidence_at": "2026-12-24T00:00:00+00:00",
    }
    rec.update(over)
    return rec


def test_colab_stop_settles_through_the_same_settle_home(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs, records = mods["verbs"], mods["records"]
    rid = "stop-colab-20261224T000000Z"
    plant(tmp_path, colab_record(rid))
    adapter = _FakeColabAdapter(
        {"stopped": True, "form": "session-stop", "session": "violet-meadow-12",
         "detail": "session violet-meadow-12: stopped"})
    monkeypatch.setattr(verbs, "_colab_stop_adapter", lambda: adapter)
    monkeypatch.setattr(verbs, "poll_run", lambda run_id: 3)
    assert verbs.stop_run(rid) == 1
    saved = records.load_run_record(rid)
    assert saved["state"] == "failed"
    assert saved["exit_code"] == 143
    assert saved["operator_stop"]["form"] == "session-stop"
    assert saved["operator_stop"]["reason"] == "operator stop"
    assert saved.get("collected_at")


def test_colab_stop_unconfirmed_returns_3_and_touches_nothing(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    rid = "stop-colab-lost-20261224T000000Z"
    plant(tmp_path, colab_record(rid))
    before = _read(tmp_path, rid)
    adapter = _FakeColabAdapter(
        {"stopped": False, "form": "session-stop", "session": "violet-meadow-12",
         "detail": "session violet-meadow-12: stop-failed"})
    monkeypatch.setattr(verbs, "_colab_stop_adapter", lambda: adapter)
    monkeypatch.setattr(verbs, "poll_run", lambda run_id: 3)
    assert verbs.stop_run(rid) == 3
    assert _read(tmp_path, rid) == before


def test_stop_of_no_such_run_returns_2(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    assert mods["verbs"].stop_run("stop-absent-20261224T000000Z") == 2


def test_select_tree_pids_collects_cwd_root_and_descendants():
    run_state = load_module(
        "run_state_stop_unit", REPO / "sync" / "lease" / "lifecycle" / "run_state.py")
    run_dir = "/venue-home/runs/job-20261224T000000Z"
    rows = [
        (100, 1, run_dir),               # the wrapper, cwd in the run dir
        (101, 100, run_dir),             # the payload, same cwd
        (102, 101, "/tmp"),              # a child that moved its cwd out
        (103, 1, "/elsewhere"),          # an unrelated process
        (104, 103, run_dir + "-other"),  # a different run's tree
        (200, 1, "/var"),                # the record's root pid, cwd elsewhere
        (201, 200, "/var/tmp"),          # the root's child
    ]
    assert run_state.select_tree_pids(rows, run_dir, 200) == [100, 101, 102, 200, 201]
    # No root pid: the cwd match and its descendants only.
    assert run_state.select_tree_pids(rows, run_dir, None) == [100, 101, 102]
    # A root pid absent from the listing seeds nothing by
    # its bare number (it may name another process by
    # now); a listed child of it is not the run's either
    # without the root or the cwd to tie it.
    assert run_state.select_tree_pids([(300, 999, "/x")], run_dir, 999) == []
    assert run_state.select_tree_pids([], run_dir, None) == []


class _ColabLease:
    """The lease package's stop leg, programmed per test."""

    def __init__(self, verdict):
        self.verdict = verdict
        self.calls = []

    def stop_session_safe(self, colab, session):
        self.calls.append(session)
        return self.verdict


def _load_colab_adapter(tmp_path, lease):
    pkg = "colab_stop_adapter_unit"
    package = types.ModuleType(pkg)
    package.__path__ = []
    sys.modules[pkg] = package
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = tmp_path
    foundation.colab = lambda *a, **k: None
    foundation.lease = lease
    foundation.transfer = None
    sys.modules[f"{pkg}.foundation"] = foundation
    for name in ("reader", "pull"):
        sys.modules[f"{pkg}.{name}"] = types.ModuleType(f"{pkg}.{name}")
    load_module(f"{pkg}.adapter_contract", REPO / "sync" / "runner" / "adapter_contract.py", register=True)
    return load_module(f"{pkg}.colab_adapter", REPO / "sync" / "runner" / "colab_adapter.py", register=True)


def test_colab_adapter_stop_run_maps_the_lease_verdict(tmp_path):
    lease = _ColabLease("stopped")
    module = _load_colab_adapter(tmp_path, lease)
    adapter = module.ColabAdapter(colab_fn=lambda *a, **k: None, repo=tmp_path, lease_pkg=lease)
    verdict = adapter.stop_run({"run_id": "r1", "launch_session": "violet-meadow-12"})
    assert verdict["stopped"] is True
    assert verdict["form"] == "session-stop"
    assert lease.calls == ["violet-meadow-12"]
    # The record's session is the fallback resolution.
    verdict = adapter.stop_run({"run_id": "r2", "session": "amber-fjord-7"})
    assert verdict["stopped"] is True
    assert lease.calls[-1] == "amber-fjord-7"


def test_colab_adapter_stop_run_failed_and_sessionless(tmp_path):
    lease = _ColabLease("stop-failed")
    module = _load_colab_adapter(tmp_path, lease)
    adapter = module.ColabAdapter(colab_fn=lambda *a, **k: None, repo=tmp_path, lease_pkg=lease)
    verdict = adapter.stop_run({"run_id": "r1", "session": "violet-meadow-12"})
    assert verdict["stopped"] is False
    assert "stop-failed" in verdict["detail"]
    verdict = adapter.stop_run({"run_id": "r2"})
    assert verdict["stopped"] is False
    assert "no session" in verdict["detail"]
    assert lease.calls == ["violet-meadow-12"]


class _StopVenue:
    """The local_venue seam for the adapter leaf: one
    programmed tree verdict, its calls recorded."""

    def __init__(self, verdict):
        self.verdict = verdict
        self.calls = []

    def stop_run_tree(self, repo, rec, target=None):
        self.calls.append((rec["run_id"], target))
        return dict(self.verdict)


def test_local_adapter_stop_run_maps_the_tree_verdict(tmp_path):
    module = load_module(
        "local_adapter_stop_unit", REPO / "sync" / "runner" / "local_adapter.py")
    venue = _StopVenue({"stopped": True, "pids": [4242], "reading": "dead",
                        "detail": "stopped 1 process(es); the run reads dead"})
    adapter = module.LocalAdapter(repo=tmp_path, venue=venue)
    verdict = adapter.stop_run({"run_id": "r1"}, target=dict(TARGET))
    assert verdict["stopped"] is True
    assert verdict["form"] == "tree-term"
    assert verdict["pids"] == [4242]
    assert venue.calls == [("r1", TARGET)]
    # No target resolves: no stop is attempted.
    adapter.resolve_target = lambda rec: None
    verdict = adapter.stop_run({"run_id": "r2"})
    assert verdict["stopped"] is False
    assert len(venue.calls) == 1
