"""Pass parity for the sweep and pull store walks
(step 4, lane A): the same fixture store yields the
same findings under the file backend and the database
backend, through the records layer's pass iterator."""

import importlib.util
import json
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402


def _env_home():
    spec = importlib.util.spec_from_file_location(
        "parity_venue_env", REPO / "env.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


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

    def __init__(self, live, readings):
        self._live = live
        self.local_venue = _LocalVenue(readings)

    def live_sessions(self, colab, repo):
        if self._live is None:
            return None
        return [{"session": s} for s in self._live]


def _load(pkg, runs, var, live, readings):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(pkg)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[pkg] = package
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: datetime.now(timezone.utc).isoformat()
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: (
        datetime.fromisoformat(str(v)).timestamp() if v else None)
    foundation.colab = None
    foundation.json_object_from_output = _json_object_from_output
    foundation.lease = _Lease(live, readings)
    foundation.env = _env_home()
    foundation.JOBS = runs.parent / "jobs"
    foundation.transfer = None
    sys.modules[f"{pkg}.foundation"] = foundation
    records = load_module(
        f"{pkg}.records", REPO / "sync" / "runner" / "records.py",
        register=True)
    load_module(f"{pkg}.claims", REPO / "sync" / "runner" / "claims.py",
                register=True)
    load_module(f"{pkg}.reader", REPO / "sync" / "runner" / "reader.py",
                register=True)
    sweep = load_module(
        f"{pkg}.sweep", REPO / "sync" / "runner" / "sweep.py",
        register=True)
    pull = load_module(
        f"{pkg}.pull", REPO / "sync" / "runner" / "pull.py",
        register=True)
    return records, sweep, pull


def _plant(records, recs, backend, monkeypatch):
    if backend == "db":
        monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    else:
        monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
    for rec in recs:
        records.save_record(dict(rec))


def _both(tmp_path, live, readings, recs, monkeypatch):
    out = {}
    for backend in ("file", "db"):
        root = tmp_path / backend
        runs = root / "runs"
        runs.mkdir(parents=True)
        loaded = _load(f"runner_parity_{backend}_unit", runs,
                       root / "var", live, readings)
        _plant(loaded[0], recs, backend, monkeypatch)
        out[backend] = loaded
    return out


def _ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat()


def test_never_evidenced_pass_parity(tmp_path, monkeypatch):
    rid = "job-20261228T000000Z"
    recs = [{
        "run_id": rid, "job": "job", "venue": "colab",
        "session": "sess-1", "state": "running",
        "started_at": _ago(hours=3),
        "last_evidence_at": _ago(hours=2),
        "collector_at": _ago(hours=2, minutes=30),
        "timeout_s": 600, "caller": "specimen",
    }, {
        "run_id": "job-20261228T000100Z", "job": "job",
        "venue": "colab", "session": "sess-1", "state": "running",
        "started_at": _ago(hours=3),
        "timeout_s": 600, "caller": "specimen",
    }]
    recs[1]["last_evidence_at"] = recs[1]["started_at"]
    results = {}
    for backend, (records, sweep, _pull) in _both(
            tmp_path, [], {}, recs, monkeypatch).items():
        if backend == "db":
            monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
        else:
            monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
        sweep._colab_reading = lambda rec: {"reading": "unknown"}
        seen = [sweep.terminal_stale_never_evidenced()
                for _ in range(3)]
        final = records.load_run_record(rid)
        results[backend] = (
            [[f["run_id"] for f in step] for step in seen],
            final["state"], "bound 3" in final["error"])
    assert results["file"] == results["db"]
    assert results["file"] == ([[], [], [rid]], "failed", True)


def test_orphan_sweep_parity(tmp_path, monkeypatch):
    local_id = "job-20261228T001000Z"
    recs = [{
        "run_id": local_id, "job": "job", "venue": "local",
        "session": "sess-l", "state": "running",
        "started_at": _ago(minutes=10),
        "last_evidence_at": _ago(minutes=10),
        "timeout_s": 18000, "caller": "specimen",
    }, {
        "run_id": "job-20261228T001100Z", "job": "job",
        "venue": "colab", "session": "sess-gone", "state": "running",
        "started_at": _ago(minutes=10),
        "last_evidence_at": _ago(minutes=10),
        "timeout_s": 18000, "caller": "specimen",
    }]
    readings = {local_id: {"reading": "running"}}
    results = {}
    for backend, (records, sweep, _pull) in _both(
            tmp_path, [], readings, recs, monkeypatch).items():
        if backend == "db":
            monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
        else:
            monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
        findings, live_ok = sweep.orphan_sweep()
        after = records.load_run_record(local_id)
        results[backend] = (
            findings, live_ok,
            after["last_evidence_at"] != recs[0]["last_evidence_at"])
    assert results["file"] == results["db"]
    assert results["file"] == ([], True, True)


def test_collect_candidates_parity_and_order(tmp_path, monkeypatch):
    def _rec(rid, hours, **kw):
        rec = {
            "run_id": rid, "job": "job", "venue": "colab",
            "session": "sess-1", "state": "polling",
            "started_at": _ago(hours=hours),
            "last_evidence_at": _ago(hours=hours),
            "collector_at": _ago(hours=hours),
            "detached_launch": True, "timeout_s": 18000,
            "caller": "specimen",
        }
        rec.update(kw)
        return rec

    recs = [
        _rec("job-20261228T003000Z", 1),
        _rec("job-20261228T001000Z", 3),
        _rec("job-20261228T002000Z", 2),
        _rec("job-20261228T004000Z", 0),
        _rec("job-20261228T005000Z", 4, detached_launch=False),
        _rec("job-20261228T006000Z", 5, state="complete",
             collected_at=_ago(hours=1)),
    ]
    results = {}
    for backend, (records, sweep, _pull) in _both(
            tmp_path, [], {}, recs, monkeypatch).items():
        if backend == "db":
            monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
        else:
            monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
        calls = []

        def _poll(run_id, _records=records, _calls=calls):
            _calls.append(run_id)
            rec = _records.load_run_record(run_id)
            _records.save_collector_evidence(rec, "collector-sweep")

        verbs = types.ModuleType(f"{sweep.__package__}.verbs")
        verbs.poll_run = _poll
        sys.modules[f"{sweep.__package__}.verbs"] = verbs
        summary = sweep.collect_stale_detached()
        results[backend] = (
            summary["checked"], summary["attended"],
            summary["finalized"], summary["errors"], calls)
    assert results["file"] == results["db"]
    stalest = ["job-20261228T001000Z", "job-20261228T002000Z",
               "job-20261228T003000Z"]
    assert results["file"] == (3, stalest, [], [], stalest)


def test_session_records_parity(tmp_path, monkeypatch):
    def _rec(rid, session, minutes):
        return {
            "run_id": rid, "job": "job", "venue": "colab",
            "session": session, "state": "running",
            "started_at": _ago(minutes=minutes),
            "last_evidence_at": _ago(minutes=minutes),
            "caller": "specimen",
        }

    recs = [
        _rec("run-a", "sess-1", 30),
        _rec("run-b", "sess-1", 20),
        _rec("run-c", "sess-2", 10),
    ]
    results = {}
    for backend, (_records, _sweep, pull) in _both(
            tmp_path, [], {}, recs, monkeypatch).items():
        if backend == "db":
            monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
        else:
            monkeypatch.delenv("VENUE_RUNS_BACKEND", raising=False)
        results[backend] = [
            r["run_id"] for r in pull._session_records("sess-1", "run-a")]
    assert results["file"] == results["db"] == ["run-b"]
