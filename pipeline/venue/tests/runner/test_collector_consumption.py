"""Collector consumption stamps (the collector cure):
a terminal record is consumed when its verdict or its
outputs are delivered to the caller that owns it, and
"""

import importlib.util
import json
import os
import subprocess
import sys
import time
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


PKG = "runner_consumption_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
START = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc)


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
    tmp (the test_local_record_truth loader shape): the
    """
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


def _store(runs: Path):
    mod = sys.modules.get(f"{PKG}.records_store") or \
        sys.modules[f"{PKG2}.records_store"]
    return mod.Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _rec(run_id, **over):
    rec = {
        "run_id": run_id,
        "job": "smoke",
        "venue": "colab",
        "caller": "workhorse",
        "session": "sess-1",
        "state": "polling",
        "started_at": "2026-12-04T00:59:00+00:00",
        "last_evidence_at": "2026-12-04T00:59:00+00:00",
    }
    rec.update(over)
    return rec


# --- the primitive -------------------------------------------------


def test_stamp_consumption_terminal_only_and_first_stamp_wins(tmp_path):
    mods = load_package(tmp_path)
    records = mods["records"]
    runs = tmp_path / "runs"
    live = _rec("consume-live-20261204T010000Z")
    assert records.stamp_consumption(live, "closed: too early") is False
    assert "collected_at" not in live and "closure_note" not in live

    dead = _rec("consume-dead-20261204T010000Z", state="failed", finished_at="2026-12-04T01:00:00+00:00")
    _plant(runs, dead)
    assert records.stamp_consumption(dead, "closed: first delivery", collector="workhorse") is True
    assert dead["collector"] == "workhorse"
    first = (dead["collected_at"], dead["closure_note"])
    assert records.stamp_consumption(dead, "closed: second delivery") is False
    assert (dead["collected_at"], dead["closure_note"]) == first
    # The stamp persisted through the record writer.
    on_disk = _read(runs, dead["run_id"])
    assert on_disk["collected_at"] == first[0] and on_disk["closure_note"] == first[1]


def test_attendance_is_not_consumption_and_mark_terminal_does_not_stamp(tmp_path):
    """The measure's own rule, pinned at the record: a
    collector touch (attendance) sets collector_at only,
    """
    mods = load_package(tmp_path)
    records = mods["records"]
    rec = _rec("consume-attendance-20261204T010000Z", state="failed")
    records.stamp_collector(rec, "collector-sweep")
    assert rec["collector_at"] and "collected_at" not in rec

    rec2 = _rec("consume-settle-20261204T010000Z")
    _plant(tmp_path / "runs", rec2)
    records.mark_terminal(rec2, "failed", error="boom")
    assert rec2["state"] == "failed" and "collected_at" not in rec2


# --- the poll verb ---------------------------------------------------


def _plant_poll_world(tmp_path, rec):
    jobs = tmp_path / "colab-jobs" / rec["job"]
    jobs.mkdir(parents=True, exist_ok=True)
    (jobs / "job.json").write_text(json.dumps({"script": "x.py", "timeout_s": 60}))
    _plant(tmp_path / "runs", rec)


def test_poll_on_terminal_failed_stamps_once(tmp_path, monkeypatch):
    """Lane-03's mechanism, cured: a --poll that reads an
    already-terminal failed record delivers its verdict
    """
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    monkeypatch.setenv("VENUE_CALLER", "workhorse")
    rid = "consume-poll-terminal-20261204T010000Z"
    _plant_poll_world(tmp_path, _rec(rid, state="failed", finished_at="2026-12-04T01:00:00+00:00"))
    assert verbs.poll_run(rid) == 1
    rec = _read(tmp_path / "runs", rid)
    assert rec["collected_at"] and "delivered to the --poll caller (workhorse)" in rec["closure_note"]
    assert verbs.poll_run(rid) == 1
    again = _read(tmp_path / "runs", rid)
    assert (again["collected_at"], again["closure_note"]) == (rec["collected_at"], rec["closure_note"])


def test_poll_finalize_return_stamps_a_payload_exit_1(tmp_path, monkeypatch):
    """A finalize that terminalizes the run (payload exit
    1) returns its verdict through the poll — that return
    """
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    records = mods["records"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    monkeypatch.setenv("VENUE_CALLER", "workhorse")
    rid = "consume-poll-finalize-20261204T010000Z"
    rec = _rec(rid, state="polling", remote_out="/content/out", launch_session="sess-1")
    _plant_poll_world(tmp_path, rec)
    monkeypatch.setattr(verbs, "write_reader", lambda run_id, remote_out, outputs: tmp_path / "reader.py")
    state = {"exit_stamp": {"exit_code": 1}, "heartbeat_tail": [], "checkpoint": {}}
    monkeypatch.setattr(verbs, "read_reader", lambda session, reader, timeout: (state, None))

    def fake_finalize(r, job, session, remote_out, st, usage_before):
        records.mark_terminal(r, "failed", exit_code=1, finished_at="2026-12-04T01:00:30+00:00")
        return 1, {"run_id": r["run_id"], "state": "failed"}

    monkeypatch.setattr(verbs, "finalize_run", fake_finalize)
    assert verbs.poll_run(rid) == 1
    after = _read(tmp_path / "runs", rid)
    assert after["state"] == "failed"
    assert after["collected_at"] and "from finalize delivered to the --poll caller" in after["closure_note"]


# --- the local dispatch failure leg ----------------------------------


def test_local_dispatch_launch_failure_stamps_at_dispatch(tmp_path, monkeypatch, capsys):
    """The failed-launch class (the lane-03 specimens):
    the local dispatch's _launch returns an upload error,
    """
    mod = load_module("venue_run_consumption_unit", REPO / "bin" / "venue-run")
    mods = load_package(tmp_path)
    records = mods["records"]
    jobs = tmp_path / "jobs"
    job_dir = jobs / "rating-job"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps(
        {"script": "run.sh", "caller": "workhorse", "shape": "local", "timeout_s": 300}))
    (job_dir / "run.sh").write_text("#!/usr/bin/env bash\ntrue\n")

    saved = []
    launched = {}

    def fake_launch(rec, script, target, uploads=()):
        launched["rec"] = rec
        return "upload knowns.csv failed: client_loop: send disconnect: Broken pipe"

    def fake_mark_terminal(rec, state, **fields):
        rec.update(state=state, **fields)
        saved.append(json.loads(json.dumps(rec)))

    real_stamp = records.stamp_consumption

    def stamp_no_save(rec, note, **kw):
        return real_stamp(rec, note, save=False, **kw)

    monkeypatch.setattr(mod, "JOBS", jobs)
    monkeypatch.setattr(mod.sealed, "load_register", lambda repo: {})
    monkeypatch.setattr(mod.sealed, "entry_for", lambda register, job: None)
    monkeypatch.setattr(mod.lease, "caller_claim_error", lambda repo, flag, env: None)
    monkeypatch.setattr(mod.lease, "resolve_caller", lambda repo, flag, env: "workhorse")
    monkeypatch.setattr(mod.lease, "acquire_local", lambda repo, shape, caller, hours: {
        "action": "created", "record": {"session": "local-fixture", "target": "machine"}})
    monkeypatch.setattr(mod, "_record_target", lambda rec: {"host": "machine.invalid", "user": "agent"})
    monkeypatch.setattr(mod.local_venue, "ensure_transport", lambda target: True)
    monkeypatch.setattr(mod, "save_record", lambda rec: saved.append(json.loads(json.dumps(rec))))
    monkeypatch.setattr(mod, "claim_first_save", lambda rec: rec["run_id"])
    monkeypatch.setattr(mod, "mark_terminal", fake_mark_terminal)
    monkeypatch.setattr(mod, "stamp_consumption", stamp_no_save)
    monkeypatch.setattr(mod, "_launch", fake_launch)
    monkeypatch.setattr(sys, "argv", ["venue-run", "rating-job", "--caller", "workhorse"])

    assert mod.main() == 1
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "failed" and "upload knowns.csv failed" in out["error"]
    rec = launched["rec"]
    assert rec["state"] == "failed"
    assert rec["collected_at"], "the dispatch never stamped consumption"
    assert "launch failure delivered to caller workhorse at dispatch" in rec["closure_note"]
    assert "no payload ran" in rec["closure_note"]
    assert "launch upload/launch step" in rec["closure_note"]


# --- the local finalize pull legs ------------------------------------


def _stub_local_adapter(tmp_path, mods, behavior):
    """A stub local_adapter submodule: resolve_target
    answers a target, read_file answers per behavior
    """
    name = f"{PKG}.local_adapter"
    stub = types.ModuleType(name)

    class LocalAdapter:
        def __init__(self, *a, **k):
            pass

        def resolve_target(self, rec):
            return {"host": "machine.invalid", "user": "agent"}

        def read_file(self, rec, target, name_):
            if behavior == "ok":
                return {"status": "ok", "data": b"payload-bytes\n"}
            return {"status": "absent"}

    stub.LocalAdapter = LocalAdapter
    sys.modules[name] = stub


def _local_rec(rid, job):
    return {
        "run_id": rid, "job": job, "venue": "local", "caller": "workhorse",
        "session": "local-fixture", "state": "running",
        "started_at": "2026-12-04T00:59:00+00:00",
        "last_evidence_at": "2026-12-04T00:59:00+00:00",
    }


def _plant_local_job(tmp_path, job_name, manifest):
    d = tmp_path / "local-jobs" / job_name
    d.mkdir(parents=True, exist_ok=True)
    (d / "job.json").write_text(json.dumps(manifest))


def test_finalize_local_record_stamps_when_the_pull_lands(tmp_path):
    mods = load_package(tmp_path)
    records = mods["records"]
    _stub_local_adapter(tmp_path, mods, "ok")
    _plant_local_job(tmp_path, "pulljob", {"outputs": ["out.txt"]})
    rid = "consume-local-pull-20261204T010000Z"
    rec = _local_rec(rid, "pulljob")
    _plant(tmp_path / "runs", rec)
    state = records.finalize_local_record(
        rec, {"exit_code": 1, "output_tail": "", "finished_at": "2026-12-04T01:00:00+00:00"})
    assert state == "failed"
    assert rec["collected_at"] and "pulled 1 declared output(s)" in rec["closure_note"]
    assert (tmp_path / "results" / rid / "out.txt").read_bytes() == b"payload-bytes\n"


def test_finalize_local_record_empty_pull_stamps_nothing(tmp_path):
    """The t19b shape: the payload settled, its declared
    output never landed — the record stays visibly
    """
    mods = load_package(tmp_path)
    records = mods["records"]
    _stub_local_adapter(tmp_path, mods, "absent")
    _plant_local_job(tmp_path, "pulljob", {"outputs": ["out.txt"]})
    rid = "consume-local-empty-20261204T010000Z"
    rec = _local_rec(rid, "pulljob")
    _plant(tmp_path / "runs", rec)
    state = records.finalize_local_record(
        rec, {"exit_code": 0, "output_tail": "", "finished_at": "2026-12-04T01:00:00+00:00"})
    assert state == "complete"
    assert rec["missing_outputs"] == ["out.txt"]
    assert "collected_at" not in rec


def test_finalize_local_record_no_declared_outputs_stamps(tmp_path):
    mods = load_package(tmp_path)
    records = mods["records"]
    _stub_local_adapter(tmp_path, mods, "ok")
    _plant_local_job(tmp_path, "nojob", {"script": "run.sh"})
    rid = "consume-local-none-20261204T010000Z"
    rec = _local_rec(rid, "nojob")
    _plant(tmp_path / "runs", rec)
    state = records.finalize_local_record(
        rec, {"exit_code": 0, "output_tail": "", "finished_at": "2026-12-04T01:00:00+00:00"})
    assert state == "complete"
    assert rec["collected_at"] and "declares no outputs" in rec["closure_note"]


# --- the collector backstop ------------------------------------------


def test_backstop_stamps_only_on_record_evidence(tmp_path):
    mods = load_package(tmp_path)
    records = mods["records"]
    runs = tmp_path / "runs"
    pulled = _rec("consume-backstop-pulled-20261204T010000Z", state="failed",
                  pulled=[{"path": "counts.json", "bytes": 3, "sha256": "x", "route": "ssh"}])
    bare = _rec("consume-backstop-bare-20261204T010000Z", state="complete", pulled=False)
    indir = _rec("consume-backstop-indir-20261204T010000Z", state="complete", pulled=[])
    live = _rec("consume-backstop-live-20261204T010000Z", state="polling",
                pulled=[{"path": "a.txt", "bytes": 1}])
    done = _rec("consume-backstop-done-20261204T010000Z", state="complete",
                pulled=[{"path": "b.txt", "bytes": 1}], collected_at="2026-12-04T00:30:00+00:00",
                closure_note="closed earlier, on a lane account")
    for rec in (pulled, bare, indir, live, done):
        _plant(runs, rec)
    rdir = tmp_path / "results" / indir["run_id"]
    rdir.mkdir(parents=True)
    (rdir / "out.txt").write_text("x")

    stamped = records.stamp_terminal_consumption_evidence("collector-sweep")
    assert stamped == [pulled["run_id"]]
    assert "counts.json" in _read(runs, pulled["run_id"])["closure_note"]
    # DB is the sole record form: a results directory's
    # contents are not record evidence; the pulled list is.
    assert "collected_at" not in _read(runs, indir["run_id"]), "results-dir record was stamped on directory evidence"
    assert "collected_at" not in _read(runs, bare["run_id"]), "no-evidence record was blanket-stamped"
    assert "collected_at" not in _read(runs, live["run_id"])
    assert _read(runs, done["run_id"])["closure_note"] == "closed earlier, on a lane account"
    # A second pass is a no-op.
    assert records.stamp_terminal_consumption_evidence("collector-sweep") == []


def test_backstop_stamps_prelaunch_class_records(tmp_path):
    """The launch-class gap: a terminal record whose launch
    never landed pulled nothing and no leg collected it."""
    mods = load_package(tmp_path)
    records = mods["records"]
    runs = tmp_path / "runs"
    launch = _rec("consume-backstop-launch-20261204T010000Z", state="failed",
                  outcome_class="launch",
                  error="record still 'starting' with its birth launcher dead "
                        "and no launch begun: the launcher died after claiming "
                        "the record, before the launch landed")
    blocked = _rec("consume-backstop-blocked-20261204T010000Z", state="orphaned",
                   outcome_class="dispatch-blocked")
    ran = _rec("consume-backstop-ran-20261204T010000Z", state="failed", exit_code=1,
               launch_at="2026-12-04T01:00:00+00:00",
               launch_confirmed_at="2026-12-04T01:00:05+00:00")
    landed = _rec("consume-backstop-landed-20261204T010000Z", state="failed",
                  outcome_class="launch",
                  launch_at="2026-12-04T01:00:00+00:00")
    for rec in (launch, blocked, ran, landed):
        _plant(runs, rec)

    stamped = records.stamp_terminal_consumption_evidence("collector-sweep")
    assert sorted(stamped) == sorted([launch["run_id"], blocked["run_id"]])
    assert "launch-class" in _read(runs, launch["run_id"])["closure_note"]
    assert "dispatch-blocked-class" in _read(runs, blocked["run_id"])["closure_note"]
    assert "collected_at" not in _read(runs, ran["run_id"])
    assert "collected_at" not in _read(runs, landed["run_id"])
    assert records.stamp_terminal_consumption_evidence("collector-sweep") == []


def test_backstop_honors_its_deadline(tmp_path):
    """The backstop is budget-bound: at a deadline already
    spent it stamps nothing and returns empty-handed —
    """
    mods = load_package(tmp_path)
    records = mods["records"]
    runs = tmp_path / "runs"
    pulled = _rec("consume-backstop-deadline-20261204T010000Z", state="complete",
                  pulled=[{"path": "counts.json", "bytes": 3, "sha256": "x", "route": "ssh"}])
    _plant(runs, pulled)
    spent = records.stamp_terminal_consumption_evidence(
        "collector-sweep", deadline=time.monotonic() - 1)
    assert spent == []
    assert "collected_at" not in _read(runs, pulled["run_id"])
    stamped = records.stamp_terminal_consumption_evidence(
        "collector-sweep", deadline=time.monotonic() + 60)
    assert stamped == [pulled["run_id"]]
    assert _read(runs, pulled["run_id"])["collected_at"]


# --- the follow-up formation: execute's sibling pre-launch legs -------
#

PKG2 = "runner_consumption_followup"


class _Lease2(_Lease):
    def _session_shape_args(self, shape):
        return []

    def append_launch_outcome(self, *a, **k):
        pass


def _epoch(value):
    """The foundation's epoch in miniature: a served stamp
    → epoch seconds, else None; a naive stamp reads as UTC."""
    if value is None:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


def _load_execute_followup(tmp_path, script, colab=None, launch_over=None):
    """execute under a stub package in this file's shape,
    with the REAL records leaf and stub launch/manifest/
    """
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    os.environ["VENUE_RUNNER_VAR"] = str(tmp_path / "var")
    package = types.ModuleType(PKG2)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG2] = package
    foundation = types.ModuleType(f"{PKG2}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = runs
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.JOBS = tmp_path / "colab-jobs"
    foundation.LOCAL_JOBS = tmp_path / "local-jobs"
    foundation.env = _real_env()
    foundation.VENUE = "test-venue"
    foundation.now = _now_factory()
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = colab or (lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    foundation.lease = _Lease2()
    foundation.json_object_from_output = lambda text: {}
    foundation.transfer = None
    foundation.mirror = lambda *a, **k: None
    sys.modules[f"{PKG2}.foundation"] = foundation
    records = load_module(f"{PKG2}.records", REPO / "sync" / "runner" / "records.py", register=True)
    launch = {
        "UPLOAD_CHUNK_THRESHOLD_BYTES": 50 * 1024 * 1024,
        "build_launch_stamp": lambda *a: "STAMP",
        "drive_branch_window": lambda *a, **k: None,
        "ensure_run_dir": lambda session, run_id, **k: None,
        "ensure_run_subdirs": lambda session, run_id, subdirs, **k: None,
        "rewrite_upload_args": lambda args, names, run_id: list(args),
        "run_upload_dir": lambda run_id: f"runs/{run_id}",
        "stamp_transport_span": lambda rec: None,
        "upload_one": lambda *a, **k: None,
        "upload_seed_files": lambda session, seed_ctx, run_id, **k: None,
    }
    launch.update(launch_over or {})
    siblings = {
        "launch": launch,
        "manifest_shape": {
            "manifest_entry_path": lambda job, entry, venue_root=None: script,
            "heartbeat_of": lambda job: None,
            "heartbeat_max_age_of": lambda job: None,
            "timeout_s_of": lambda job: 60,
        },
        "pull": {"finalize_run": lambda *a, **k: (0, {"state": "complete"}),
                 "pull_outputs": lambda *a: None,
                 "results_route": lambda rec: "branch" if isinstance(rec.get("results"), dict) and rec["results"].get("route") == "branch" else "pull"},
        "reader": {
            "_absence_grace_s": lambda: 0,
            "_launch_age_s": lambda rec: 0,
            "read_reader": lambda session, reader, timeout: ({"job_pids": [1]}, None),
            "register_poll_failure": lambda *a, **k: "ok",
            "write_reader": lambda run_id, remote_out, outputs: "reader",
        },
        "warnings": {"name_warnings": lambda *a: None},
    }
    for leaf, attrs in siblings.items():
        stub = types.ModuleType(f"{PKG2}.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"{PKG2}.{leaf}"] = stub
    execute_mod = load_module(
        f"{PKG2}.execute", REPO / "sync" / "runner" / "execute.py", register=True)
    return execute_mod, records


def _exec_ctx(rec, **over):
    ctx = {
        "job_name": rec["job"],
        "job": {"script": "run.py", "uploads": [], "outputs": [], "args": [], "timeout_s": 60},
        "run_id": rec["run_id"], "rec": rec, "session": "sess-1", "shape": {},
        "seed_ctx": None, "branch_ctx": None, "transport": {"kind": "branch"},
        "usage_before": "", "extra_args": [], "detach_flag": False, "use_lease": True,
    }
    ctx.update(over)
    return ctx


def _assert_prelaunch_close(tmp_path, rec, leg):
    """The converted leg's close, on the record and on
    disk: terminal through mark_terminal (its outbox
    """
    assert rec["state"] == "failed"
    assert rec["terminal_event_state"] == "failed", "the leg bypassed mark_terminal"
    assert rec["collected_at"], "the leg never stamped consumption"
    assert f"leg: {leg}" in rec["closure_note"]
    assert "no payload ran" in rec["closure_note"]
    assert "delivered to caller workhorse at dispatch" in rec["closure_note"]
    on_disk = _read(tmp_path / "runs", rec["run_id"])
    assert on_disk["collected_at"] == rec["collected_at"]
    assert on_disk["closure_note"] == rec["closure_note"]
    events = _store(tmp_path / "runs").outbox_after(0)
    assert any(
        e["kind"] == "run-terminal" and e["detail"]["run_id"] == rec["run_id"]
        for e in events), "no run-terminal outbox event for the failed launch"


def test_execute_session_create_failure_stamps(tmp_path):
    """The session-create leg (the lease-disabled
    fallback's colab new): a refusal terminalizes through
    """
    script = tmp_path / "run.py"
    script.write_bytes(b"payload")

    def colab(*a, **k):
        if a and a[0] == "new":
            return subprocess.CompletedProcess(a, 1, "", "session boom")
        return subprocess.CompletedProcess(a, 0, "", "")

    execute_mod, _records = _load_execute_followup(tmp_path, script, colab=colab)
    rec = _rec("consume-exec-session-20261204T010000Z", state="starting",
               transport={"bytes_moved": 0})
    _plant(tmp_path / "runs", rec)
    assert execute_mod.execute(_exec_ctx(rec, use_lease=False)) == 1
    assert rec["error"] == "session boom"
    _assert_prelaunch_close(tmp_path, rec, "session create")


def test_execute_run_dir_failure_stamps(tmp_path):
    script = tmp_path / "run.py"
    script.write_bytes(b"payload")
    execute_mod, _records = _load_execute_followup(
        tmp_path, script,
        launch_over={"ensure_run_dir": lambda session, run_id, **k: "mkdir died: channel reset"})
    rec = _rec("consume-exec-rundir-20261204T010000Z", state="starting",
               transport={"bytes_moved": 0})
    _plant(tmp_path / "runs", rec)
    assert execute_mod.execute(_exec_ctx(rec)) == 1
    assert rec["error"] == "mkdir died: channel reset"
    _assert_prelaunch_close(tmp_path, rec, "run dir")


def test_execute_seed_upload_failure_stamps(tmp_path):
    """A seed/branch leg, per the follow-up's charge: the
    seed window's uploads die before any launch — the
    """
    script = tmp_path / "run.py"
    script.write_bytes(b"payload")
    execute_mod, _records = _load_execute_followup(
        tmp_path, script,
        launch_over={"upload_seed_files": lambda session, seed_ctx, run_id, **k: "seed upload died: reset"})
    rec = _rec("consume-exec-seed-20261204T010000Z", state="starting",
               transport={"bytes_moved": 0})
    _plant(tmp_path / "runs", rec)
    seed_ctx = {"bundle_path": tmp_path / "bundle.tar"}
    assert execute_mod.execute(_exec_ctx(rec, seed_ctx=seed_ctx)) == 1
    assert rec["error"] == "seed upload died: reset"
    _assert_prelaunch_close(tmp_path, rec, "seed uploads")


def test_execute_branch_window_failure_stamps(tmp_path):
    script = tmp_path / "run.py"
    script.write_bytes(b"payload")
    execute_mod, _records = _load_execute_followup(
        tmp_path, script,
        launch_over={"drive_branch_window": lambda *a, **k: "branch window died: pin unresolved"})
    rec = _rec("consume-exec-branch-20261204T010000Z", state="starting",
               transport={"bytes_moved": 0})
    _plant(tmp_path / "runs", rec)
    assert execute_mod.execute(_exec_ctx(rec, branch_ctx={"branch": "build/x"})) == 1
    assert rec["error"] == "branch window died: pin unresolved"
    _assert_prelaunch_close(tmp_path, rec, "branch window")


# --- the follow-up formation: the shard-parent settle ------------------
#


def _parent_rec(rid, shard_ids, **over):
    rec = _rec(rid, state="running", shard_run_ids=list(shard_ids),
               shard_count=len(shard_ids))
    rec.update(over)
    return rec


def _plant_parent_world(tmp_path, parent, shards):
    _plant(tmp_path / "runs", parent)
    for shard in shards:
        _plant(tmp_path / "runs", shard)


def test_parent_poll_settle_failed_stamps_once(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    monkeypatch.setenv("VENUE_CALLER", "workhorse")
    pid = "consume-parent-failed-20261204T010000Z"
    sids = [f"{pid}-s{i}" for i in range(3)]
    parent = _parent_rec(pid, sids)
    shards = [
        _rec(sids[0], state="complete", finished_at="2026-12-04T01:00:00+00:00"),
        _rec(sids[1], state="failed", finished_at="2026-12-04T01:00:00+00:00"),
        _rec(sids[2], state="complete", finished_at="2026-12-04T01:00:00+00:00"),
    ]
    _plant_parent_world(tmp_path, parent, shards)
    assert verbs.poll_run(pid) == 1
    after = _read(tmp_path / "runs", pid)
    assert after["state"] == "failed"
    assert after["error"] == "shard 1 of 3 failed"
    assert after["failed_shards"] == [1]
    assert after["terminal_event_state"] == "failed"
    assert after["collected_at"], "the parent settle never stamped consumption"
    note = after["closure_note"]
    assert "shard-set failed" in note and "attach caller (workhorse)" in note
    assert "2 of 3 shards complete" in note and "3 settled" in note
    assert "failed shard indices [1]" in note
    # A second settle poll is a no-op for the stamp: the
    # attach read of the settled parent keeps the first
    assert verbs.poll_run(pid) == 1
    again = _read(tmp_path / "runs", pid)
    assert (again["collected_at"], again["closure_note"]) == (
        after["collected_at"], after["closure_note"])


def test_parent_poll_settle_complete_stamps(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    monkeypatch.setenv("VENUE_CALLER", "workhorse")
    pid = "consume-parent-complete-20261204T010000Z"
    sids = [f"{pid}-s{i}" for i in range(2)]
    parent = _parent_rec(pid, sids)
    shards = [
        _rec(sids[0], state="complete", finished_at="2026-12-04T01:00:00+00:00"),
        _rec(sids[1], state="complete", finished_at="2026-12-04T01:00:00+00:00"),
    ]
    _plant_parent_world(tmp_path, parent, shards)
    assert verbs.poll_run(pid) == 0
    after = _read(tmp_path / "runs", pid)
    assert after["state"] == "complete"
    assert after["collected_at"]
    assert "shard-set complete" in after["closure_note"]
    assert "2 of 2 shards complete" in after["closure_note"]
    assert "failed shard indices []" in after["closure_note"]


def test_parent_poll_running_set_stamps_nothing(tmp_path, monkeypatch):
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    monkeypatch.setattr(verbs, "orphan_sweep", lambda: None)
    monkeypatch.setenv("VENUE_CALLER", "workhorse")
    pid = "consume-parent-running-20261204T010000Z"
    sids = [f"{pid}-s{i}" for i in range(2)]
    parent = _parent_rec(pid, sids)
    shards = [
        _rec(sids[0], state="complete", finished_at="2026-12-04T01:00:00+00:00"),
        _rec(sids[1], state="polling"),
    ]
    _plant_parent_world(tmp_path, parent, shards)
    assert verbs.poll_run(pid) == 3
    after = _read(tmp_path / "runs", pid)
    assert after["state"] == "running"
    assert "collected_at" not in after


def test_parent_wait_binding_settle_stamps(tmp_path, monkeypatch):
    """The wait form's binding (verbs._settle_parent, the
    zero-channel wait cycle's settle) carries the stamp
    """
    mods = load_package(tmp_path)
    verbs = mods["verbs"]
    records = mods["records"]
    monkeypatch.setenv("VENUE_CALLER", "workhorse")
    pid = "consume-parent-wait-20261204T010000Z"
    sids = [f"{pid}-s{i}" for i in range(2)]
    parent = _parent_rec(pid, sids)
    shards = [
        _rec(sids[0], state="complete", finished_at="2026-12-04T01:00:00+00:00"),
        _rec(sids[1], state="failed", finished_at="2026-12-04T01:00:00+00:00"),
    ]
    _plant_parent_world(tmp_path, parent, shards)
    derived = records.shard_set_state(shards)
    assert verbs._settle_parent(parent, derived)["state"] == "failed"
    after = _read(tmp_path / "runs", pid)
    assert after["state"] == "failed"
    assert after["collected_at"]
    assert "failed shard indices [1]" in after["closure_note"]
