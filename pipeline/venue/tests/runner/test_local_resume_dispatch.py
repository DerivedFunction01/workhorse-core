"""Local --resume and --target (venue parity Batch B1;
census 1.4, 1.6, 5.2): the local entry's re-drive form
and its target pin.

The pins drive bin/venue-run's main over the daemon-adopt
suite's stub-foundation form — the claims seam faked at
the module's claims binding with the REAL claims verdict
helpers (attach_verdict / stamp_takeover /
option_like_refusal are the discipline under test) over a
dict store, the lease and transport faked at their
bindings, the launch captured at the entry's _launch:

Resume —
1. a failed launch-lost record re-drives against the
   same run id: the launch is a re-drive (redrive=True),
   the takeover is stamped (claim_takeover_from names
   the dead daemon driver, the driver stamp moves to the
   resuming process), resumed is stamped, and no fresh
   record is born;
2. a decidable-lost claim takes the same takeover path;
3. a completed record refuses — nothing to resume — and
   nothing is launched or saved;
4. a live-driver record (a confirmed launch still
   running) attaches in claims' own shape, without a
   takeover and without a launch;
5. a starting record whose launch was never confirmed
   takes the footprint pass: a live job is the missed
   confirmation (stamped, attached, never relaunched);
   a readable absence re-drives;
6. an option-like resume id refuses at the preparation.

Pin —
7. an unknown --target refuses before the lease
   registration and before any record birth, naming the
   pin;
8. a --target whose transport does not answer refuses
   the same way, as pin-unavailable;
9. a binding pin reaches the registration as its
   target_id and stamps target_pin / pin_resolved on
   the record;
10. an unpinned launch carries no pin stamps and its
    registration call is the pre-port call, unchanged.
"""

import json
import os
import subprocess
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

JOB = "resume-job"
RID = "resume-job-20261201T080000Z"
TARGET = {"host": "machine.invalid", "user": "agent"}
MANIFEST = {
    "script": "run.sh",
    "caller": "workhorse",
    "shape": "local",
    "timeout_s": 300,
}


def _reaped_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


def _record(**over) -> dict:
    rec = {
        "run_id": RID,
        "job": JOB,
        "shape": "local",
        "session": "local-fixture",
        "target": "machine",
        "caller": "workhorse",
        "venue": "local",
        "state": "failed",
        "started_at": "2026-12-01T08:00:00+00:00",
        "detached_launch": True,
        "timeout_s": 300,
    }
    rec.update(over)
    return rec


class _FakeAdapter:
    """The resume leaf's confirm seam: a scripted
    confirm_launch verdict."""

    def __init__(self, verdict):
        self.verdict = verdict

    def confirm_launch(self, rec, target=None):
        return self.verdict


def _drive(tmp_path, monkeypatch, capsys, *, argv, record=None,
           confirm=None, ssh_out=b"alive\n", targets=None,
           transport=True, acquire_record=None):
    mod = load_module("venue_run_resume_unit", REPO / "bin" / "venue-run")
    jobs = tmp_path / "jobs"
    job_dir = jobs / JOB
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (job_dir / "run.sh").write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
    store: dict = {}
    births: list = []
    saves: list = []
    launches: list = []
    acquire_calls: list = []
    if record is not None:
        store[record["run_id"]] = json.loads(json.dumps(record))

    def fake_claim(rec):
        births.append(json.loads(json.dumps(rec)))
        store[rec["run_id"]] = json.loads(json.dumps(rec))
        return rec["run_id"]

    def fake_save(rec):
        saves.append(json.loads(json.dumps(rec)))
        store[rec["run_id"]] = json.loads(json.dumps(rec))

    def fake_load(run_id):
        rec = store.get(run_id)
        return json.loads(json.dumps(rec)) if rec is not None else None

    def fake_acquire(repo, shape, caller=None, hours=None, **kw):
        acquire_calls.append(kw)
        return {"action": "created",
                "record": acquire_record or {"session": "local-fixture", "target": "machine"}}

    def fake_launch(rec, script, target, uploads=(), redrive=False):
        launches.append({"run_id": rec["run_id"], "redrive": redrive})
        return None

    real_claims = mod.claims
    # The pin's placement leg (routecheck over the sampler's
    # liveness files and the run records) reads fleet state
    # through the entry's var/runs seams: seed the fixture's
    # own state for every target that names a session — a
    # fresh liveness file with no open findings — and point
    # both seams at the fixture tree, so the verdict never
    # reads this machine's live fleet state.
    seeded_sessions = {t["session"] for t in (targets or {}).values()
                       if isinstance(t, dict) and t.get("session")}
    if targets:
        # A target naming no session falls to the entry's
        # default session for the same leg; seed that name
        # too, so no pin test reads the live fleet.
        seeded_sessions.add("local-fixture")
    if seeded_sessions:
        var_dir = tmp_path / "var"
        var_dir.mkdir(parents=True, exist_ok=True)
        for session in seeded_sessions:
            (var_dir / f"liveness-{session}.json").write_text("{}", encoding="utf-8")
        runs_dir = tmp_path / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("VENUE_RUNNER_VAR", str(var_dir))
        monkeypatch.setattr(mod, "RUNS", runs_dir)
    monkeypatch.setattr(mod, "JOBS", jobs)
    monkeypatch.setattr(mod.sealed, "load_register", lambda repo: {})
    monkeypatch.setattr(mod.sealed, "entry_for", lambda register, job: None)
    monkeypatch.setattr(mod.lease, "caller_claim_error", lambda repo, flag, env: None)
    monkeypatch.setattr(mod.lease, "resolve_caller", lambda repo, flag, env: "workhorse")
    monkeypatch.setattr(mod.lease, "acquire_local", fake_acquire)
    monkeypatch.setattr(mod, "_record_target", lambda rec: TARGET)
    monkeypatch.setattr(mod.local_venue, "ensure_transport", lambda target: transport)
    monkeypatch.setattr(mod.local_venue, "shape_target", lambda repo, shape_id: (None, None, None))
    monkeypatch.setattr(mod.local_venue, "local_targets", lambda repo: targets or {})
    monkeypatch.setattr(mod, "save_record", fake_save)
    monkeypatch.setattr(mod, "claim_first_save", fake_claim)
    monkeypatch.setattr(mod, "load_run_record", fake_load)
    monkeypatch.setattr(mod, "_launch", fake_launch)
    monkeypatch.setattr(mod, "claims", types.SimpleNamespace(
        adopt=lambda run_id, shape_id: None,
        attach_verdict=real_claims.attach_verdict,
        stamp_takeover=real_claims.stamp_takeover,
        option_like_refusal=real_claims.option_like_refusal,
    ))
    if confirm is not None:
        monkeypatch.setattr(mod, "local_adapter", types.SimpleNamespace(
            LocalAdapter=lambda repo=None, venue=None: _FakeAdapter(confirm)))
        monkeypatch.setattr(mod, "_ssh", lambda target, remote, input_bytes=None, timeout=90: types.SimpleNamespace(
            returncode=0, stdout=ssh_out, stderr=b""))
    monkeypatch.delenv("VENUE_RUN_ID", raising=False)
    monkeypatch.delenv("VENUE_RUN_DAEMON_CHILD", raising=False)
    monkeypatch.setattr(sys, "argv", argv)
    code = mod.main()
    captured = capsys.readouterr()
    return code, captured, store, births, saves, launches, acquire_calls


def _resume_argv(*extra):
    return ["venue-run", JOB, "--resume", RID, "--caller", "workhorse", "--detach", *extra]


def test_resume_failed_launch_lost_record_redrives_with_takeover(tmp_path, monkeypatch, capsys):
    dead = _reaped_pid()
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_record(launch_lost=True, daemon_child_pid=dead))
    assert code == 0
    assert json.loads(captured.out) == {"run_id": RID, "state": "running", "session": "local-fixture"}
    # The re-drive: the same run id, into its existing run
    # dir (redrive), and no fresh record born beside it.
    assert launches == [{"run_id": RID, "redrive": True}]
    assert births == []
    assert list(store) == [RID]
    rec = store[RID]
    assert rec["state"] == "running"
    assert rec["resumed"] is True and rec["resumed_at"]
    # The takeover: the dead daemon driver is named as the
    # claim taken over from, and the driver stamp now
    # names the resuming process.
    assert rec["claim_takeover_from"] == dead
    assert rec["claim_takeover_at"]
    assert rec["daemon_child_pid"] == os.getpid()


def test_resume_decidable_lost_claim_takes_over_and_redrives(tmp_path, monkeypatch, capsys):
    dead = _reaped_pid()
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_record(state="claiming", claim_by="daemonize-parent",
                       claim_deadline="2026-12-01T08:03:00+00:00",
                       daemon_child_pid=dead))
    assert code == 0
    assert launches == [{"run_id": RID, "redrive": True}]
    assert births == []
    rec = store[RID]
    assert rec["claim_takeover_from"] == dead
    assert rec["daemon_child_pid"] == os.getpid()
    assert rec["state"] == "running"


def test_resume_complete_record_refuses(tmp_path, monkeypatch, capsys):
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_record(state="complete", exit_code=0))
    assert code == 2
    assert "complete" in captured.err
    assert launches == [] and births == [] and saves == []
    assert store[RID]["state"] == "complete"
    assert "resumed" not in store[RID]


def test_resume_live_driver_attaches_without_takeover(tmp_path, monkeypatch, capsys):
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_record(state="running", launch_confirmed_at="2026-12-01T08:01:00+00:00"))
    assert code == 0
    assert json.loads(captured.out) == {
        "run_id": RID, "attached": True, "state": "running",
        "reason": "launch-confirmed", "collect_via": "--poll"}
    assert launches == [] and births == [] and saves == []
    assert "claim_takeover_at" not in store[RID]
    assert "resumed" not in store[RID]


def test_resume_unconfirmed_launch_landed_and_live_attaches(tmp_path, monkeypatch, capsys):
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_record(state="starting"),
        confirm={"verdict": "footprint", "root_pid": 31337},
        ssh_out=b"alive\n")
    assert code == 0
    assert json.loads(captured.out) == {
        "run_id": RID, "attached": True, "state": "running",
        "reason": "launch-confirmed", "collect_via": "--poll"}
    # The missed confirmation is stamped, the pid adopted,
    # and nothing is relaunched over the live job.
    assert launches == []
    rec = store[RID]
    assert rec["launch_confirmed_at"] and rec["root_pid"] == 31337
    assert rec["state"] == "running"


def test_resume_unconfirmed_launch_absent_redrives(tmp_path, monkeypatch, capsys):
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_record(state="starting"),
        confirm={"verdict": "absent", "root_pid": None})
    assert code == 0
    assert launches == [{"run_id": RID, "redrive": True}]
    assert store[RID]["state"] == "running"
    assert store[RID]["resumed"] is True


def test_resume_option_like_id_refuses(tmp_path, monkeypatch, capsys):
    argv = ["venue-run", JOB, "--resume=--detach", "--caller", "workhorse"]
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=argv, record=_record())
    assert code == 2
    assert "option-like" in captured.err
    assert launches == [] and births == []


def test_resume_names_the_runs_own_job(tmp_path, monkeypatch, capsys):
    code, captured, store, births, saves, launches, _acq = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_record(job="some-other-job"))
    assert code == 2
    assert "some-other-job" in captured.err
    assert launches == []


def test_target_pin_unknown_refuses_before_birth(tmp_path, monkeypatch, capsys):
    argv = ["venue-run", JOB, "--target", "ghost", "--caller", "workhorse", "--detach"]
    code, captured, store, births, saves, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=argv,
        targets={"machine-a": {"host": "a.invalid", "user": "agent"}})
    assert code == 2
    assert "ghost" in captured.err
    # Before the lease registration and any record birth.
    assert acquire_calls == [] and births == [] and store == {}


def test_target_pin_unanswering_refuses_before_birth(tmp_path, monkeypatch, capsys):
    argv = ["venue-run", JOB, "--target", "machine-a", "--caller", "workhorse", "--detach"]
    code, captured, store, births, saves, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=argv, transport=False,
        targets={"machine-a": {"host": "a.invalid", "user": "agent"}})
    assert code == 2
    assert "pin-unavailable" in captured.err and "machine-a" in captured.err
    assert acquire_calls == [] and births == [] and store == {}


def test_target_pin_binds_and_stamps(tmp_path, monkeypatch, capsys):
    argv = ["venue-run", JOB, "--target", "machine-a", "--caller", "workhorse", "--detach"]
    code, captured, store, births, saves, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=argv, transport=True,
        targets={"machine-a": {"host": "a.invalid", "user": "agent", "session": "local-a"}},
        acquire_record={"session": "local-a", "target": "machine-a"})
    assert code == 0
    # The registration received the pin as its target_id,
    # and the record carries the pin's face.
    assert acquire_calls == [{"target_id": "machine-a"}]
    assert len(births) == 1
    rec = store[births[0]["run_id"]]
    assert rec["target_pin"] == "machine-a"
    assert rec["pin_resolved"] == "machine-a"
    assert rec["target"] == "machine-a"


def test_unpinned_launch_has_no_pin_stamps(tmp_path, monkeypatch, capsys):
    argv = ["venue-run", JOB, "--caller", "workhorse", "--detach"]
    code, captured, store, births, saves, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=argv)
    assert code == 0
    # The registration call is the pre-port call (no
    # target_id passed), and the birth carries no pin keys.
    assert acquire_calls == [{}]
    assert len(births) == 1
    assert "target_pin" not in births[0]
    assert "pin_resolved" not in births[0]
