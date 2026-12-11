"""Registration merge at save_record (sync/lease/core/records.py):
the jobs list joins the pulse pair as a disk-merged field.

The specimen (livec3): a run registered on a
session at launch was erased from the lease record's jobs
list by a later save from a writer whose load predated the
registration, while the run's record stood polling and its
tree stood alive — every projection consumer (the sampler
face, the reap's idle test, the census) read the session
without the job. The pins: a stale saver's unrelated save
keeps a registration another writer appended; the saver's
own appends and detaches stand; a registration whose
backing record has gone terminal still prunes at the same
save, so the merge never resurrects a settled job.
"""

import importlib
import json
from pathlib import Path

from unit_harness import lease, repo  # noqa: F401

records = importlib.import_module("lease.core.records")
endings = importlib.import_module("lease.lifecycle.endings")

SESSION = "sess-merge"


def _run_record(repo, run_id, state="polling"):
    runs = Path(repo) / "results" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / f"{run_id}.json").write_text(json.dumps(
        {"run_id": run_id, "state": state,
         "started_at": "2026-11-26T19:00:00+00:00"}))


def _lease_rec(jobs=()):
    return {"session": SESSION, "venue": "colab", "jobs": list(jobs)}


def _saved_jobs(repo):
    rec = records.load_record(Path(repo), SESSION)
    return list(rec.get("jobs") or [])


def test_stale_saver_keeps_a_registration_another_writer_appended(repo):
    records.save_record(Path(repo), _lease_rec())
    _run_record(repo, "run-a")
    endings.touch_job(Path(repo), "run-a", session=SESSION)
    assert _saved_jobs(repo) == ["run-a"]
    # A writer holding the copy it loaded before the append
    # saves an unrelated field; the registration survives.
    stale = _lease_rec()
    stale["deadline"] = "2026-11-27T00:00:00+00:00"
    records.save_record(Path(repo), stale)
    assert _saved_jobs(repo) == ["run-a"]


def test_merge_unions_both_writers_registrations(repo):
    records.save_record(Path(repo), _lease_rec())
    _run_record(repo, "run-a")
    _run_record(repo, "run-b")
    endings.touch_job(Path(repo), "run-a", session=SESSION)
    saver = _lease_rec(["run-b"])
    records.save_record(Path(repo), saver)
    assert _saved_jobs(repo) == ["run-b", "run-a"]


def test_terminal_backing_still_prunes_through_the_merge(repo):
    records.save_record(Path(repo), _lease_rec())
    _run_record(repo, "run-a", state="completed")
    endings.touch_job(Path(repo), "run-a", session=SESSION)
    # touch_job's own save already pruned it; a further stale
    # save cannot resurrect it through the merge either.
    records.save_record(Path(repo), _lease_rec(["run-a"]))
    assert _saved_jobs(repo) == []
