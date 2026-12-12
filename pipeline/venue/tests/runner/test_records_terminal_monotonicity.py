"""Terminal monotonicity at the one write layer, and the
collector's merge write (the one-root cure, owner order
2026-12-12): a standing terminal record's terminal pair
is never rewound by a later save, and the collector's
evidence lands through save_collector_evidence, merged
against the standing record.

The specimens:

- the displacement: a stale non-terminal dict (loaded
  before a settle landed) saved against a standing
  terminal record raises TerminalWriteRefused at the
  write, and the standing record is untouched.
- a different terminal state over a standing terminal
  record refuses the same way.
- the standing allowances pass: a same-state terminal
  write (the disposition/consumption stamp form), a
  resume re-drive on its own form (resumed stamped, the
  terminal-event stamps cleared), and any write against
  a non-terminal standing record.
- the collector's merge: a stale non-terminal dict
  written through save_collector_evidence against a
  standing terminal record saves the MERGED record —
  the terminal pair held from the standing side, the
  writer's new evidence landed, attendance stamped —
  and against a live record, fields the writer's dict
  lacks are preserved from the standing side.
"""

import json

import pytest

from results_branch_support import load_pkg

STARTED = "2026-12-12T00:00:00+00:00"


def _record(tmp_path, mods, state, **extra):
    records = mods["records"]
    rec = {"run_id": "mono-run", "job": "mono-job", "caller": "test:lane", "started_at": STARTED, "state": state, **extra}
    records.save_record(rec)
    return rec


def _standing(tmp_path, mods):
    return json.loads((tmp_path / "runs" / "mono-run.json").read_text())


def test_stale_nonterminal_write_refused_at_the_write(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _record(tmp_path, mods, "failed", error="settled elsewhere", exit_code=3, finished_at=STARTED)
    stale = {"run_id": "mono-run", "job": "mono-job", "caller": "test:lane", "started_at": STARTED, "state": "polling", "last_evidence_at": STARTED}
    with pytest.raises(records.TerminalWriteRefused):
        records.save_record(stale)
    standing = _standing(tmp_path, mods)
    assert standing["state"] == "failed" and standing["exit_code"] == 3


def test_different_terminal_state_refused_same_state_passes(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _record(tmp_path, mods, "failed", error="first verdict", exit_code=1, finished_at=STARTED)
    flip = {"run_id": "mono-run", "job": "mono-job", "started_at": STARTED, "state": "complete", "exit_code": 0, "finished_at": STARTED}
    with pytest.raises(records.TerminalWriteRefused):
        records.save_record(flip)
    restamp = dict(flip, state="failed", exit_code=1, closure_note="disposition evidence")
    records.save_record(restamp)
    assert _standing(tmp_path, mods)["closure_note"] == "disposition evidence"


def test_resume_redrive_and_live_writes_pass(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _record(tmp_path, mods, "orphaned", error="sweep orphan", finished_at=STARTED, terminal_event_state="orphaned")
    resumed = {"run_id": "mono-run", "job": "mono-job", "started_at": STARTED, "state": "starting", "resumed": True, "resumed_at": STARTED}
    records.save_record(resumed)
    assert _standing(tmp_path, mods)["state"] == "starting"
    live = dict(resumed, state="polling")
    records.save_record(live)
    assert _standing(tmp_path, mods)["state"] == "polling"


def test_collector_evidence_merges_against_terminal_standing(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _record(tmp_path, mods, "failed", error="write-off verdict", exit_code=None, finished_at=STARTED, terminal_event_state="failed")
    stale = {"run_id": "mono-run", "job": "mono-job", "caller": "test:lane", "started_at": STARTED, "state": "polling", "pulled": [{"path": "out.parquet", "bytes": 7, "sha256": "x"}]}
    saved = records.save_collector_evidence(stale, "test:lane")
    assert saved["state"] == "failed" and saved["error"] == "write-off verdict"
    assert saved["pulled"] == [{"path": "out.parquet", "bytes": 7, "sha256": "x"}]
    assert saved["collector"] == "test:lane" and saved["collector_at"]
    standing = _standing(tmp_path, mods)
    assert standing["state"] == "failed" and standing["terminal_event_state"] == "failed"


def test_collector_evidence_preserves_unseen_fields_on_live_record(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _record(tmp_path, mods, "polling", results={"route": "branch", "branch": "results/x"})
    writer = {"run_id": "mono-run", "job": "mono-job", "caller": "test:lane", "started_at": STARTED, "state": "polling", "last_checkpoint_units": 4}
    saved = records.save_collector_evidence(writer, "test:lane")
    assert saved["results"] == {"route": "branch", "branch": "results/x"}
    assert saved["last_checkpoint_units"] == 4 and saved["collector_at"]
