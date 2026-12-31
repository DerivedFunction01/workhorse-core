"""Terminal correction at the records layer: a terminal
verdict the machinery itself convicted wrongly (a
collector or harvest miss terminalized as the payload's
"""

import pytest

from results_branch_support import load_pkg, read_rec

STARTED = "2026-12-12T00:00:00+00:00"
FINISHED = "2026-12-12T01:00:00+00:00"


def _failed_record(tmp_path, mods):
    records = mods["records"]
    rec = {
        "run_id": "corr-run",
        "job": "corr-job",
        "caller": "test:lane",
        "started_at": STARTED,
        "state": "failed",
        "error": "results-push-failed: declared outputs missing",
        "exit_code": None,
        "finished_at": FINISHED,
    }
    records.save_record(rec)
    records.mark_terminal(rec, "failed", error="results-push-failed: declared outputs missing", finished_at=FINISHED)
    return rec


def _standing(tmp_path):
    # The record stands in the run-record store; the per-run
    # JSON tree this read addressed retired at the cutover.
    return read_rec(tmp_path, "corr-run")


def test_correction_lands_with_its_evidence_on_the_face(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    rec = _failed_record(tmp_path, mods)
    records.correct_terminal(rec, "complete", evidence="payload ran green venue-side; products harvested sha-verified", exit_code=0)
    standing = _standing(tmp_path)
    assert standing["state"] == "complete"
    assert standing["exit_code"] == 0
    assert standing["outcome_class"] == "ran-green"
    assert standing["finished_at"] == FINISHED
    assert "error" not in standing
    correction = standing["terminal_correction"]
    assert correction["from_state"] == "failed"
    assert correction["from_error"].startswith("results-push-failed")
    assert "sha-verified" in correction["evidence"]
    assert standing["terminal_event_state"] == "complete"


def test_bare_different_state_save_still_refused(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _failed_record(tmp_path, mods)
    bare = _standing(tmp_path)
    bare["state"] = "complete"
    bare["exit_code"] = 0
    with pytest.raises(records.TerminalWriteRefused):
        records.save_record(bare)
    assert _standing(tmp_path)["state"] == "failed"


def test_correction_refuses_its_misuse(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    rec = _failed_record(tmp_path, mods)
    with pytest.raises(ValueError):
        records.correct_terminal(rec, "failed", evidence="same state", exit_code=0)
    with pytest.raises(ValueError):
        records.correct_terminal(rec, "complete", evidence="", exit_code=0)
    live = {"run_id": "corr-live", "job": "corr-job", "caller": "test:lane", "started_at": STARTED, "state": "polling"}
    records.save_record(live)
    with pytest.raises(ValueError):
        records.correct_terminal(live, "complete", evidence="not terminal", exit_code=0)
    assert _standing(tmp_path)["state"] == "failed"
