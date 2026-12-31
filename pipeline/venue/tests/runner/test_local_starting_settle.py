import importlib.util
"""Local stale-"starting" settle: the local leg of the
stale-starting verdict. A local dispatch that dies after
its uploads land but before its launch step executes
strands its record at "starting" forever — the reconcile
reads the present-but-unlaunched run dir as evidence and
advances last_evidence_at on every pass, while the
sweep's stale-starting terminalization (the census
branch) is gated on Colab session names and never visits
a local record. The specimen is
specimen-mining-peel3-20261201T032906Z: uploads
complete at 03:30:24Z, no .launched / root.pid /
output.log, the record still "starting" 3.5 h past its
own 3600 s timeout, attended the whole time.

The cure hooks the census branch's footprint test into
_local_reconcile for "starting" records: the local
adapter's confirm_launch decides — a footprint rescues
the record to "running", a readable absence settles it
failed / launch-lost once stale, an unreadable pass is
never a verdict. The staleness clock is the adaptation
the leg forces: launcher-side stamps only (started_at,
resumed_at, claim_adopted_at), never the attendance
stamps (last_evidence_at / collector_at) the reconcile
itself advances — a clock reading those could never
age, which is exactly how the specimen survived.

Drives sweep.py against a stub foundation rooted in a
tmp dir (test_settlement_evidenced's loader shape), with
the adapter patched at the sweep's own _adapter seam —
the adapter's confirm_launch mapping itself is pinned
in test_local_adapter.
"""

import json
import os
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

NOW = "2026-11-24T17:40:00+00:00"
PKG = "runner_local_starting_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
OLD = "2026-11-24T10:00:00+00:00"


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class _LeaseFoundation:
    ABSENT_CONFIRM_S = 900

    def clear_absent_stamp(self, repo, session):
        pass

    def absent_since(self, repo, session):
        return None

    def stamp_absent(self, repo, session, since, at):
        pass


class _LocalVenue:
    def __init__(self, readings):
        self._readings = readings

    def read_run_state(self, repo, rec, target=None):
        return self._readings[rec["run_id"]]


class _Lease:
    foundation = _LeaseFoundation()

    def __init__(self, readings):
        self.local_venue = _LocalVenue(readings)

    def live_sessions(self, colab, repo):
        return []


class _Reading:
    def __init__(self, reading):
        self._reading = reading

    def as_dict(self):
        return self._reading


class _FakeAdapter:
    """The local adapter's two seams the reconcile reads,
    both scripted: confirm_launch (the footprint verdict)
    and read_run (the container reading). Confirm calls
    are counted, so a test can pin that a non-"starting"
    record never enters the branch."""

    def __init__(self, verdict, reading, root_pid=None):
        self._verdict = verdict
        self._reading = reading
        self._root_pid = root_pid
        self.confirm_calls = 0

    def confirm_launch(self, rec, target=None):
        self.confirm_calls += 1
        return {"verdict": self._verdict, "root_pid": self._root_pid}

    def read_run(self, rec, target=None):
        return _Reading(self._reading)


def load_sweep(runs: Path, var: Path, readings):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: NOW
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.colab = None
    foundation.json_object_from_output = _json_object_from_output
    foundation.lease = _Lease(readings)
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module(f"{PKG}.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module(f"{PKG}.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    load_module(f"{PKG}.reader", REPO / "sync" / "runner" / "reader.py", register=True)
    return load_module(f"{PKG}.sweep", REPO / "sync" / "runner" / "sweep.py", register=True)


def _store(runs: Path):
    return sys.modules["runner_local_starting_unit.records_store"].Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _starting_rec(run_id: str, started_at: str, **over) -> dict:
    rec = {"run_id": run_id, "job": "job", "venue": "local", "session": "local-fixture",
           "state": "starting", "started_at": started_at, "last_evidence_at": started_at,
           "timeout_s": 18000, "caller": "specimen", "detached_launch": True}
    rec.update(over)
    return rec


def test_absent_stale_starting_settles_despite_fresh_attendance(tmp_path):
    """The specimen's shape: started long past the
    stale-starting bound, the footprint pass reads a
    readable absence, and BOTH attendance stamps stand
    fresh (the reconcile has been attending it all
    along — last_evidence_at and collector_at at the
    wall clock's now, and the record file itself just
    planted). The settle must fire on the launcher-side
    clock alone: failed, launch_lost, the resume error
    in the census branch's form."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261124T100000Z"
    fresh = datetime.now(timezone.utc).isoformat()
    rec = _starting_rec(rid, OLD, last_evidence_at=fresh, collector_at=fresh)
    _plant(runs, rec)
    fake = _FakeAdapter("absent", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert fake.confirm_calls == 1
    assert finding is not None and finding["run_id"] == rid
    assert "launch-lost" in finding["action"]
    after = _read(runs, rid)
    assert after["state"] == "failed"
    assert after["launch_lost"] is True
    assert "record still 'starting'" in after["error"]
    assert "min after its start" in after["error"]
    assert f"--resume {rid}" in after["error"]


def test_footprint_rescues_starting_to_running(tmp_path):
    """The launch did land — the dispatch died after
    starting the payload but before its own save read
    the pid back. The footprint verdict rescues the
    record even at stale age: the pid is adopted, the
    state moves to "running" with the launch confirmed,
    and the same pass's reading handling then governs
    it (here: a running reading freshens its evidence)."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261124T100000Z"
    _plant(runs, _starting_rec(rid, OLD))
    fake = _FakeAdapter("footprint", {"reading": "running"}, root_pid=4242)
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is None
    after = _read(runs, rid)
    assert after["state"] == "running"
    assert after["root_pid"] == 4242
    assert after["launch_confirmed_at"] == NOW
    assert after["last_evidence_at"] == NOW


def test_absent_young_starting_untouched(tmp_path):
    """A launch still landing: the footprint pass reads
    absence (no marker yet) but the record is inside
    the stale-starting bound, so the branch settles
    nothing — the record stands at "starting" and the
    ordinary evidence handling freshens it, exactly as
    before the cure."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261124T100000Z"
    young = datetime.now(timezone.utc).isoformat()
    _plant(runs, _starting_rec(rid, young))
    fake = _FakeAdapter("absent", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is None
    after = _read(runs, rid)
    assert after["state"] == "starting"
    assert "launch_lost" not in after
    assert after["last_evidence_at"] == NOW


def test_unknown_verdict_and_missing_adapter_leave_starting_untouched(tmp_path):
    """An unreadable footprint pass is never a verdict,
    and neither is an unavailable adapter: at stale age
    both leave the record exactly as the pre-cure
    reconcile did — standing at "starting", its
    evidence freshened by the container read."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    rid_unknown = "job-local-unknown-20261124T100000Z"
    rid_noadapter = "job-local-noadapter-20261124T100000Z"
    sweep = load_sweep(runs, var, {rid_noadapter: {"reading": "running"}})
    _plant(runs, _starting_rec(rid_unknown, OLD))
    fake = _FakeAdapter("unknown", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    assert sweep._local_reconcile(_read(runs, rid_unknown)) is None
    after = _read(runs, rid_unknown)
    assert after["state"] == "starting" and "launch_lost" not in after
    assert after["last_evidence_at"] == NOW
    # Adapter unavailable: the reconcile degrades to the
    # lease leg's reading, the branch takes no action.
    _plant(runs, _starting_rec(rid_noadapter, OLD))
    sweep._adapter = lambda venue: None
    assert sweep._local_reconcile(_read(runs, rid_noadapter)) is None
    after = _read(runs, rid_noadapter)
    assert after["state"] == "starting" and "launch_lost" not in after
    assert after["last_evidence_at"] == NOW


def test_non_starting_record_never_enters_the_branch(tmp_path):
    """The starting branch is for "starting" records only:
    a launched record — running, with its launch confirmed
    (the stamp that also gates it out of the stale-running
    rescue, the running state's own branch) — takes the
    ordinary reading handling without the footprint pass
    ever running: its confirm seam is never called, however
    stale it is and whatever the verdict would have been."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {})
    rid = "job-local-20261124T100000Z"
    rec = _starting_rec(rid, OLD, state="running", launch_confirmed_at=OLD)
    _plant(runs, rec)
    fake = _FakeAdapter("absent", {"reading": "running"})
    sweep._adapter = lambda venue: fake
    finding = sweep._local_reconcile(_read(runs, rid))
    assert finding is None
    assert fake.confirm_calls == 0
    after = _read(runs, rid)
    assert after["state"] == "running"
    assert after["last_evidence_at"] == NOW
