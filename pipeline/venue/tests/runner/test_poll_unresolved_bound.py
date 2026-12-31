import importlib.util
"""The unresolved-classification bound (collector
cure): a run whose checkpoint polls keep failing while
its session classifications stay unresolved ("unknown")
closes at the poll-failure bound on a collection-failure
face, instead of polling indefinitely.

The hole as it stood: register_poll_failure classified
only toward absence — confirmed absent closed the run,
alive reset the count, and unknown left the count
standing so the next failure classified again, without
limit. A failed poll stamps collector_at, so such a
record never reads collector-stale and no settlement
leg's staleness gate ever engages: attended forever,
evidenced never, terminal never — the stuck-polling
class behind gate-a-20260101T000001Z.

The pins: unresolved classifications accumulate on
their own counter (poll_unresolved_classifications),
anchored on the evidence stamp, and at the bound
(POLL_FAILURE_BOUND, the reader's own 3) the run closes
failed with the error naming the close as a collection
failure, not a payload verdict, with the resume note.
An absent classification still fails fast on the first
classification, exactly as before; an alive
classification resets both counts; and a read that lands
between classifications breaks the streak by the
anchor — the callers' success form (poll_failures
reset, last_evidence_at advanced) restarts the count
without this leg's callers changing.

The runner modules load against a stub foundation
rooted in a tmp dir, test_settlement_evidenced's loader
shape, with the lease's session_state stubbed at the
foundation seam.
"""

import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

NOW = "2026-12-09T12:00:00+00:00"
LATER = "2026-12-09T12:20:00+00:00"
PKG = "runner_poll_unit"

@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")

ERR = f"checkpoint poll timed out at {NOW}"


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class _LeaseStub:
    """The classification seam: a settable tri-state
    verdict and a call count. The reap-budget constants
    ride the stub as the reader reads them off the lease
    handle."""

    _REAP_READ_ATTEMPTS = 2
    _REAP_READ_TIMEOUT_S = 45

    def __init__(self, verdict):
        self.verdict = verdict
        self.calls = 0

    def session_state(self, colab, session, diag=None, attempts=None, timeout=None):
        self.calls += 1
        return self.verdict


def load_reader(tmp: Path, verdict: str):
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = tmp
    foundation.RUNS = tmp / "runs"
    foundation.RUNS_DB = tmp / "runs.db"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.JOBS = tmp / "jobs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: NOW
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = lambda *a, **kw: types.SimpleNamespace(stdout="", returncode=0)
    foundation.json_object_from_output = _json_object_from_output
    lease = _LeaseStub(verdict)
    foundation.lease = lease
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    for name in ("outcome", "records", "reader"):
        load_module(f"{PKG}.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    reader = sys.modules[f"{PKG}.reader"]
    return reader, lease


def _rec(run_id: str) -> dict:
    return {
        "run_id": run_id,
        "job": "job",
        "venue": "colab",
        "session": "sess-1",
        "state": "polling",
        "started_at": NOW,
        "last_evidence_at": NOW,
        "caller": "specimen",
    }


def _fail(reader, rec, n=1):
    outcome = None
    for _ in range(n):
        outcome = reader.register_poll_failure(rec, "sess-1", ERR, collector="specimen")
    return outcome


def test_unresolved_classifications_close_at_the_bound(tmp_path):
    """Unknown at every classification: below the
    classification bound nothing classifies; the first
    two unresolved classifications count and the run
    stands; the third closes it — failed, the bound
    named, the close named a collection failure and not
    a payload verdict, with the resume note."""
    reader, lease = load_reader(tmp_path, "unknown")
    rec = _rec("job-20261209T120000Z")
    assert _fail(reader, rec, 2) == "continue"
    assert lease.calls == 0 and rec["state"] == "polling"
    assert _fail(reader, rec) == "continue"  # failure 3: classification 1
    assert lease.calls == 1 and rec["poll_unresolved_classifications"] == 1
    assert _fail(reader, rec) == "continue"  # failure 4: classification 2
    assert rec["poll_unresolved_classifications"] == 2 and rec["state"] == "polling"
    assert _fail(reader, rec) == "failed"  # failure 5: classification 3, at the bound
    assert lease.calls == 3
    assert rec["state"] == "failed"
    assert "collection failure, not a payload verdict" in rec["error"]
    assert "bound 3" in rec["error"] and "--resume" in rec["error"]
    store = sys.modules[f"{PKG}.records_store"].Store(tmp_path / "runs.db")
    on_disk = store.read("job-20261209T120000Z")
    assert on_disk["state"] == "failed"


def test_absent_classification_still_fails_fast(tmp_path):
    """The standing leg, unchanged: a confirmed absence
    closes the run on the first classification, its
    error the payload-died-with-its-session face, and
    the unresolved counter never engages."""
    reader, lease = load_reader(tmp_path, "absent")
    rec = _rec("job-20261209T120100Z")
    assert _fail(reader, rec, 2) == "continue"
    assert _fail(reader, rec) == "failed"
    assert lease.calls == 1
    assert rec["state"] == "failed"
    assert "confirmed absent" in rec["error"]
    assert not rec.get("poll_unresolved_classifications")


def test_alive_classification_resets_the_streak(tmp_path):
    """Two unresolved classifications stand (streak 2);
    an alive classification then resets both counts —
    the reader was flaky, the session was read — and the
    next unresolved classification restarts the streak
    at 1, the run still polling."""
    reader, lease = load_reader(tmp_path, "unknown")
    rec = _rec("job-20261209T120200Z")
    assert _fail(reader, rec, 4) == "continue"
    assert rec["poll_unresolved_classifications"] == 2
    lease.verdict = "alive"
    assert _fail(reader, rec) == "continue"  # failure 5 classifies alive
    assert rec["poll_failures"] == 0 and rec["poll_unresolved_classifications"] == 0
    lease.verdict = "unknown"
    assert _fail(reader, rec, 3) == "continue"  # failures climb; the third classifies
    assert rec["poll_unresolved_classifications"] == 1
    assert rec["state"] == "polling"


def test_landed_read_breaks_the_streak_by_the_anchor(tmp_path):
    """A successful poll between classifications — the
    callers' success form: poll_failures reset and
    last_evidence_at advanced — breaks the streak by
    the anchor alone, no caller change in this leg: the
    next unresolved classification restarts the count
    at 1 and the run stands."""
    reader, lease = load_reader(tmp_path, "unknown")
    rec = _rec("job-20261209T120300Z")
    assert _fail(reader, rec, 4) == "continue"
    assert rec["poll_unresolved_classifications"] == 2
    # The callers' success form, as verbs and the
    # foreground loop stamp it on a landed read.
    rec["poll_failures"] = 0
    rec["last_evidence_at"] = LATER
    sys.modules[f"{PKG}.records"].save_record(rec)
    assert _fail(reader, rec, 3) == "continue"  # the third failure classifies again
    assert rec["poll_unresolved_classifications"] == 1
    assert rec["state"] == "polling"
