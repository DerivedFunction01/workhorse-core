import importlib.util
"""Collection re-offer + discriminator attribution (venue
unification, W5 item 2; residuals plan items (a)/(b)):

- When a run terminalizes, a terminal sibling on the same
  session whose misplaced entries stand contended and
  uncollected gets one re-finalize of its collection leg:
  with the blocker's window closed at its evidence end,
  the true writer's entry re-flags uncontended and
  collects. The sibling's terminal state and its one
  terminal event are untouched (the re-finalize saves in
  place, never mark_terminal).
- Where a misplaced entry carries a per-run discriminator
  (the adapter contract's OutputStat.discriminator), the
  token attributes: a match collects even on a stale
  mtime, a mismatch is never collected and never
  contended — root mtime alone neither attributes nor
  contends when a discriminator exists.

Drives pull.py + records.py against a stub foundation
rooted in a tmp dir.
"""

import json
import os
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

PKG = "runner_reoffer_unit"
SESSION = "sess-1"
NAME = "drive-result.json"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _fake_colab(*args, **kwargs):
    # The download leg: land the staged bytes at the dest.
    if args and args[0] == "download":
        Path(args[-1]).write_bytes(b"result")
    return None


class _Transfer:
    SINGLE_FILE_CEILING_BYTES = 50 * 1024 * 1024


def load_pull(tmp_path):
    os.environ["VENUE_RUNNER_VAR"] = str(tmp_path / "var")
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = tmp_path / "repo"
    foundation.RUNS = tmp_path / "runs"
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.JOBS = tmp_path / "jobs"
    foundation.VENUE = "colab"
    foundation.now = lambda: "2026-11-29T12:00:00+00:00"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.colab = _fake_colab
    foundation.transfer = _Transfer()
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    records = load_module(f"{PKG}.records", REPO / "sync" / "runner" / "records.py", register=True)
    pull = load_module(f"{PKG}.pull", REPO / "sync" / "runner" / "pull.py", register=True)
    return records, pull


def _store(runs: Path):
    return sys.modules[f"{PKG}.records_store"].Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _plant_manifest(jobs: Path) -> None:
    job_dir = jobs / "jobx"
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(json.dumps({"outputs": [NAME]}))


def test_terminalization_reoffers_a_contended_siblings_collection(tmp_path):
    records, pull = load_pull(tmp_path)
    runs, jobs = tmp_path / "runs", tmp_path / "jobs"
    _plant_manifest(jobs)
    # The true writer: closed failed with the shared output
    # contended (with run-b) and uncollected.
    sibling = {
        "run_id": "run-a", "job": "jobx", "venue": "colab", "session": SESSION,
        "state": "failed", "started_at": "2026-11-29T10:00:00+00:00",
        "finished_at": "2026-11-29T10:05:00+00:00", "pulled": [],
        "missing_outputs": [NAME],
        "misplaced_outputs": [{
            "name": NAME, "path": f"/content/{NAME}", "bytes": 6,
            "mtime": datetime(2026, 11, 29, 11, 0, tzinfo=timezone.utc).timestamp(),
            "fresh": True, "contended": True, "contended_with": "run-b",
            "collected": False,
        }],
    }
    _plant(runs, sibling)
    blocker = {
        "run_id": "run-b", "job": "jobx", "venue": "colab", "session": SESSION,
        "state": "running", "started_at": "2026-11-29T10:00:00+00:00",
        "last_evidence_at": "2026-11-29T10:04:00+00:00",
    }
    _plant(runs, blocker)
    # The re-probe finds the file fresh, written at 11:00 —
    # after the blocker's window closes at its 10:30 finish.
    pull.misplaced_outputs = lambda session, missing, started_epoch=None: [{
        "name": NAME, "path": f"/content/{NAME}", "bytes": 6,
        "mtime": datetime(2026, 11, 29, 11, 0, tzinfo=timezone.utc).timestamp(),
        "fresh": True,
    }]
    records.mark_terminal(blocker, "failed", finished_at="2026-11-29T10:30:00+00:00")
    after = _read(runs, "run-a")
    assert after["state"] == "failed"  # the terminal face is untouched
    assert "terminal_event_state" not in after  # no second terminal event
    by_path = {e["path"]: e for e in after["pulled"]}
    assert by_path[NAME]["route"] == "misplaced" and by_path[NAME]["bytes"] == 6
    assert NAME not in (after.get("missing_outputs") or [])
    entry = after["misplaced_outputs"][0]
    assert entry["collected"] is True and not entry.get("contended")


def test_discriminator_mismatch_is_never_collected(tmp_path):
    records, pull = load_pull(tmp_path)
    rec = {"run_id": "run-a", "job": "jobx", "output_discriminators": {NAME: "tok-a"}}
    entry = {"name": NAME, "bytes": 6, "mtime": 1.0, "fresh": True, "discriminator": "tok-b"}
    pull.flag_contended_misplaced(rec, SESSION, [entry])
    assert entry.get("discriminator_mismatch") is True
    assert not entry.get("contended") and not entry.get("attributed")
    assert pull.collect_misplaced(rec, SESSION, [entry]) == []
    assert entry["collected"] is False


def test_discriminator_match_attributes_despite_a_stale_mtime(tmp_path):
    records, pull = load_pull(tmp_path)
    rec = {"run_id": "run-a", "job": "jobx", "output_discriminators": {NAME: "tok-a"}}
    entry = {"name": NAME, "bytes": 6, "mtime": 1.0, "fresh": False, "discriminator": "tok-a"}
    pull.flag_contended_misplaced(rec, SESSION, [entry])
    assert entry.get("attributed") is True
    collected = pull.collect_misplaced(rec, SESSION, [entry])
    assert [e["path"] for e in collected] == [NAME]
    assert entry["collected"] is True
