"""The stall measure's counting pins (stall-cure plan,
Step 10): an executed failure is a launched run that
failed outside the never-ran classes; streaks settle
on any other record; a job at 2+ consecutive executed
failures is a repeat candidate; never-ran classes
count apart and never convict; stall signals on a
completed run are false positives, on a failed or
reaped run true stalls; the Step 3 fields (refusals,
overrides, half-open probes) read defensively and
count zero when absent. All fixtures are fictional.
Expectations are hand-counted in the comments."""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "ops" / "stall_report.py"

START = datetime(2026, 11, 22, tzinfo=timezone.utc).timestamp()
END = datetime(2026, 11, 23, tzinfo=timezone.utc).timestamp()


def _load():
    spec = importlib.util.spec_from_file_location(
        "stall_report_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rec(job, started, **kw):
    rec = {"job": job, "started_at": started}
    rec.update(kw)
    return rec


def _fixtures():
    """19 records. Hand count over the fixtures'
    two-day window (its bounds ride the calls as data):
    runs 17, executed failures 6, successes 5,
    never-ran 3, orphaned 1, verdictless timeouts 1,
    reaped 1, refusals 1, overrides 1, half-open 1,
    false-positive stalls 1, true stalls 2 (rate 1/3),
    one repeat candidate (alpha-gate, streak 3)."""
    return [
        # alpha-gate: 3 consecutive executed failures,
        # then a success. Streak 3 -> repeat candidate.
        _rec("alpha-gate", "2026-11-22T01:00:00+00:00",
             state="failed", outcome_class="ran-red",
             launch_at="2026-11-22T01:01:00+00:00"),
        _rec("alpha-gate", "2026-11-22T02:00:00+00:00",
             state="failed", outcome_class="ran-red",
             launch_at="2026-11-22T02:01:00+00:00"),
        _rec("alpha-gate", "2026-11-22T03:00:00+00:00",
             state="failed", outcome_class="ran-red",
             launch_at="2026-11-22T03:01:00+00:00"),
        _rec("alpha-gate", "2026-11-22T04:00:00+00:00",
             state="complete", outcome_class="ran-green",
             launch_at="2026-11-22T04:01:00+00:00"),
        # beta-census: three never-ran failures (one per
        # class), then a success. No executed failure,
        # no streak, never a candidate.
        _rec("beta-census", "2026-11-22T01:00:00+00:00",
             state="failed", outcome_class="launch"),
        _rec("beta-census", "2026-11-22T02:00:00+00:00",
             state="failed", outcome_class="dispatch-blocked"),
        _rec("beta-census", "2026-11-22T03:00:00+00:00",
             state="failed", outcome_class="transport"),
        _rec("beta-census", "2026-11-22T04:00:00+00:00",
             state="complete", outcome_class="ran-green",
             launch_at="2026-11-22T04:01:00+00:00"),
        # gamma-probe: an executed failure; a polling
        # run past its timeout with no terminal stamp
        # (verdictless timeout, settles the streak); a
        # wedged-classified executed failure (true
        # stall); a completed run carrying a wedged
        # classification (false-positive stall).
        _rec("gamma-probe", "2026-11-22T01:00:00+00:00",
             state="failed",
             launch_at="2026-11-22T01:01:00+00:00"),
        _rec("gamma-probe", "2026-11-22T02:00:00+00:00",
             state="polling", timeout_s=600,
             launch_at="2026-11-22T02:01:00+00:00"),
        _rec("gamma-probe", "2026-11-22T03:00:00+00:00",
             state="failed", outcome_class="ran-red",
             launch_at="2026-11-22T03:01:00+00:00",
             last_classification="wedged"),
        _rec("gamma-probe", "2026-11-22T04:00:00+00:00",
             state="complete", outcome_class="ran-green",
             launch_at="2026-11-22T04:01:00+00:00",
             poll_unresolved_classifications=["wedged"]),
        # delta-job: the Step 3 field forms — a refusal
        # outcome, an override stamp, a half-open probe
        # stamp. None is an executed failure.
        _rec("delta-job", "2026-11-22T01:00:00+00:00",
             state="refused", outcome_class="repeat-refused"),
        _rec("delta-job", "2026-11-22T02:00:00+00:00",
             state="complete", outcome_class="ran-green",
             launch_at="2026-11-22T02:01:00+00:00",
             repeat_override=True),
        _rec("delta-job", "2026-11-22T03:00:00+00:00",
             state="complete", outcome_class="ran-green",
             launch_at="2026-11-22T03:01:00+00:00",
             half_open_probe=True),
        # epsilon-reap: reaped by the timeout kill, with
        # a stall classification — a true stall, and an
        # executed failure.
        _rec("epsilon-reap", "2026-11-22T01:00:00+00:00",
             state="failed",
             launch_at="2026-11-22T01:01:00+00:00",
             terminal_event_state="TIMEOUT_KILLED",
             last_classification="stalled"),
        # zeta-lost: an orphaned record — counted, and
        # neither a failure nor a success.
        _rec("zeta-lost", "2026-11-22T01:00:00+00:00",
             state="orphaned"),
        # No fire stamp: seen, skipped, never counted.
        {"job": "alpha-gate"},
        # Outside the window: not counted anywhere.
        _rec("alpha-gate", "2026-11-21T23:00:00+00:00",
             state="complete", outcome_class="ran-green",
             launch_at="2026-11-21T23:01:00+00:00"),
    ]


def test_totals_hand_counted():
    m = _load()
    out = m.summarize(_fixtures(), START, END)
    assert out["records_seen"] == 19
    assert out["records_skipped_no_start"] == 1
    assert out["totals"] == {
        "runs": 17, "executed_failures": 6, "successes": 5,
        "never_ran_failures": 3, "orphaned": 1,
        "verdictless_timeouts": 1, "reaped": 1,
        "refusals": 1, "overrides": 1, "half_open_probes": 1,
        "false_positive_stalls": 1, "true_stalls": 2,
    }
    assert out["stall_false_positive_rate"] == round(1 / 3, 4)


def test_per_job_streaks_and_candidates():
    m = _load()
    out = m.summarize(_fixtures(), START, END)
    jobs = out["jobs"]
    assert jobs["alpha-gate"] == {
        "runs": 4, "executed_failures": 3, "successes": 1,
        "max_consecutive_failures": 3, "open_streak": 0}
    assert jobs["beta-census"] == {
        "runs": 4, "executed_failures": 0, "successes": 1,
        "max_consecutive_failures": 0, "open_streak": 0}
    assert jobs["gamma-probe"] == {
        "runs": 4, "executed_failures": 2, "successes": 1,
        "max_consecutive_failures": 1, "open_streak": 0}
    assert jobs["delta-job"]["runs"] == 3
    assert jobs["delta-job"]["successes"] == 2
    assert jobs["epsilon-reap"]["executed_failures"] == 1
    assert jobs["zeta-lost"]["runs"] == 1
    assert out["repeat_candidates"] == [{
        "job": "alpha-gate", "max_consecutive_failures": 3,
        "executed_failures": 3, "runs": 4}]


def test_open_streak_and_absent_step3_fields():
    """A job ending on failures carries its open
    streak; records with none of the Step 3 fields
    count zero refusals, overrides, and probes."""
    m = _load()
    records = [
        _rec("eta-open", "2026-11-22T01:00:00+00:00",
             state="failed", outcome_class="ran-red",
             launch_at="2026-11-22T01:01:00+00:00"),
        _rec("eta-open", "2026-11-22T02:00:00+00:00",
             state="failed", outcome_class="ran-red",
             launch_at="2026-11-22T02:01:00+00:00"),
    ]
    out = m.summarize(records, START, END)
    assert out["jobs"]["eta-open"]["open_streak"] == 2
    assert out["jobs"]["eta-open"]["max_consecutive_failures"] == 2
    assert out["repeat_candidates"][0]["job"] == "eta-open"
    assert out["totals"]["refusals"] == 0
    assert out["totals"]["overrides"] == 0
    assert out["totals"]["half_open_probes"] == 0


def test_empty_window_rate_is_null_not_zero():
    m = _load()
    out = m.summarize([], START, END)
    assert out["totals"]["runs"] == 0
    assert out["stall_false_positive_rate"] is None
    assert out["repeat_candidates"] == []


def test_load_records_counts_unparseable(tmp_path):
    m = _load()
    (tmp_path / "a.json").write_text(json.dumps(
        _rec("eta-open", "2026-11-22T01:00:00+00:00",
             state="complete")))
    (tmp_path / "b.json").write_text("{not json")
    (tmp_path / "c.json").write_text("[1, 2]")
    records, unparseable = m.load_records(tmp_path)
    assert len(records) == 1
    assert unparseable == 2
