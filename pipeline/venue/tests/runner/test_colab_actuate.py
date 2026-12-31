import importlib.util
"""The venue-state actuator's Colab leg (venue
unification, W4; sync/runner/colab_actuate.py): decision
-> execute -> settle over fakes.

Dummy-first, as the plan rules for the kill path: the
channel is a fake exec returning a canned REAPJ line, the
reader is a fake state dict, and the record write is a
recorder — no live session, no CLI, no real process is
ever signalled. The battery pins the end-to-end reap of a
wedged Colab run (pidless decision, verified-gone payload,
reader with no stamp -> failed at the reap exit code with
the evidence stamped), the stamp-settles-by-stamp case,
and the holds: survivors at the payload, a stale state
file, and — since the corroboration cure — a reader
naming pids or an unread reader holding the wedged
decision itself (reap-uncorroborated) before any payload
executes.
"""

import json
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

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


def load_colab_actuate(tmp_path):
    package = types.ModuleType("runner_ca_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_ca_unit"] = package
    foundation = types.ModuleType("runner_ca_unit.foundation")
    foundation.REPO = tmp_path
    foundation.colab = lambda *a, **k: (_ for _ in ()).throw(AssertionError("live colab"))
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, text: Path(path).write_text(text)
    foundation.now = lambda: "2026-11-29T12:00:00+00:00"
    sys.modules["runner_ca_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    records = types.ModuleType("runner_ca_unit.records")
    records.TERMINAL_STATES = ("complete", "failed", "orphaned")
    records.load_run_record = lambda run_id: None
    records.mark_terminal = lambda rec, state, **fields: rec.update(state=state, **fields)
    records.save_record = lambda rec: None
    sys.modules["runner_ca_unit.records"] = records
    launch = types.ModuleType("runner_ca_unit.launch")
    launch.REAP_SELECT_SOURCE = "def _reap_select(procs, scope_dirs, own_pid, group_pid):\n    return [], []\n"
    sys.modules["runner_ca_unit.launch"] = launch
    load_module("runner_ca_unit.venue_actuate", REPO / "sync" / "runner" / "venue_actuate.py", register=True)
    return load_module("runner_ca_unit.colab_actuate", REPO / "sync" / "runner" / "colab_actuate.py", register=True)


def _state_file(var_dir, *, verdict="wedged", sampled_at=SAMPLED_AT):
    state = {
        "venue": SESSION,
        "state": "wedged",
        "sampled_at": sampled_at,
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


def _record():
    return {
        "run_id": RUN_ID,
        "state": "polling",
        "caller": "lane",
        "session": SESSION,
        "remote_out": f"out-{RUN_ID}",
        "started_at": SAMPLED_AT,
        "timeout_s": 3600,
    }


def _pass(ca, var_dir, *, execute, read, record=None):
    marks = []

    def mark(rec, state, **fields):
        marks.append((state, fields))
        rec.update(state=state, **fields)

    report = ca.pass_session(
        SESSION,
        var_dir,
        now_epoch=NOW,
        seams={
            "load_record": lambda run_id: record if record is not None else _record(),
            "execute_reap": execute,
            "read_state": read,
            "mark_terminal": mark,
            "now": lambda: "2026-11-29T12:00:00+00:00",
        },
    )
    return report, marks


def test_wedged_run_reaps_end_to_end(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    executed = []

    def execute(session, decision, rec):
        executed.append((session, decision["run_id"], decision["root_pid"]))
        return {"verified_gone": True, "survivors": [], "matched": [11, 12], "killed": []}

    report, marks = _pass(
        ca, tmp_path, execute=execute, read=lambda s, r: {"job_pids": [], "exit_stamp": None}
    )
    # The decision read pidless: the Colab state file
    # carries no root pid, and the reap still fired.
    assert executed == [(SESSION, RUN_ID, None)]
    assert report["venue"] == "colab"
    assert report["reaps"] == [
        {"run_id": RUN_ID, "action": "reaped", "reason": "wedged", "exit_code": 143}
    ]
    # Settled through mark_terminal: failed at the reap
    # exit code, the decision's evidence stamped as
    # `reaped`.
    assert len(marks) == 1
    state, fields = marks[0]
    assert state == "failed"
    assert fields["exit_code"] == 143
    assert fields["reaped"]["reason"] == "wedged"
    assert fields["reaped"]["verdict"] == "wedged"
    assert fields["reaped"]["cpu_delta_s"] == 0.0
    assert f"--resume {RUN_ID}" in fields["error"]


def test_standing_exit_stamp_settles_by_the_stamp(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    report, marks = _pass(
        ca,
        tmp_path,
        execute=lambda s, d, r: {"verified_gone": True, "survivors": []},
        read=lambda s, r: {"job_pids": [], "exit_stamp": 0},
    )
    assert report["reaps"][0]["action"] == "reaped"
    assert report["reaps"][0]["exit_code"] == 0
    assert marks[0][0] == "complete"
    assert "error" not in marks[0][1]


def test_timeout_settle_carries_the_reaper_verdict(tmp_path):
    # Stall-cure step 5: a timeout reap with no standing
    # exit stamp settles failed with the reaper's own
    # verdict — TIMEOUT_KILLED — and the run's last
    # progress counter attached from its record; a wedged
    # reap on the same reader state keeps the standing
    # form (no verdict field is invented for it).
    ca = load_colab_actuate(tmp_path)
    decision = {
        "run_id": RUN_ID,
        "reason": "timeout",
        "evidence": {"verdict": "advancing", "age_s": 3700.0, "timeout_s": 3600},
    }
    settled = ca.settle_fields(
        {"job_pids": [], "exit_stamp": None},
        decision,
        session=SESSION,
        at="2026-11-29T12:00:00+00:00",
        rec={"progress_units": 17},
    )
    state, fields = settled
    assert state == "failed"
    assert fields["verdict"] == "TIMEOUT_KILLED"
    assert fields["exit_code"] == 143
    assert fields["reaped"]["issued_by"] == "reaper"
    assert fields["reaped"]["last_progress_units"] == 17
    assert "TIMEOUT_KILLED" in fields["error"]
    wedged = dict(decision, reason="wedged")
    state, fields = ca.settle_fields(
        {"job_pids": [], "exit_stamp": None},
        wedged,
        session=SESSION,
        at="2026-11-29T12:00:00+00:00",
        rec={"progress_units": 17},
    )
    assert state == "failed" and "verdict" not in fields
    # A standing stamp still settles by the stamp, even
    # on a timeout decision — the payload's own finish
    # racing the reap is the payload's verdict, not the
    # reaper's.
    state, fields = ca.settle_fields(
        {"job_pids": [], "exit_stamp": 0},
        decision,
        session=SESSION,
        at="2026-11-29T12:00:00+00:00",
        rec={"progress_units": 17},
    )
    assert state == "complete" and "verdict" not in fields


def test_payload_survivors_hold_the_settle(tmp_path):
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    report, marks = _pass(
        ca,
        tmp_path,
        execute=lambda s, d, r: {"verified_gone": False, "survivors": [99]},
        read=lambda s, r: {"job_pids": [], "exit_stamp": None},
    )
    assert report["reaps"] == [
        {"run_id": RUN_ID, "action": "reap-held", "reason": "wedged", "survivors": [99]}
    ]
    assert marks == []


def test_reader_naming_pids_holds_at_the_decision(tmp_path):
    # The corroboration cure moved this hold upstream: a
    # reader read naming pids under the run's directories
    # is the fresh face reading the tree alive, so the
    # wedged decision is withheld as reap-uncorroborated
    # and no reap payload ever executes. (The settle-side
    # hold on a pid-naming reader stands for the
    # instance-lost leg, whose own read the pass takes in
    # the loop — pinned in test_colab_wedged_cure.py.)
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    executed = []

    def execute(session, decision, rec):
        executed.append(decision["run_id"])
        return {"verified_gone": True, "survivors": []}

    report, marks = _pass(
        ca,
        tmp_path,
        execute=execute,
        read=lambda s, r: {"job_pids": ["1234"], "exit_stamp": None},
    )
    assert executed == []
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-uncorroborated",
            "caller": "lane",
            "reason": "wedged",
            "face": "alive",
        }
    ]
    assert marks == []


def test_unread_reader_holds_at_the_decision(tmp_path):
    # An unread reader supplies no face, and no face
    # corroborates nothing: the wedged decision is
    # withheld as reap-uncorroborated (face "unread") and
    # nothing executes or settles.
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    executed = []

    def execute(session, decision, rec):
        executed.append(decision["run_id"])
        return {"verified_gone": True, "survivors": []}

    report, marks = _pass(
        ca, tmp_path, execute=execute, read=lambda s, r: None
    )
    assert executed == []
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-uncorroborated",
            "caller": "lane",
            "reason": "wedged",
            "face": "unread",
        }
    ]
    assert marks == []


def test_stale_state_file_licenses_nothing(tmp_path):
    ca = load_colab_actuate(tmp_path)
    stale = datetime.fromtimestamp(NOW - 3600, timezone.utc).isoformat()
    _state_file(tmp_path, sampled_at=stale)
    report, marks = _pass(
        ca,
        tmp_path,
        execute=lambda s, d, r: (_ for _ in ()).throw(AssertionError("no reap on stale state")),
        read=lambda s, r: None,
    )
    assert report == {"target": SESSION, "venue": "colab", "action": "stale-state"}
    assert marks == []


def test_execute_reap_rides_the_funnel_and_parses(tmp_path):
    ca = load_colab_actuate(tmp_path)
    calls = []

    def fake_colab(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(
            stdout='noise\nREAPJ {"run_id": "x", "verified_gone": true, "survivors": []}\n'
        )

    parsed = ca.execute_reap(
        SESSION, {"run_id": RUN_ID}, {"remote_out": f"out-{RUN_ID}"}, exec_fn=fake_colab
    )
    assert parsed == {"run_id": "x", "verified_gone": True, "survivors": []}
    args, kwargs = calls[0]
    # The funnel's exec form, never a bare CLI: exec -s
    # <session> --timeout 120 -f <payload in var/>.
    assert args[:4] == ("exec", "-s", SESSION, "--timeout")
    assert args[5] == "-f"
    assert args[6] == str(tmp_path / "var" / f"reap-{RUN_ID}.py")
    assert kwargs["timeout"] == ca.REAP_EXEC_TIMEOUT_S
    # The payload shipped is the launch selection verbatim
    # plus the actuator driver, scoped to the run's dirs.
    source = (tmp_path / "var" / f"reap-{RUN_ID}.py").read_text()
    assert "def _reap_select(procs, scope_dirs, own_pid, group_pid):" in source
    assert f'"{RUN_ID}"' in source
    assert "REAPJ " in source


def test_execute_reap_timeout_is_an_unread_hold(tmp_path):
    ca = load_colab_actuate(tmp_path)

    def slow_colab(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="colab", timeout=1)

    assert (
        ca.execute_reap(SESSION, {"run_id": RUN_ID}, {"remote_out": "out"}, exec_fn=slow_colab)
        is None
    )


def test_suspended_programme_run_reports_reap_suspended_and_never_executes(tmp_path):
    # The shared seam's suspension binds this leg too: a
    # wedged run of the suspended program is named
    # reap-suspended in the pass's results, no payload
    # executes, and nothing settles. The set is injected
    # at the seam the pass reads (the standing declaration
    # is the seat's live file, absent from the suite's
    # tree by design).
    ca = load_colab_actuate(tmp_path)
    _state_file(tmp_path)
    record = _record()
    record["caller"] = "results-program:lane-02"
    deciding = ca.reap_decisions

    def injecting(state, records, **kw):
        kw["suspended_callers"] = frozenset({"results-program"})
        return deciding(state, records, **kw)

    ca.reap_decisions = injecting
    executed = []

    def execute(session, decision, rec):
        executed.append(decision["run_id"])
        return {"verified_gone": True, "survivors": []}

    report, marks = _pass(
        ca,
        tmp_path,
        execute=execute,
        read=lambda s, r: {"job_pids": [], "exit_stamp": None},
        record=record,
    )
    assert executed == []
    assert marks == []
    assert report["reaps"] == [
        {
            "run_id": RUN_ID,
            "action": "reap-suspended",
            "caller": "results-program:lane-02",
            "reason": "wedged",
        }
    ]


def test_colab_state_sessions_skips_locals_and_the_aggregate(tmp_path):
    ca = load_colab_actuate(tmp_path)
    for name in ("local-fixture", "local-aux", "colab", "sess-1", "sess-2"):
        (tmp_path / f"venue-state-{name}.json").write_text("{}")
    assert ca.colab_state_sessions(tmp_path, {"local-fixture", "local-aux"}) == ["sess-1", "sess-2"]
