import importlib.util
"""The Colab wedged-reap cure: the three guards the
evidence-clock verdict lacked.

The Colab classifier's cpu is an evidence span (the run
record's last_evidence_at / heartbeat_at), so a payload
that produces output while burning no CPU and advancing
no record clock read frozen and was killed mid-flow —
harvests whose progress file had been written seconds
before the kill, a resumed replay judged on the original
run's cumulative age, and runs whose host instance had
been recycled, statted against another instance's table
and stamped wedged as corpses. The cure, one guard per
failure shape:

- Declared-output stat (guard 1): the reap driver stats
  the run's declared outputs in-session before it
  signals anything, beside the heartbeat it already
  stats; a fresh one holds the reap and the pass stamps
  the reading on the record.
- Incarnation scope (guard 2): the age anchors
  (venue_classify._first_seen_epoch,
  venue_actuate._age_anchor) read the record's resume
  stamp first — age and the timeout leg measure the
  current incarnation, never the original start.
- Instance identity (guard 3): a run whose launch
  session is not the session the pass acts on settles
  instance-lost, never wedged, and no reap payload runs
  against an instance that never hosted it.

Dummy-first, as the kill path rules: the driver runs
over a fabricated session root, the pass over fake
seams, the classifier over hand-built samples. No live
session, no real process is ever signalled.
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
BIRTH_SESSION = "sess-0"
RUN_ID = "job-20261129T120000Z"
NOW = datetime.now(timezone.utc).timestamp()
SAMPLED_AT = datetime.fromtimestamp(NOW - 30, timezone.utc).isoformat()
FAKE_NOW = "2026-11-29T12:00:00+00:00"

# A fixed clock for the classifier / decision pins.
E = 1_800_000_000.0


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _package(name):
    package = types.ModuleType(name)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[name] = package
    foundation = types.ModuleType(f"{name}.foundation")
    foundation.epoch = _epoch

    def _staged_write(path, data, mode=None):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.test-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    foundation.staged_write = _staged_write
    sys.modules[f"{name}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    return foundation


def load_colab_actuate(tmp_path):
    foundation = _package("runner_wc_unit")
    foundation.REPO = tmp_path
    foundation.colab = lambda *a, **k: (_ for _ in ()).throw(AssertionError("live colab"))
    foundation.now = lambda: FAKE_NOW
    records = types.ModuleType("runner_wc_unit.records")
    records.TERMINAL_STATES = ("complete", "failed", "orphaned")
    records.load_run_record = lambda run_id: None
    records.mark_terminal = lambda rec, state, **fields: rec.update(state=state, **fields)
    records.save_record = lambda rec: None
    sys.modules["runner_wc_unit.records"] = records
    launch = types.ModuleType("runner_wc_unit.launch")
    launch.REAP_SELECT_SOURCE = (
        "def _reap_select(procs, scope_dirs, own_pid, group_pid):\n    return [], []\n"
    )
    sys.modules["runner_wc_unit.launch"] = launch
    load_module(
        "runner_wc_unit.venue_actuate",
        REPO / "sync" / "runner" / "venue_actuate.py",
        register=True,
    )
    return load_module(
        "runner_wc_unit.colab_actuate",
        REPO / "sync" / "runner" / "colab_actuate.py",
        register=True,
    )


def load_classify():
    _package("runner_wc_vc")
    return load_module(
        "runner_wc_vc.venue_classify",
        REPO / "sync" / "runner" / "venue_classify.py",
        register=True,
    )


def load_actuate():
    _package("runner_wc_va")
    return load_module(
        "runner_wc_va.venue_actuate",
        REPO / "sync" / "runner" / "venue_actuate.py",
        register=True,
    )


# --- guard 1: the driver's declared-output stat ---


def _run_driver(tmp_path, ca, *, outputs, place=None):
    """Exec the built reap payload over a fabricated
    session root; `place` is (scope, name, age_s) for one
    output file to stand, scope "run" or "out"."""
    root = tmp_path / "session"
    run_dir = root / "runs" / RUN_ID
    run_dir.mkdir(parents=True)
    if place is not None:
        scope, name, age_s = place
        base = run_dir if scope == "run" else root / f"out-{RUN_ID}"
        base.mkdir(parents=True, exist_ok=True)
        target = base / name
        target.write_text("x")
        when = time.time() - age_s
        os.utime(target, (when, when))
    source = ca.build_reap_source(RUN_ID, f"out-{RUN_ID}", outputs=outputs)
    payload = root / "reap.py"
    payload.write_text(source)
    chk = subprocess.run(
        [sys.executable, str(payload)], cwd=root, capture_output=True, text=True, timeout=60
    )
    for line in chk.stdout.splitlines():
        if line.startswith("REAPJ "):
            return json.loads(line[6:])
    raise AssertionError(f"no REAPJ line: stdout={chk.stdout!r} stderr={chk.stderr!r}")


def test_driver_holds_on_a_fresh_declared_output_in_the_run_dir(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(
        tmp_path, ca, outputs=["progress.json"], place=("run", "progress.json", 30)
    )
    assert verdict["held_output"] is True
    assert verdict["output_name"] == "progress.json"
    assert verdict["killed"] == []
    assert verdict["verified_gone"] is False
    assert abs(verdict["output_mtime"] - (time.time() - 30)) < 10


def test_driver_holds_on_a_fresh_declared_output_in_remote_out(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(
        tmp_path, ca, outputs=["results.jsonl"], place=("out", "results.jsonl", 30)
    )
    assert verdict["held_output"] is True
    assert verdict["output_name"] == "results.jsonl"
    assert verdict["verified_gone"] is False


def test_driver_reaps_past_a_stale_declared_output(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(
        tmp_path, ca, outputs=["progress.json"], place=("run", "progress.json", 3600)
    )
    assert "held_output" not in verdict
    assert verdict["verified_gone"] is True


def test_driver_reaps_when_no_declared_output_stands(tmp_path):
    ca = load_colab_actuate(tmp_path)
    verdict = _run_driver(tmp_path, ca, outputs=["progress.json"], place=None)
    assert "held_output" not in verdict
    assert verdict["verified_gone"] is True


# --- the pass over fake seams ---


def _state_file(var_dir, *, verdict="wedged"):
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
                "verdict": verdict,
            }
        ],
    }
    (var_dir / f"venue-state-{SESSION}.json").write_text(json.dumps(state))
    return state


def _record(**over):
    rec = {
        "run_id": RUN_ID,
        "state": "polling",
        "caller": "lane",
        "session": SESSION,
        "launch_session": SESSION,
        "remote_out": f"out-{RUN_ID}",
        "started_at": SAMPLED_AT,
        "timeout_s": 3600,
        "outputs": ["progress.json"],
    }
    rec.update(over)
    return rec


def _pass(ca, var_dir, *, record, execute, read):
    marks = []
    saves = []
    report = ca.pass_session(
        SESSION,
        var_dir,
        now_epoch=NOW,
        seams={
            "load_record": lambda run_id: record,
            "execute_reap": execute,
            "read_state": read,
            "mark_terminal": lambda rec, st, **f: marks.append((st, f)),
            "save_record": lambda rec: saves.append(dict(rec)),
            "now": lambda: FAKE_NOW,
        },
    )
    return report, marks, saves


def test_pass_stamps_output_evidence_and_settles_nothing(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    out_mtime = NOW - 5

    def execute(session, decision, rec):
        return {
            "held_output": True,
            "output_mtime": out_mtime,
            "output_name": "progress.json",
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
        # The held-output path must take no second (settle)
        # read behind it.
        reads.append(rec["run_id"])
        return {"job_pids": [], "exit_stamp": None}

    report, marks, saves = _pass(
        ca,
        tmp_path,
        record=_record(),
        execute=execute,
        read=read,
    )
    assert reads == [RUN_ID]
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-held-output",
            "reason": "wedged",
            "output_mtime": out_mtime,
            "output_name": "progress.json",
        }
    ]
    assert marks == []
    assert len(saves) == 1
    saved = saves[0]
    assert saved["output_file"] == "progress.json"
    assert _epoch(saved["output_at"]) == out_mtime
    assert saved["last_evidence_at"] == FAKE_NOW
    assert saved["state"] == "polling"


def test_pass_settles_instance_lost_without_executing_a_reap(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    record = _record(session=BIRTH_SESSION, launch_session=BIRTH_SESSION)
    report, marks, saves = _pass(
        ca,
        tmp_path,
        record=record,
        execute=lambda s, d, r: (_ for _ in ()).throw(
            AssertionError("no reap payload against a foreign instance")
        ),
        read=lambda s, r: {"job_pids": [], "exit_stamp": None},
    )
    assert report["reaps"] == [
        {"run_id": RUN_ID, "action": "reaped", "reason": "instance-lost", "exit_code": 143}
    ]
    assert len(marks) == 1
    state, fields = marks[0]
    assert state == "failed"
    assert fields["exit_code"] == 143
    assert fields["reaped"]["reason"] == "instance-lost"
    assert fields["reaped"]["birth_session"] == BIRTH_SESSION
    assert fields["reaped"]["session"] == SESSION
    # Never a wedged verdict: the CPU evidence of a tree
    # this instance never hosted is not stamped.
    assert "verdict" not in fields["reaped"]
    assert "cpu_delta_s" not in fields["reaped"]
    assert f"--resume {RUN_ID}" in fields["error"]


def test_pass_instance_lost_holds_when_the_reader_names_pids(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    record = _record(session=BIRTH_SESSION, launch_session=BIRTH_SESSION)
    report, marks, saves = _pass(
        ca,
        tmp_path,
        record=record,
        execute=lambda s, d, r: (_ for _ in ()).throw(AssertionError("no reap")),
        read=lambda s, r: {"job_pids": ["777"], "exit_stamp": None},
    )
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-held",
            "reason": "instance-lost",
            "survivors": ["777"],
        }
    ]
    assert marks == []


def test_pass_instance_lost_holds_on_an_unread_reader(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    record = _record(session=BIRTH_SESSION, launch_session=BIRTH_SESSION)
    report, marks, saves = _pass(
        ca,
        tmp_path,
        record=record,
        execute=lambda s, d, r: (_ for _ in ()).throw(AssertionError("no reap")),
        read=lambda s, r: None,
    )
    assert report["reaps"][0]["action"] == "reap-held"
    assert report["reaps"][0]["reason"] == "instance-lost"
    assert marks == []


def test_pass_flat_same_instance_run_still_reaps_wedged(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    report, marks, saves = _pass(
        ca,
        tmp_path,
        record=_record(),
        execute=lambda s, d, r: {"verified_gone": True, "survivors": [], "killed": []},
        read=lambda s, r: {"job_pids": [], "exit_stamp": None},
    )
    assert report["reaps"] == [
        {"run_id": RUN_ID, "action": "reaped", "reason": "wedged", "exit_code": 143}
    ]
    assert len(marks) == 1
    state, fields = marks[0]
    assert state == "failed"
    assert fields["reaped"]["reason"] == "wedged"
    assert fields["reaped"]["verdict"] == "wedged"


# --- guard 2: incarnation scope in the anchors ---


def test_classifier_ages_a_resumed_run_from_its_resume_stamp():
    vc = load_classify()
    run_a, run_b = "run-a", "run-b"
    prev = {
        "venue": "v",
        "at": _iso(E - 120),
        "pids_current": 2,
        "pids_max": 1024,
        "jobs": [
            {"run_id": run_a, "root_pid": 1, "tree_alive": True, "cpu_ticks": 5000},
            {"run_id": run_b, "root_pid": 2, "tree_alive": True, "cpu_ticks": 5000},
        ],
    }
    sample = {
        "venue": "v",
        "at": _iso(E),
        "pids_current": 2,
        "pids_max": 1024,
        "jobs": [
            {"run_id": run_a, "root_pid": 1, "tree_alive": True, "cpu_ticks": 5000},
            {"run_id": run_b, "root_pid": 2, "tree_alive": True, "cpu_ticks": 5000},
        ],
    }
    records = {
        # Frozen across both samples, cumulative age
        # 2500 s — but the current incarnation is 300 s
        # old: stalled, inside its grace.
        run_a: {
            "first_seen_at": _iso(E - 2500),
            "started_at": _iso(E - 2500),
            "resumed_at": _iso(E - 300),
            "timeout_s": 14400,
        },
        # The same cumulative shape with no resume inside
        # the grace: the verdict stands.
        run_b: {
            "first_seen_at": _iso(E - 2500),
            "started_at": _iso(E - 2500),
            "timeout_s": 14400,
        },
    }
    state = vc.classify(prev, sample, records)
    verdicts = {j["run_id"]: j["verdict"] for j in state["jobs"]}
    assert verdicts[run_a] == "stalled"
    assert verdicts[run_b] == "wedged"


def test_reap_decisions_measure_the_timeout_leg_from_the_resume_stamp():
    va = load_actuate()
    state = {
        "jobs": [
            {
                "run_id": RUN_ID,
                "root_pid": 4242,
                "tree_alive": True,
                "cpu_s": 10.0,
                "cpu_delta_s": 1.0,
                "verdict": "advancing",
            }
        ]
    }
    # Cumulative age 3000 s against an 1800 s timeout,
    # but the incarnation is 300 s old: no decision.
    rec = {
        "state": "polling",
        "started_at": _iso(E - 3000),
        "resumed_at": _iso(E - 300),
        "timeout_s": 1800,
    }
    assert va.reap_decisions(state, {RUN_ID: rec}, now_epoch=E) == ([], [], [])
    # The incarnation itself past the timeout: the
    # decision fires, and its stamped age is the
    # incarnation's.
    rec["resumed_at"] = _iso(E - 2000)
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state, {RUN_ID: rec}, now_epoch=E
    )
    assert suspended == []
    assert len(decisions) == 1
    assert decisions[0]["reason"] == "timeout"
    assert decisions[0]["evidence"]["age_s"] == 2000.0
