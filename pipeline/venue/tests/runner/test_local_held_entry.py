"""The held state's local entry (held-state plan,
step 6): the local dispatch's saturation disposition
and the held record's resume at the local form.

The entry specimens drive bin/venue-run's main over the
local resume suite's stub-foundation form — the claims
seam faked at the module's claims binding with the REAL
claims verdict helpers, the lease and transport faked
at their bindings, the launch captured at the entry's
_launch, the record store a dict, and the held
machinery's own records binding folded onto the same
dict so the composition's saves land where the drive
reads. The venue-state face is a fixture file under a
tmp var dir, its sampled_at computed at test time.
Fictional machine and job throughout; no live venue,
no SSH, no real session is ever touched.

Fresh fires —
1. a fresh fire onto a saturated local target is born
   held (the plan's named specimen): the held print,
   one record in the store standing held with its hold
   block entire and its placement block stamped in the
   unnamed form, and no lease registration or launch
   behind it. Pre-cure the legs refused the fire at
   exit 2 and no record was born.
2. a fresh fire onto a drained target proceeds entire,
   in the standing form (registration, launch, the
   detach print).
3. a fresh fire whose target's saturated file is stale
   proceeds entire — the surface's silence is not a
   verdict, at the local seam as at the fleet's.
4. a pinned fire onto a saturated target holds with
   the pinned placement face: the record carries
   target_pin / pin_resolved and the pinned block the
   placement seam composed, and still nothing registers
   or launches.

Resumes —
5. a caller's own resume of a held record over a
   drained face proceeds with the resume exit stamped
   on the hold, into the standing re-drive.
6. a caller's own resume over a still-saturated face
   re-holds: the reheld face printed, held_count and
   attempts advanced on the record, nothing launched.
   Pre-cure the re-drive launched into the saturated
   venue, carrying no exit stamp and no fire-time
   re-read.
7. a daemon-child admission fire (the driver's
   daemonize-resume combination, routed by the
   manifest's kind to this entry) proceeds with the
   admission exit stamped, and the binding names the
   exit's session.
8. a daemon-child fire carrying the terminal directive
   is served as the close: the entry prints the birth
   leaf's pre-launch failure close and the record
   stands failed, its hold closed terminal-bound.
9. a non-held record's resume over a saturated face
   keeps the legs' refusal, byte-identical: exit 2,
   the saturation line, nothing launched — the refusal
   survives for the resumes the hold does not govern.
"""

import json
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

JOB = "held-entry-job"
RID = "held-entry-job-20261201T080000Z"
TARGET = {"host": "machine.invalid", "user": "agent", "session": "local-fixture"}
MANIFEST = {
    "script": "run.sh",
    "caller": "workhorse",
    "shape": "local",
    "timeout_s": 300,
}


def _state_file(var: Path, state: str, *, stale=False, pids_current=90):
    sampled = datetime.now(timezone.utc) - (timedelta(hours=2) if stale else timedelta())
    (var / "venue-state-machine.json").write_text(json.dumps({
        "venue": "machine",
        "state": state,
        "sampled_at": sampled.isoformat(),
        "pids_current": pids_current,
        "pids_capacity": 100,
        "jobs": [],
    }), encoding="utf-8")


def _held_record(**over) -> dict:
    rec = {
        "run_id": RID,
        "job": JOB,
        "shape": "local",
        "session": "local-fixture",
        "target": "machine",
        "caller": "workhorse",
        "venue": "local",
        "state": "held",
        "started_at": "2026-12-01T08:00:00+00:00",
        "detached_launch": True,
        "timeout_s": 300,
        "placement": {"form": "unnamed", "target": None, "verdict": None,
                      "evidence": "fixture face", "resolved": None, "session": None},
        "hold": {
            "target": "local-fixture",
            "face": "session",
            "state_key": "machine",
            "verdict": "saturated",
            "pids_current": 90,
            "pids_capacity": 100,
            "sampled_at": "2026-12-01T07:59:00+00:00",
            "held_at": "2026-12-01T08:00:00+00:00",
            "held_count": 1,
            "attempts": 0,
            "last_read_at": "2026-12-01T08:00:00+00:00",
            "last_reading": {
                "verdict": "saturated",
                "venue": "machine",
                "pids_current": 90,
                "pids_capacity": 100,
                "sampled_at": "2026-12-01T07:59:00+00:00",
                "memory_current_bytes": None,
                "memory_max_bytes": None,
            },
            "exit": None,
        },
    }
    rec.update(over)
    return rec


def _drive(tmp_path, monkeypatch, capsys, *, argv, record=None, state=None,
           stale=False, env=None, placement=None, route_refusal="skip"):
    mod = load_module("venue_run_held_unit", REPO / "bin" / "venue-run")
    jobs = tmp_path / "jobs"
    job_dir = jobs / JOB
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (job_dir / "run.sh").write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
    var = tmp_path / "var"
    var.mkdir()
    if state is not None:
        _state_file(var, state, stale=stale)
    store: dict = {}
    births: list = []
    launches: list = []
    acquire_calls: list = []
    if record is not None:
        store[record["run_id"]] = json.loads(json.dumps(record))

    def fake_claim(rec):
        births.append(json.loads(json.dumps(rec)))
        store[rec["run_id"]] = json.loads(json.dumps(rec))
        return rec["run_id"]

    def fake_save(rec):
        store[rec["run_id"]] = json.loads(json.dumps(rec))

    def fake_load(run_id):
        rec = store.get(run_id)
        return json.loads(json.dumps(rec)) if rec is not None else None

    def fake_acquire(repo, shape, caller=None, hours=None, **kw):
        acquire_calls.append(kw)
        return {"action": "created",
                "record": {"session": "local-fixture", "target": "machine"}}

    def fake_launch(rec, script, target, uploads=(), redrive=False):
        launches.append({"run_id": rec["run_id"], "redrive": redrive})
        return None

    def fake_mark_terminal(rec, state, error=None, finished_at=None):
        rec["state"] = state
        if error is not None:
            rec["error"] = error
        fake_save(rec)

    real_claims = mod.claims
    monkeypatch.setattr(mod, "JOBS", jobs)
    monkeypatch.setattr(mod.sealed, "load_register", lambda repo: {})
    monkeypatch.setattr(mod.sealed, "entry_for", lambda register, job: None)
    monkeypatch.setattr(mod.lease, "caller_claim_error", lambda repo, flag, env: None)
    monkeypatch.setattr(mod.lease, "resolve_caller", lambda repo, flag, env: "workhorse")
    monkeypatch.setattr(mod.lease, "acquire_local", fake_acquire)
    monkeypatch.setattr(mod, "_record_target", lambda rec: TARGET)
    monkeypatch.setattr(mod.local_venue, "ensure_transport", lambda target: True)
    monkeypatch.setattr(mod.local_venue, "shape_target",
                        lambda repo, shape_id: ({"cores": 4}, "machine", TARGET))
    monkeypatch.setattr(mod.local_venue, "local_targets", lambda repo: {"machine": TARGET})
    monkeypatch.setattr(mod, "save_record", fake_save)
    monkeypatch.setattr(mod, "claim_first_save", fake_claim)
    monkeypatch.setattr(mod, "load_run_record", fake_load)
    monkeypatch.setattr(mod, "mark_terminal", fake_mark_terminal)
    monkeypatch.setattr(mod, "stamp_consumption", lambda rec, text, collector=None: None)
    monkeypatch.setattr(mod, "_launch", fake_launch)
    monkeypatch.setattr(mod, "claims", types.SimpleNamespace(
        adopt=lambda run_id, shape_id: None,
        attach_verdict=real_claims.attach_verdict,
        stamp_takeover=real_claims.stamp_takeover,
        option_like_refusal=real_claims.option_like_refusal,
    ))
    # The held machinery saves and adopts through its own
    # records binding: fold it onto the drive's store, so
    # the composition's acts land where the drive reads.
    monkeypatch.setattr(mod.held.records, "save_record", fake_save)
    monkeypatch.setattr(mod.held.records, "load_run_record", fake_load)
    if placement is not None:
        monkeypatch.setattr(mod, "placement", placement)
    if route_refusal != "skip":
        monkeypatch.setattr(mod.routecheck, "refusal_for", route_refusal)
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(var))
    for key in ("VENUE_RUN_ID", "VENUE_RUN_DAEMON_CHILD", "VENUE_RUN_HELD_EXIT"):
        monkeypatch.delenv(key, raising=False)
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", argv)
    code = mod.main()
    captured = capsys.readouterr()
    return code, captured, store, births, launches, acquire_calls


def _fresh_argv(*extra):
    return ["venue-run", JOB, "--caller", "workhorse", "--detach", *extra]


def _resume_argv():
    return ["venue-run", JOB, "--resume", RID, "--caller", "workhorse", "--detach"]


def test_fresh_fire_onto_saturated_target_is_born_held(tmp_path, monkeypatch, capsys):
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_fresh_argv(), state="saturated")
    assert code == 0
    printed = json.loads(captured.out)
    assert printed["state"] == "held"
    assert printed["run_id"].startswith(JOB + "-")
    assert list(store) == [printed["run_id"]]
    assert births and births[0]["run_id"] == printed["run_id"]
    rec = store[printed["run_id"]]
    assert rec["state"] == "held" and rec["venue"] == "local"
    assert rec["session"] == "local-fixture" and rec["target"] == "machine"
    hold = rec["hold"]
    assert hold["target"] == "local-fixture" and hold["face"] == "session"
    assert hold["state_key"] == "machine" and hold["verdict"] == "saturated"
    assert hold["pids_current"] == 90 and hold["pids_capacity"] == 100
    assert hold["held_count"] == 1 and hold["attempts"] == 0 and hold["exit"] is None
    assert printed["hold"] == hold
    # The placement block, stamped at the local birth in
    # the unnamed form — no leg ran for an unnamed fire.
    assert rec["placement"]["form"] == "unnamed"
    assert rec["placement"]["target"] is None and rec["placement"]["session"] is None
    # The park is the whole act: no lease registration,
    # no transport step, no launch.
    assert acquire_calls == [] and launches == []


def test_fresh_fire_onto_drained_target_proceeds_entire(tmp_path, monkeypatch, capsys):
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_fresh_argv(), state="advancing")
    assert code == 0
    assert len(store) == 1
    rec = next(iter(store.values()))
    assert json.loads(captured.out) == {
        "run_id": rec["run_id"], "state": "running", "session": "local-fixture"}
    assert rec["state"] == "running" and "hold" not in rec
    assert acquire_calls and launches == [{"run_id": rec["run_id"], "redrive": False}]


def test_fresh_fire_with_stale_saturation_file_proceeds(tmp_path, monkeypatch, capsys):
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_fresh_argv(), state="saturated", stale=True)
    assert code == 0
    rec = next(iter(store.values()))
    assert rec["state"] == "running" and "hold" not in rec
    assert acquire_calls and launches


def test_pinned_fire_onto_saturated_target_holds_with_pinned_placement(
        tmp_path, monkeypatch, capsys):
    pinned_block = {"form": "pinned", "target": "local-fixture", "verdict": "OK",
                    "evidence": "fixture face", "resolved": "local-fixture", "session": None}
    placement = types.SimpleNamespace(
        fire_face=lambda session, var_dir=None, runs_dir=None, now_epoch=None: (pinned_block, None),
        record_refusal=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no refusal stands")),
    )
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_fresh_argv("--target", "machine"),
        state="saturated", placement=placement,
        route_refusal=lambda *a, **k: None)
    assert code == 0
    assert json.loads(captured.out)["state"] == "held"
    rec = next(iter(store.values()))
    assert rec["state"] == "held"
    assert rec["target_pin"] == "machine" and rec["pin_resolved"] == "machine"
    assert rec["placement"] == pinned_block
    assert acquire_calls == [] and launches == []


def test_caller_resume_over_drained_face_proceeds_with_resume_exit(
        tmp_path, monkeypatch, capsys):
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_held_record(), state="advancing")
    assert code == 0
    assert json.loads(captured.out) == {"run_id": RID, "state": "running", "session": "local-fixture"}
    assert launches == [{"run_id": RID, "redrive": True}] and births == []
    rec = store[RID]
    assert rec["state"] == "running" and rec["resumed"] is True
    assert rec["hold"]["exit"]["via"] == "resume"


def test_caller_resume_over_saturated_face_reholds(tmp_path, monkeypatch, capsys):
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_held_record(), state="saturated")
    assert code == 0
    printed = json.loads(captured.out)
    assert printed["run_id"] == RID and printed["state"] == "held"
    rec = store[RID]
    assert rec["state"] == "held"
    assert rec["hold"]["held_count"] == 2 and rec["hold"]["attempts"] == 1
    assert rec["hold"]["exit"] is None
    assert launches == [] and acquire_calls == []


def test_daemon_child_admission_proceeds_and_names_exit_session(
        tmp_path, monkeypatch, capsys):
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_held_record(), state="advancing",
        env={"VENUE_RUN_ID": RID, "VENUE_RUN_DAEMON_CHILD": "1"})
    assert code == 0
    assert launches == [{"run_id": RID, "redrive": True}]
    rec = store[RID]
    assert rec["state"] == "running"
    exit_block = rec["hold"]["exit"]
    assert exit_block["via"] == "admission"
    assert exit_block["session"] == "local-fixture"


def test_daemon_child_terminal_directive_is_served_as_the_close(
        tmp_path, monkeypatch, capsys):
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=_held_record(), state="advancing",
        env={"VENUE_RUN_ID": RID, "VENUE_RUN_DAEMON_CHILD": "1",
             "VENUE_RUN_HELD_EXIT": "terminal"})
    assert code == 1
    printed = json.loads(captured.out)
    assert printed["run_id"] == RID and printed["state"] == "failed"
    assert "saturated" in printed["error"]
    rec = store[RID]
    assert rec["state"] == "failed"
    assert rec["hold"]["exit"]["via"] == "terminal-bound"
    assert launches == [] and acquire_calls == []


def test_nonheld_resume_over_saturated_face_keeps_the_refusal(
        tmp_path, monkeypatch, capsys):
    record = _held_record(state="failed")
    del record["hold"], record["placement"]
    code, captured, store, births, launches, acquire_calls = _drive(
        tmp_path, monkeypatch, capsys, argv=_resume_argv(),
        record=record, state="saturated")
    assert code == 2
    assert "saturated" in captured.err
    assert store[RID]["state"] == "failed"
    assert launches == [] and acquire_calls == []
