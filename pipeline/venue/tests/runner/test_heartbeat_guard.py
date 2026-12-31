import importlib.util
"""The heartbeat guard (lane-02 wedge-reap cure): a job
whose design sleeps — minutes of ~zero CPU riding out a
rate-limit wall — declares a heartbeat file it rewrites
on its own cadence, and the venue-state actuator reads
that file's freshness in-session before it kills a tree
the classifier verdicted wedged.

Pins: the manifest readers and their preflight shape
verdicts; the reap driver's decision over a fabricated
session root (a fresh heartbeat holds the reap and
signals nothing, a stale or undeclared one lets the reap
proceed); and the pass's held-heartbeat bookkeeping (the
record's heartbeat_at / last_evidence_at stamp from the
payload's own reading, no terminal mark). Dummy-first,
as the kill path rules: the pass is driven over fake
seams, and the driver runs against a scratch root whose
process table holds nothing of the run's.

The local leg carries the same pins in its own form: the
SSH reap payload's decision over a fabricated venue home
(the root pid names no real process, so the match is
empty and the verdict's shape is the pin), the actuate
entry's declaration supply and held bookkeeping over
fake seams, and the local launch's record stamp (the
declaration the entry later reads, driven through
bin/venue-run's main over the union suite's stub
harness).
"""

import json
import os
import subprocess
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

SESSION = "sess-1"
RUN_ID = "job-20261129T120000Z"
NOW = datetime.now(timezone.utc).timestamp()
SAMPLED_AT = datetime.fromtimestamp(NOW - 30, timezone.utc).isoformat()


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def load_manifest_shape():
    return load_module(
        "manifest_shape_hb_unit", REPO / "sync" / "runner" / "manifest_shape.py", register=True
    )


def load_colab_actuate(tmp_path):
    package = types.ModuleType("runner_hb_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_hb_unit"] = package
    foundation = types.ModuleType("runner_hb_unit.foundation")
    foundation.REPO = tmp_path
    foundation.colab = lambda *a, **k: (_ for _ in ()).throw(AssertionError("live colab"))
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, text: Path(path).write_text(text)
    foundation.now = lambda: "2026-11-29T12:00:00+00:00"
    sys.modules["runner_hb_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    records = types.ModuleType("runner_hb_unit.records")
    records.TERMINAL_STATES = ("complete", "failed", "orphaned")
    records.load_run_record = lambda run_id: None
    records.mark_terminal = lambda rec, state, **fields: rec.update(state=state, **fields)
    records.save_record = lambda rec: None
    sys.modules["runner_hb_unit.records"] = records
    launch = types.ModuleType("runner_hb_unit.launch")
    launch.REAP_SELECT_SOURCE = (
        "def _reap_select(procs, scope_dirs, own_pid, group_pid):\n    return [], []\n"
    )
    sys.modules["runner_hb_unit.launch"] = launch
    load_module("runner_hb_unit.venue_actuate", REPO / "sync" / "runner" / "venue_actuate.py", register=True)
    return load_module("runner_hb_unit.colab_actuate", REPO / "sync" / "runner" / "colab_actuate.py", register=True)


# --- the manifest contract ---


def test_heartbeat_readers():
    ms = load_manifest_shape()
    job = {"heartbeat": "efts-heartbeat.json", "heartbeat_max_age_s": 900}
    assert ms.heartbeat_of(job) == "efts-heartbeat.json"
    assert ms.heartbeat_max_age_of(job) == 900
    assert ms.heartbeat_of({}) is None
    assert ms.heartbeat_max_age_of({}) is None
    assert ms.heartbeat_max_age_of({"heartbeat_max_age_s": True}) is None
    assert ms.heartbeat_max_age_of({"heartbeat_max_age_s": 0}) is None


def test_heartbeat_shape_verdicts():
    ms = load_manifest_shape()
    assert ms.manifest_shape_error({"heartbeat": "efts-heartbeat.json"}) is None
    assert ms.manifest_shape_error({"heartbeat": "sub/efts-heartbeat.json"}) is not None
    assert ms.manifest_shape_error({"heartbeat": ".."}) is not None
    assert ms.manifest_shape_error({"heartbeat": ""}) is not None
    assert ms.manifest_shape_error({"heartbeat": 7}) is not None
    assert ms.manifest_shape_error({"heartbeat_max_age_s": -5}) is not None
    assert ms.manifest_shape_error({"heartbeat_max_age_s": True}) is not None
    assert ms.manifest_shape_error({"heartbeat_max_age_s": 45}) is None


# --- the driver's decision, over a fabricated session root ---


def _run_driver(tmp_path, ca, *, heartbeat_age_s=None, declare=True):
    root = tmp_path / "session"
    run_dir = root / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    if heartbeat_age_s is not None:
        hb = run_dir / "efts-heartbeat.json"
        hb.write_text("{}")
        when = time.time() - heartbeat_age_s
        os.utime(hb, (when, when))
    source = ca.build_reap_source(
        RUN_ID,
        f"out-{RUN_ID}",
        heartbeat="efts-heartbeat.json" if declare else None,
    )
    payload = root / "reap.py"
    payload.write_text(source)
    chk = subprocess.run(
        [sys.executable, str(payload)], cwd=root, capture_output=True, text=True, timeout=60
    )
    for line in chk.stdout.splitlines():
        if line.startswith("REAPJ "):
            return json.loads(line[6:])
    raise AssertionError(f"no REAPJ line: stdout={chk.stdout!r} stderr={chk.stderr!r}")


def test_driver_holds_on_a_fresh_heartbeat(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(tmp_path, ca, heartbeat_age_s=30)
    assert verdict["held_heartbeat"] is True
    assert verdict["killed"] == []
    assert verdict["verified_gone"] is False
    assert abs(verdict["heartbeat_mtime"] - (time.time() - 30)) < 10


def test_driver_reaps_past_a_stale_heartbeat(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(tmp_path, ca, heartbeat_age_s=3600)
    assert "held_heartbeat" not in verdict
    assert verdict["verified_gone"] is True


def test_driver_reaps_with_no_heartbeat_declared(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(tmp_path, ca, heartbeat_age_s=30, declare=False)
    assert "held_heartbeat" not in verdict
    assert verdict["verified_gone"] is True


def test_driver_respects_a_declared_window(tmp_path):
    ca = load_colab_actuate(tmp_path)
    root = tmp_path / "session"
    run_dir = root / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    hb = run_dir / "efts-heartbeat.json"
    hb.write_text("{}")
    when = time.time() - 700
    os.utime(hb, (when, when))
    source = ca.build_reap_source(
        RUN_ID, f"out-{RUN_ID}", heartbeat="efts-heartbeat.json", heartbeat_max_age_s=900
    )
    payload = root / "reap.py"
    payload.write_text(source)
    chk = subprocess.run(
        [sys.executable, str(payload)], cwd=root, capture_output=True, text=True, timeout=60
    )
    verdict = next(
        json.loads(ln[6:]) for ln in chk.stdout.splitlines() if ln.startswith("REAPJ ")
    )
    # 700 s old: past the 600 s default, inside the
    # declared 900 s window — the declaration governs.
    assert verdict["held_heartbeat"] is True


# --- the pass's bookkeeping on a held reap ---


def test_pass_stamps_the_record_and_settles_nothing(tmp_path):
    ca = load_colab_actuate(tmp_path)
    state = {
        "venue": SESSION,
        "state": "wedged",
        "sampled_at": SAMPLED_AT,
        "jobs": [
            {
                "run_id": RUN_ID,
                "caller": "lane",
                "root_pid": None,
                "tree_alive": True,
                "cpu_s": 42.0,
                "cpu_delta_s": 0.0,
                "verdict": "wedged",
            }
        ],
    }
    (tmp_path / f"venue-state-{SESSION}.json").write_text(json.dumps(state))
    record = {
        "run_id": RUN_ID,
        "state": "polling",
        "caller": "lane",
        "session": SESSION,
        "remote_out": f"out-{RUN_ID}",
        "started_at": SAMPLED_AT,
        "timeout_s": 21600,
        "heartbeat": "efts-heartbeat.json",
        "last_evidence_at": "2026-11-29T11:00:00+00:00",
    }
    marks = []
    saves = []
    hb_mtime = NOW - 20

    def execute(session, decision, rec):
        return {
            "held_heartbeat": True,
            "heartbeat_mtime": hb_mtime,
            "verified_gone": False,
            "survivors": [11],
            "matched": [11],
            "killed": [],
        }

    reads = []

    def read(session, rec):
        # The one read the cured pass takes before the
        # decision: the corroboration pre-read, whose
        # empty pid face licenses the wedged decision.
        # The held-heartbeat path must take no second
        # (settle) read behind it.
        reads.append(rec["run_id"])
        return {"job_pids": [], "exit_stamp": None}

    report = ca.pass_session(
        SESSION,
        tmp_path,
        now_epoch=NOW,
        seams={
            "load_record": lambda run_id: record,
            "execute_reap": execute,
            "read_state": read,
            "mark_terminal": lambda rec, st, **f: marks.append((st, f)),
            "save_record": lambda rec: saves.append(dict(rec)),
            "now": lambda: "2026-11-29T12:00:00+00:00",
        },
    )
    assert reads == [RUN_ID]
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-held-heartbeat",
            "reason": "wedged",
            "heartbeat_mtime": hb_mtime,
        }
    ]
    assert marks == []
    assert len(saves) == 1
    saved = saves[0]
    assert saved["last_evidence_at"] == "2026-11-29T12:00:00+00:00"
    assert _epoch(saved["heartbeat_at"]) == hb_mtime
    assert saved["state"] == "polling"


# --- the local leg: the SSH reap payload's decision ---


def load_venue_actuate():
    package = types.ModuleType("runner_hb_local_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_hb_local_unit"] = package
    foundation = types.ModuleType("runner_hb_local_unit.foundation")
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, text: Path(path).write_text(text)
    sys.modules["runner_hb_local_unit.foundation"] = foundation
    return load_module(
        "runner_hb_local_unit.venue_actuate",
        REPO / "sync" / "runner" / "venue_actuate.py",
        register=True,
    )


# A root pid above every pid_max: the payload's table read
# finds no such process, so the match is the name leg over
# the real table — and nothing real names the fabricated
# run dir. The verdict's shape is the pin, as in the
# Colab driver's fabricated root.
LOCAL_ROOT_PID = 9999999


def _run_local_payload(
    tmp_path,
    va,
    *,
    heartbeat_age_s=None,
    declare=True,
    window=None,
    content='{"progress": 500}',
    in_out_dir=False,
):
    home = tmp_path / "venue-home"
    run_dir = home / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    if heartbeat_age_s is not None:
        if in_out_dir:
            out_dir = home / f"out-{RUN_ID}"
            out_dir.mkdir(parents=True)
            hb = out_dir / "heartbeat.json"
        else:
            hb = run_dir / "heartbeat.json"
        hb.write_text(content)
        when = time.time() - heartbeat_age_s
        os.utime(hb, (when, when))
    command = va.build_reap_command(
        RUN_ID,
        LOCAL_ROOT_PID,
        heartbeat="heartbeat.json" if declare else None,
        heartbeat_max_age_s=window,
        remote_out=f"out-{RUN_ID}" if in_out_dir else None,
    )
    lines = command.splitlines()
    assert lines[0] == "python3 - <<'VENUE_REAP_EOF'"
    assert lines[-1] == "VENUE_REAP_EOF"
    payload = tmp_path / "reap_local.py"
    payload.write_text("\n".join(lines[1:-1]) + "\n")
    chk = subprocess.run(
        [sys.executable, str(payload)],
        cwd=home,
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    for line in chk.stdout.splitlines():
        if line.startswith("REAPJ "):
            return json.loads(line[6:]), run_dir
    raise AssertionError(f"no REAPJ line: stdout={chk.stdout!r} stderr={chk.stderr!r}")


def test_local_payload_holds_on_a_fresh_heartbeat(tmp_path):
    va = load_venue_actuate()
    verdict, run_dir = _run_local_payload(tmp_path, va, heartbeat_age_s=30)
    assert verdict["held_heartbeat"] is True
    assert verdict["termed"] == []
    assert verdict["killed"] == []
    assert verdict["survivors"] == verdict["matched"]
    assert verdict["verified_gone"] is False
    assert verdict["exit_code"] is None
    assert abs(verdict["heartbeat_mtime"] - (time.time() - 30)) < 10
    # The progress the heartbeat carries rides the verdict
    # as evidence; the hold itself keyed on the mtime.
    assert verdict["heartbeat_progress"] == 500
    # A hold writes nothing: no exit file stands.
    assert not (run_dir / "exit").exists()


def test_local_payload_holds_on_a_fresh_out_dir_heartbeat(tmp_path):
    # The scope leg: the heartbeat stands only in the run's
    # out dir, embedded as distinct from the run dir.
    va = load_venue_actuate()
    verdict, _run_dir = _run_local_payload(
        tmp_path, va, heartbeat_age_s=30, in_out_dir=True
    )
    assert verdict["held_heartbeat"] is True
    assert verdict["killed"] == []


def test_local_payload_hold_without_progress_in_the_heartbeat(tmp_path):
    va = load_venue_actuate()
    verdict, _run_dir = _run_local_payload(
        tmp_path, va, heartbeat_age_s=30, content="alive\n"
    )
    assert verdict["held_heartbeat"] is True
    assert "heartbeat_progress" not in verdict


def test_local_payload_reaps_past_a_stale_heartbeat(tmp_path):
    va = load_venue_actuate()
    verdict, run_dir = _run_local_payload(tmp_path, va, heartbeat_age_s=3600)
    assert "held_heartbeat" not in verdict
    assert verdict["verified_gone"] is True
    assert verdict["exit_code"] == 143
    assert (run_dir / "exit").read_text().strip() == "143"


def test_local_payload_reaps_with_no_heartbeat_declared(tmp_path):
    va = load_venue_actuate()
    verdict, _run_dir = _run_local_payload(
        tmp_path, va, heartbeat_age_s=30, declare=False
    )
    assert "held_heartbeat" not in verdict
    assert verdict["verified_gone"] is True
    assert verdict["exit_code"] == 143


def test_local_payload_respects_a_declared_window(tmp_path):
    va = load_venue_actuate()
    verdict, _run_dir = _run_local_payload(
        tmp_path, va, heartbeat_age_s=700, window=900
    )
    # 700 s old: past the 600 s default, inside the
    # declared 900 s window — the declaration governs.
    assert verdict["held_heartbeat"] is True


# --- the local leg: the actuate entry's hold path ---


def load_actuate_entry():
    return load_module(
        "venue_state_actuate_hb_unit", REPO / "bin" / "venue-state-actuate"
    )


def test_local_pass_supplies_the_declaration_and_stamps_the_hold(
    tmp_path, monkeypatch
):
    entry = load_actuate_entry()
    va = load_venue_actuate()
    # Derived from a datetime (the Colab section's NOW
    # form): microsecond-exact, so the heartbeat_at stamp
    # the entry writes round-trips to the same epoch.
    now = datetime.now(timezone.utc).timestamp()
    sampled_at = datetime.fromtimestamp(now - 30, timezone.utc).isoformat()
    started_at = datetime.fromtimestamp(now - 7200, timezone.utc).isoformat()
    hb_mtime = now - 20
    var_dir = tmp_path / "var"
    var_dir.mkdir()
    state = {
        "venue": "machine",
        "state": "wedged",
        "sampled_at": sampled_at,
        "jobs": [
            {
                "run_id": RUN_ID,
                "caller": "lane",
                "root_pid": 4242,
                "tree_alive": True,
                "cpu_s": 42.0,
                "cpu_delta_s": 0.0,
                "verdict": "wedged",
            }
        ],
    }
    (var_dir / "venue-state-machine.json").write_text(json.dumps(state))
    record = {
        "run_id": RUN_ID,
        "state": "running",
        "caller": "lane",
        "started_at": started_at,
        "timeout_s": 14400,
        "heartbeat": "heartbeat.json",
        "heartbeat_max_age_s": 1800,
        "last_evidence_at": "2026-11-29T10:00:00+00:00",
    }
    store = {RUN_ID: record}
    saves = []
    records = types.SimpleNamespace(
        TERMINAL_STATES=("complete", "failed", "orphaned"),
        load_run_record=lambda run_id: store.get(run_id),
        save_record=lambda rec: saves.append(json.loads(json.dumps(rec))),
    )
    sweep = types.SimpleNamespace(
        finalize_local_record=lambda rec, reading: (_ for _ in ()).throw(
            AssertionError("a held reap settles nothing")
        )
    )
    foundation = types.SimpleNamespace(now=lambda: "2026-11-29T12:00:00+00:00")
    mods = {
        "actuate": va,
        "colab_actuate": types.SimpleNamespace(),
        "records": records,
        # The entry's fresh-face probe of the target, in
        # miniature: the command is a marker (the fake ssh
        # answers every call with the reap line), and the
        # parse returns the fresh face this specimen stands
        # on — the candidate's root no longer stands in the
        # fresh table (the root-pid-dead evidence that
        # licenses the reap attempt; the payload's own
        # heartbeat reading is what then holds it).
        "sample": types.SimpleNamespace(
            build_probe_command=lambda: "probe-command",
            parse_sample=lambda stdout, venue, now: {
                "jobs": [{"run_id": RUN_ID, "tree_alive": False}]
            },
        ),
        "sweep": sweep,
        "foundation": foundation,
    }
    captured = tmp_path / "reap-command.txt"
    hold_line = "REAPJ " + json.dumps(
        {
            "run_id": RUN_ID,
            "root_pid": 4242,
            "matched": [4242],
            "termed": [],
            "killed": [],
            "survivors": [4242],
            "verified_gone": False,
            "exit_code": None,
            "exit_written": False,
            "held_heartbeat": True,
            "heartbeat_mtime": hb_mtime,
            "heartbeat_progress": 500,
        }
    )
    script = (
        "import sys\n"
        f"open({str(captured)!r}, 'w').write(sys.argv[1])\n"
        f"print({hold_line!r})\n"
    )
    local_venue = types.SimpleNamespace(
        ensure_transport=lambda target: True,
        ssh_args=lambda repo, target: [sys.executable, "-c", script],
    )
    report = entry._pass_target(
        "machine", {"host": "machine.invalid"}, REPO, var_dir, mods, local_venue
    )
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-held-heartbeat",
            "reason": "wedged",
            "heartbeat_mtime": hb_mtime,
        }
    ]
    # The declaration the record carries reached the
    # payload command: its basename and its window.
    command = captured.read_text()
    assert '"heartbeat.json"' in command
    assert "1800" in command
    # The hold's bookkeeping: the evidence clocks and the
    # progress stamp on the record, no terminal mark.
    assert len(saves) == 1
    saved = saves[0]
    assert _epoch(saved["heartbeat_at"]) == hb_mtime
    assert saved["heartbeat_progress"] == 500
    assert saved["last_evidence_at"] == "2026-11-29T12:00:00+00:00"
    assert saved["state"] == "running"


# --- the local leg: the launch record stamp ---


def _drive_local_dispatch(tmp_path, monkeypatch, capsys, job_manifest):
    mod = load_module("venue_run_hb_unit", REPO / "bin" / "venue-run")
    jobs = tmp_path / "jobs"
    job_dir = jobs / "hb-local"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps(job_manifest), encoding="utf-8")
    (job_dir / "run.sh").write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
    saved = []
    monkeypatch.setattr(mod, "JOBS", jobs)
    monkeypatch.setattr(mod.sealed, "load_register", lambda repo: {})
    monkeypatch.setattr(mod.sealed, "entry_for", lambda register, job: None)
    monkeypatch.setattr(mod.lease, "caller_claim_error", lambda repo, flag, env: None)
    monkeypatch.setattr(mod.lease, "resolve_caller", lambda repo, flag, env: "workhorse")
    monkeypatch.setattr(
        mod.lease,
        "acquire_local",
        lambda repo, shape, caller, hours: {
            "action": "created",
            "record": {"session": "local-fixture", "target": "machine"},
        },
    )
    monkeypatch.setattr(
        mod, "_record_target", lambda rec: {"host": "machine.invalid", "user": "agent"}
    )
    monkeypatch.setattr(mod.local_venue, "ensure_transport", lambda target: True)
    monkeypatch.setattr(
        mod.local_venue, "shape_target", lambda repo, shape_id: (None, None, None)
    )
    monkeypatch.setattr(
        mod, "save_record", lambda rec: saved.append(json.loads(json.dumps(rec)))
    )

    def fake_claim(rec):
        saved.append(json.loads(json.dumps(rec)))
        return rec["run_id"]

    monkeypatch.setattr(mod, "claim_first_save", fake_claim)
    monkeypatch.setattr(mod, "_launch", lambda rec, script, target, uploads=(): None)
    monkeypatch.setattr(
        sys,
        "argv",
        ["venue-run", "hb-local", "--caller", "workhorse", "--detach"],
    )
    assert mod.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "running"
    return saved


def test_local_launch_record_carries_the_heartbeat_declaration(
    tmp_path, monkeypatch, capsys
):
    saved = _drive_local_dispatch(
        tmp_path,
        monkeypatch,
        capsys,
        {
            "script": "run.sh",
            "caller": "workhorse",
            "shape": "local",
            "timeout_s": 300,
            "heartbeat": "heartbeat.json",
            "heartbeat_max_age_s": 1800,
        },
    )
    # The birth record — the one the actuator later reads —
    # carries the manifest's declaration, as the Colab
    # launch's record does.
    assert saved[0]["heartbeat"] == "heartbeat.json"
    assert saved[0]["heartbeat_max_age_s"] == 1800
    assert saved[-1]["heartbeat"] == "heartbeat.json"
    assert saved[-1]["heartbeat_max_age_s"] == 1800


def test_local_launch_record_without_a_declaration_stamps_none(
    tmp_path, monkeypatch, capsys
):
    saved = _drive_local_dispatch(
        tmp_path,
        monkeypatch,
        capsys,
        {"script": "run.sh", "caller": "workhorse", "shape": "local", "timeout_s": 300},
    )
    # Undeclared: the keys stand with None, the Colab
    # stamp's form — the actuator's read distinguishes
    # "no declaration" from a missing stamp.
    assert saved[0]["heartbeat"] is None
    assert saved[0]["heartbeat_max_age_s"] is None
