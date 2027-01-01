import importlib.util
"""Repeat-failure refusal (repeatcheck): the verdict
matrix over fabricated run-record histories.

Pins: only executed failures convict (never-ran classes
and records that never launched never do); a green
resets the conviction window; 2 consecutive
same-signature failures of one fingerprint convict, 3
total convict, aggregate spend at 3x the declared
duration convicts; the same signature across changed
fingerprints convicts only at the higher threshold;
material-change evidence (different venue, new session
generation, a named inter-fire change, the 1-hour time
fallback) admits a half-open probe instead of a
refusal; an override is journaled with reason and
expiry, consumed by the fire it admits. Every job,
script, and run name in this file is fictional.
"""

import json
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import testsupport

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402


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


def _load_rc():
    package = types.ModuleType("runner_rc_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_rc_unit"] = package
    foundation = types.ModuleType("runner_rc_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = REPO / "results" / "runs"
    foundation.RUNS_DB = testsupport.scratch_dir(prefix="runner-rc-unit-") / "runs.db"
    foundation.VENUE = "colab"
    foundation.PLATFORM_ARGV = REPO.parent / "platform" / "argv.py"
    foundation.now = lambda: datetime.now(timezone.utc).isoformat()
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, payload: Path(path).write_bytes(
        payload if isinstance(payload, bytes) else payload.encode()
    )
    sys.modules["runner_rc_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    outcome = types.ModuleType("runner_rc_unit.outcome")
    outcome.classify_outcome = lambda rec: None
    outcome.TERMINAL_STATES = ("complete", "failed", "orphaned")
    sys.modules["runner_rc_unit.outcome"] = outcome
    load_module(
        "runner_rc_unit.records", REPO / "sync" / "runner" / "records.py", register=True
    )
    load_module(
        "runner_rc_unit.repeatcheck_store",
        REPO / "sync" / "runner" / "repeatcheck_store.py",
        register=True,
    )
    module = load_module(
        "runner_rc_unit.repeatcheck",
        REPO / "sync" / "runner" / "repeatcheck.py",
        register=True,
    )
    load_module(
        "runner_rc_unit.repeatcheck_cli",
        REPO / "sync" / "runner" / "repeatcheck_cli.py",
        register=True,
    )
    return module


rc = _load_rc()


@pytest.fixture(autouse=True)
def _db_store(tmp_path, monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    foundation = sys.modules["runner_rc_unit.foundation"]
    monkeypatch.setattr(foundation, "RUNS_DB", tmp_path / "runs.db")


def _store_handle(tmp_path):
    return sys.modules["runner_rc_unit.records_store"].Store(tmp_path / "runs.db")

JOB = "widget-gate"
SHA_A = "a" * 40
SHA_B = "b" * 40
BASE = datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc)
NOW = (BASE + timedelta(hours=1)).timestamp()


def _iso(when):
    return when.isoformat()


def _rec(
    run_id,
    *,
    start,
    dur_s=60,
    state="failed",
    outcome="ran-red",
    sha=SHA_A,
    error="job payload exited 2",
    exit_code=2,
    venue="colab",
    session="amber-fox-12-r111",
    args=("--mode", "x"),
):
    rec = {
        "run_id": run_id,
        "job": JOB,
        "state": state,
        "outcome_class": outcome,
        "error": error,
        "exit_code": exit_code,
        "venue": venue,
        "session": session,
        "caller": "fictional-caller",
        "transport": {"kind": "branch", "sha": sha},
        "extra_args": list(args),
        "started_at": _iso(start),
        "finished_at": _iso(start + timedelta(seconds=dur_s)),
    }
    if outcome == "ran-red":
        rec["launch_confirmed_at"] = _iso(start)
    return rec


def _store(tmp_path, records):
    store = _store_handle(tmp_path)
    for rec in records:
        store.append_with_outbox(rec)
    return tmp_path / "runs"


def _candidate(**over):
    job = {
        "transport": {"kind": "branch", "sha": SHA_A},
        "args": ["--mode", "x"],
        "timeout_s": 600,
    }
    job.update(over)
    return job


def _verdict(runs, job=None, **kw):
    kw.setdefault("now", NOW)
    return rc.verdict_for(JOB, job or _candidate(), runs_dir=runs, **kw)


def test_no_history_clears(tmp_path):
    runs = _store(tmp_path, [])
    assert _verdict(runs)["verdict"] == "CLEAR"
    assert rc.refusal_for(JOB, _candidate(), runs_dir=runs, now=NOW) is None


def test_one_failure_clears(tmp_path):
    runs = _store(tmp_path, [_rec("widget-gate-20260105T120000Z", start=BASE)])
    assert _verdict(runs)["verdict"] == "CLEAR"


def test_two_consecutive_same_signature_convict(tmp_path):
    runs = _store(
        tmp_path,
        [
            _rec("widget-gate-20260105T120000Z", start=BASE),
            _rec("widget-gate-20260105T123000Z", start=BASE + timedelta(minutes=30)),
        ],
    )
    verdict = _verdict(runs)
    assert verdict["verdict"] == "CONVICTED"
    assert verdict["prior_run_ids"] == [
        "widget-gate-20260105T120000Z",
        "widget-gate-20260105T123000Z",
    ]
    refusal = rc.refusal_for(JOB, _candidate(), runs_dir=runs, now=NOW)
    assert refusal is not None
    assert "widget-gate-20260105T120000Z" in refusal
    assert verdict["signature"] in refusal
    assert "diagnose and cure" in refusal


def test_three_total_with_mixed_signatures_convict(tmp_path):
    runs = _store(
        tmp_path,
        [
            _rec("r1", start=BASE, error="job payload exited 2"),
            _rec(
                "r2",
                start=BASE + timedelta(minutes=10),
                error="job payload exited 3",
                exit_code=3,
            ),
            _rec(
                "r3", start=BASE + timedelta(minutes=20), error="job payload exited 2"
            ),
        ],
    )
    assert _verdict(runs)["verdict"] == "CONVICTED"


def test_aggregate_spend_convicts_on_its_own(tmp_path):
    runs = _store(
        tmp_path,
        [
            _rec("r1", start=BASE, dur_s=1000, error="job payload exited 2"),
            _rec(
                "r2",
                start=BASE + timedelta(minutes=20),
                dur_s=900,
                error="job payload exited 3",
                exit_code=3,
            ),
        ],
    )
    verdict = _verdict(runs)  # declared 600s; 1900s >= 3x
    assert verdict["verdict"] == "CONVICTED"
    assert "aggregate spend" in verdict["basis"]


def test_signature_match_convicts_only_at_the_higher_threshold(tmp_path):
    three = [
        _rec("r1", start=BASE, sha=SHA_A),
        _rec("r2", start=BASE + timedelta(minutes=10), sha=SHA_B),
        _rec("r3", start=BASE + timedelta(minutes=20), sha=SHA_A),
    ]
    runs = _store(tmp_path, three)
    cand = _candidate(transport={"kind": "branch", "sha": "c" * 40})
    assert _verdict(runs, cand)["verdict"] == "CLEAR"
    four = three + [_rec("r4", start=BASE + timedelta(minutes=30), sha=SHA_B)]
    runs = _store(tmp_path, four)
    verdict = _verdict(runs, cand)
    assert verdict["verdict"] == "CONVICTED"
    assert "across changed fingerprints" in verdict["basis"]


def test_changed_fingerprint_clears_the_exact_conviction(tmp_path):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    cand = _candidate(transport={"kind": "branch", "sha": SHA_B})
    assert _verdict(runs, cand)["verdict"] == "CLEAR"


def test_never_ran_classes_never_convict(tmp_path):
    records = []
    for i, outcome in enumerate(
        ["launch", "dispatch-blocked", "transport", "manifest", "launch"]
    ):
        rec = _rec(
            f"r{i}",
            start=BASE + timedelta(minutes=10 * i),
            outcome=outcome,
            error="launch failed: fictional",
            exit_code=None,
        )
        rec.pop("launch_confirmed_at", None)
        records.append(rec)
    runs = _store(tmp_path, records)
    assert _verdict(runs)["verdict"] == "CLEAR"


def test_unclassed_record_that_never_launched_never_convicts(tmp_path):
    records = []
    for i in range(3):
        rec = _rec(
            f"r{i}",
            start=BASE + timedelta(minutes=10 * i),
            outcome=None,
            error="venue mkdir failed: fictional",
            exit_code=None,
        )
        rec.pop("launch_confirmed_at", None)
        records.append(rec)
    runs = _store(tmp_path, records)
    assert _verdict(runs)["verdict"] == "CLEAR"


def test_stop_kill_terminalizations_never_convict(tmp_path):
    """Stop-kill terminalizations (the operator_stop
    stamp, exit 143) never count as executed failures."""
    records = []
    for i in range(3):
        rec = _rec(
            f"s{i}",
            start=BASE + timedelta(minutes=10 * i),
            error="run tree terminated by the stop settle",
            exit_code=143,
        )
        rec["operator_stop"] = {
            "by": "fictional-operator",
            "reason": "operator stop",
            "at": _iso(BASE + timedelta(minutes=10 * i, seconds=30)),
            "form": "tree-term",
        }
        rec.pop("launch_confirmed_at", None)
        records.append(rec)
    runs = _store(tmp_path, records)
    assert _verdict(runs)["verdict"] == "CLEAR"
    # The control: the same records without the stop
    # stamp are executed failures and do convict.
    for rec in records:
        rec.pop("operator_stop")
    runs = _store(tmp_path, records)
    assert _verdict(runs)["verdict"] == "CONVICTED"


def test_green_resets_the_conviction_window(tmp_path):
    green = _rec(
        "g1",
        start=BASE + timedelta(minutes=20),
        state="complete",
        outcome="ran-green",
        error="",
        exit_code=0,
    )
    runs = _store(
        tmp_path,
        [
            _rec("r1", start=BASE),
            _rec("r2", start=BASE + timedelta(minutes=10)),
            green,
            _rec("r3", start=BASE + timedelta(minutes=30)),
        ],
    )
    assert _verdict(runs)["verdict"] == "CLEAR"


def test_half_open_on_a_different_venue(tmp_path):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    verdict = _verdict(runs, target_venue="local")
    assert verdict["verdict"] == "HALF_OPEN"
    assert (
        rc.refusal_for(JOB, _candidate(), runs_dir=runs, now=NOW, target_venue="local")
        is None
    )


def test_half_open_on_a_new_session_generation(tmp_path):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    verdict = _verdict(runs, target_session="amber-fox-12-r222")
    assert verdict["verdict"] == "HALF_OPEN"
    same = _verdict(runs, target_session="amber-fox-12-r111")
    assert same["verdict"] == "CONVICTED"


def test_half_open_on_a_named_inter_fire_change(tmp_path):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    cand = _candidate(inter_fire_change="fixed the widget loader")
    assert _verdict(runs, cand)["verdict"] == "HALF_OPEN"


def test_half_open_on_the_time_fallback(tmp_path):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    later = (BASE + timedelta(hours=3)).timestamp()
    assert _verdict(runs, now=later)["verdict"] == "HALF_OPEN"
    soon = (BASE + timedelta(minutes=20)).timestamp()
    assert _verdict(runs, now=soon)["verdict"] == "CONVICTED"


def test_fingerprint_excludes_venue_and_caller(tmp_path):
    a = _rec("r1", start=BASE, venue="colab")
    b = _rec("r2", start=BASE, venue="local")
    b["caller"] = "another-fictional-caller"
    assert rc.fingerprint_of(JOB, a) == rc.fingerprint_of(JOB, b)
    c = _rec("r3", start=BASE, sha=SHA_B)
    assert rc.fingerprint_of(JOB, c) != rc.fingerprint_of(JOB, a)


def test_config_values_govern_the_thresholds(tmp_path):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    verdict = _verdict(runs, config={"consecutive_same_signature": 3})
    assert verdict["verdict"] == "CLEAR"


def test_dispatch_gate_refuses_and_admits_under_override(tmp_path):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    verdict, override, refusal = rc.dispatch_gate(
        JOB, _candidate(), runs_dir=runs, now=NOW
    )
    assert verdict["verdict"] == "CONVICTED" and override is None
    assert refusal is not None and "repeat-failure refusal" in refusal
    verdict, override, refusal = rc.dispatch_gate(
        JOB,
        _candidate(),
        runs_dir=runs,
        now=NOW,
        override_reason="fictional diagnosis attached",
    )
    assert verdict["verdict"] == "OVERRIDE" and refusal is None
    assert override["reason"] == "fictional diagnosis attached"
    # The override is a record in the run-record store itself:
    # one override record stands there, born consumed, and no
    override_records = [
        rec
        for rec in _store_handle(tmp_path).iter_all()
        if rec.get("kind") == "repeat-override"
    ]
    assert len(override_records) == 1
    assert override_records[0]["state"] == "consumed"
    assert not list(tmp_path.rglob("*.jsonl"))


def test_override_store_round_trip(tmp_path):
    runs = _store(tmp_path, [])
    fp = rc.fingerprint_of(JOB, _candidate())
    # A grant made by the admitting dispatch is born consumed
    # and is never found standing.
    born = rc.grant_override(
        runs,
        job_name=JOB,
        fingerprint=fp,
        reason="fictional reason",
        now=NOW,
        consumed=True,
    )
    assert born["state"] == "consumed"
    assert rc.find_override(runs, job_name=JOB, fingerprint=fp, now=NOW) is None
    # A standing grant is found, then consumed by mark_consumed;
    # an expired grant is never found and reads expired in list.
    grant = rc.grant_override(
        runs, job_name=JOB, fingerprint=fp, reason="granted elsewhere", now=NOW
    )
    found = rc.find_override(runs, job_name=JOB, fingerprint=fp, now=NOW)
    assert found is not None and found["reason"] == "granted elsewhere"
    rc.mark_consumed(runs, found)
    assert rc.find_override(runs, job_name=JOB, fingerprint=fp, now=NOW) is None
    stale = rc.grant_override(
        runs, job_name=JOB, fingerprint=fp, reason="stale grant", now=NOW - 7200
    )
    assert rc.find_override(runs, job_name=JOB, fingerprint=fp, now=NOW) is None
    statuses = {entry["run_id"]: entry["status"] for entry in rc.list_overrides(runs, now=NOW)}
    assert statuses[stale["run_id"]] == "expired"
    # Expire rewrites the standing record; revoke does the same
    # for an outstanding one, and a second revoke finds nothing.
    expired = rc.expire_overrides(runs, now=NOW)
    assert [entry["run_id"] for entry in expired] == [stale["run_id"]]
    live = rc.grant_override(
        runs, job_name=JOB, fingerprint=fp, reason="to revoke", now=NOW
    )
    revoked = rc.revoke_override(runs, job_name=JOB, fingerprint=fp, now=NOW)
    assert revoked is not None and revoked["run_id"] == live["run_id"]
    assert revoked["state"] == "revoked"
    assert rc.revoke_override(runs, job_name=JOB, fingerprint=fp, now=NOW) is None
    assert not list(tmp_path.rglob("*.jsonl"))


def test_cli_verbs_work_the_store(tmp_path, capsys):
    runs = _store(
        tmp_path,
        [_rec("r1", start=BASE), _rec("r2", start=BASE + timedelta(minutes=10))],
    )
    store = str(runs)
    assert rc.main(["verdict", JOB, "--runs-dir", store]) == 0
    verdict = json.loads(capsys.readouterr().out)
    assert verdict["verdict"] in ("CONVICTED", "HALF_OPEN", "CLEAR")
    assert rc.main(["history", JOB, "--runs-dir", store]) == 0
    history = json.loads(capsys.readouterr().out)
    assert history["job"] == JOB and history["runs"] == ["r1", "r2"]
    fp = rc.fingerprint_of(JOB, _candidate())
    assert (
        rc.main(
            [
                "grant",
                JOB,
                "--runs-dir",
                store,
                "--reason",
                "fictional cli grant",
                "--fingerprint",
                fp,
            ]
        )
        == 0
    )
    granted = json.loads(capsys.readouterr().out)
    assert granted["kind"] == "repeat-override" and granted["state"] == "granted"
    assert rc.main(["list", "--runs-dir", store]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert [entry["run_id"] for entry in listing["overrides"]] == [granted["run_id"]]
    assert rc.main(["revoke", JOB, "--runs-dir", store, "--fingerprint", fp]) == 0
    capsys.readouterr()
    assert rc.main(["revoke", JOB, "--runs-dir", store, "--fingerprint", fp]) == 1
    capsys.readouterr()
    assert rc.main(["expire", "--runs-dir", store]) == 0
    assert json.loads(capsys.readouterr().out) == {"expired": []}
    assert not list(tmp_path.rglob("*.jsonl"))


def test_seal_identity_moves_the_fingerprint_and_unlocks(tmp_path):
    """The local form's unlock: a re-sealed payload is a
    changed payload - the fingerprint moves with the
    seal, so a history convicted under the old seal no
    longer exact-matches the cured fire, while the same
    seal still convicts.
    """
    seal_a = {"files": [{"name": "run.sh", "sha256": "a" * 64}]}
    seal_b = {"files": [{"name": "run.sh", "sha256": "b" * 64}]}
    assert rc.seal_identity(seal_a) != rc.seal_identity(seal_b)
    assert rc.seal_identity(seal_a) == rc.seal_identity(
        {"files": [{"sha256": "a" * 64, "name": "run.sh"}]})

    def sealed_rec(run_id, start, seal):
        rec = _rec(run_id, start=start, venue="local", session="machine-a")
        rec.pop("transport", None)
        rec["seal"] = {"hash": rc.seal_identity(seal)}
        return rec

    def sealed_cand(seal):
        cand = _candidate(venue="local", session="machine-a")
        cand.pop("transport", None)
        cand["seal"] = {"hash": rc.seal_identity(seal)}
        return cand

    three = [sealed_rec("r1", BASE, seal_a),
             sealed_rec("r2", BASE + timedelta(minutes=10), seal_a),
             sealed_rec("r3", BASE + timedelta(minutes=20), seal_a)]
    runs = _store(tmp_path, three)
    assert _verdict(runs, sealed_cand(seal_a))["verdict"] == "CONVICTED"
    assert _verdict(runs, sealed_cand(seal_b))["verdict"] == "CLEAR"
