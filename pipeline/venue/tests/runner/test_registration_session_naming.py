"""Registration session naming at the claim (machinery
item 10): a claim registers its run on the lease of the
session it just adopted — never on whichever lease was
most recently used.

The specimen (gate-a-20260101T000002Z):
a gate fire's claim adopted the renewed teal session while
hazel's lease was the most recently used; the claim-time
registration call named no session, so the lease's job
resolution — the record already tracking the run, else the
most recently used lease — landed the registration on
hazel's record. Teal's lease stood empty, its sampler face
truthfully read idle under a live tenant, and hazel carried
a phantom registration. The basis was cured by hand (the
registration moved to teal's record, the phantom removed);
this specimen pins the code cure: both claim paths — the
solo dispatch and the envelope leg — pass the adopted
session to the registration call.

The drives run the real dispatch / colab_envelope modules
against the parity harness's stub foundation, with one
difference from the parity file: the lease seam's job
verbs delegate to the REAL lease package (its records and
endings over the scratch repo), and two lease records
stand planted — the adopted session's, and another
lease's with the newest last_used_at, the standing
condition at the specimen's claim. Pre-cure, the unnamed
call registers on the recent lease and both cases fail;
cured, the run stands on the adopted session's record and
the recent lease's jobs list does not gain it.
"""

import importlib
import importlib.util
import json
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_lease, load_module  # noqa: E402

import pytest  # noqa: E402

lease_pkg = load_lease("lease", register=True)
lease_records = importlib.import_module("lease.core.records")
lease_endings = importlib.import_module("lease.lifecycle.endings")

STARTED = "2026-12-09T11:36:00+00:00"
ADOPTED = "velvet-ridge-54-r1000000054"
RECENT = "sable-dune-23-r1000000023"
JOB = "reg-job"
ENVELOPE = "reg-envelope"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class RegistrationLease:
    """The lease seams the claim paths consult, with the
    job verbs delegated to the real lease package: the
    registration leg runs production resolution and
    records, so an unnamed call lands where the real
    machinery would put it."""

    def default_shape(self, repo):
        return "cpu-highram"

    def caller_claim_error(self, repo, flag=None, env=None):
        return None

    def resolve_caller(self, repo, flag=None, env=None):
        return flag or "test-caller"

    def load_config(self, repo):
        return {"enabled": True}

    def catalog_shapes(self, repo, colab):
        return {"cpu-highram": {"cores": 4}}

    def touch_job(self, repo, run_id, session=None):
        lease_endings.touch_job(repo, run_id, session=session)

    def finish_job(self, repo, run_id, session=None):
        lease_endings.finish_job(repo, run_id, session=session)

    def append_launch_outcome(self, repo, session, kind, ok, detail):
        pass


def _load(repo_root: Path, execute_calls: list, session: str):
    """dispatch + colab_envelope and their real records /
    claims / entry / manifest / venue_actuate leaves under
    a stub package, the parity harness's form: the
    foundation rooted at the tmp repo, the registration
    lease above, inert stubs for the sibling leaves the
    claim paths hand off to (execute, launch setup, pull
    normalize, replace's acquire)."""
    package = types.ModuleType("runner_reg_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_reg_unit"] = package
    foundation = types.ModuleType("runner_reg_unit.foundation")
    foundation.REPO = repo_root
    foundation.RUNS = repo_root / "results" / "runs"
    foundation.RUNS_DB = repo_root / "results" / "runs.db"
    foundation.JOBS = repo_root / "adapters" / "colab" / "jobs"
    foundation.LOCAL_JOBS = repo_root / "adapters" / "local" / "jobs"
    foundation.TOKEN = repo_root / "token"
    foundation.VENUE = "colab"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "usage", "")
    foundation.colab_bin = lambda: "/stub/bin/colab"
    foundation.lease = RegistrationLease()
    foundation.mirror = lambda op: None
    # The real foundation binds the real registry module
    # (foundation.repo_registry = _load.sync("repo_registry"));
    # the stub binds the same module, loaded by path — a None
    # here reads as an unreadable registry at the fire legs.
    foundation.repo_registry = load_module(
        "repo_registry_reg", REPO / "sync" / "repo_registry.py")
    sys.modules["runner_reg_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod

    def acquire_session(rec, shape_id, caller, pin_session, window_floor_s, resume):
        return {"action": "adopted", "record": {"session": session}}

    def close_launch_failure(rec, error, leg):
        records = sys.modules["runner_reg_unit.records"]
        records.mark_terminal(rec, "failed", error=error)
        records.stamp_consumption(
            rec,
            f"closed by venue-runner: launch failure delivered to caller "
            f"{rec.get('caller')} at dispatch; no payload ran "
            f"(outcome_class {rec.get('outcome_class') or 'launch'}; leg: {leg})",
            collector=rec.get("caller"))

    for leaf, attrs in (
        ("execute", {"execute": lambda ctx: execute_calls.append(ctx) or 0,
                     "close_launch_failure": close_launch_failure}),
        ("launch", {"build_seed_ctx": lambda *a: (None, None), "orphan_notes": lambda *a: [], "transport_setup": lambda rec, job, seed_ctx: ({"kind": "bundle"}, None, None)}),
        ("pull", {"normalize_manifest_outputs": lambda job: None}),
        ("replace", {"acquire_session": acquire_session, "record_pin": lambda rec: None}),
    ):
        stub = types.ModuleType(f"runner_reg_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_reg_unit.{leaf}"] = stub
    # The real leaves re-load and re-register on every call:
    # records and venue_actuate bind the stub foundation at
    # import, so a copy left in sys.modules by an earlier
    # load would read and write an earlier test's repo.
    for leaf in ("records", "manifest_shape", "venue_actuate", "entry_dispatch", "claims"):
        load_module(f"runner_reg_unit.{leaf}", REPO / "sync" / "runner" / f"{leaf}.py", register=True)
    dispatch = load_module("runner_reg_unit.dispatch", REPO / "sync" / "runner" / "dispatch.py", register=True)
    envelope = load_module("runner_reg_unit.colab_envelope", REPO / "sync" / "runner" / "colab_envelope.py", register=True)
    return dispatch, envelope


def _plant_job(repo_root: Path):
    job_dir = repo_root / "adapters" / "colab" / "jobs" / JOB
    job_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"name": JOB, "venue": "colab",
                "script": f"adapters/colab/jobs/{JOB}/run.sh", "uploads": [],
                "shape": "cpu-highram", "timeout": 180,
                "footprint": {"workers": 1}, "heartbeat": "hb.txt",
                "results": {"route": "pull"}}
    (job_dir / "job.json").write_text(json.dumps(manifest))
    (job_dir / "run.sh").write_text("#!/bin/sh\n")
    (repo_root / "token").write_text("x")


def _plant_leases(var_dir: Path):
    """Two lease records on disk: the adopted session's,
    and the other lease's carrying the newest last_used_at
    — the standing condition at the specimen's claim, where
    the unnamed resolution's fallback points at the other
    lease."""
    var_dir.mkdir(parents=True, exist_ok=True)
    for session, caller, used_at in (
        (ADOPTED, "panel", "2026-12-09T10:00:00+00:00"),
        (RECENT, "results-program", "2026-12-09T11:30:00+00:00"),
    ):
        rec = {"session": session, "venue": "colab", "caller": caller,
               "shape": "cpu-highram", "jobs": [],
               "acquired_at": "2026-12-09T09:00:00+00:00",
               "last_used_at": used_at}
        (var_dir / f"lease-{session}.json").write_text(json.dumps(rec))


def _saved_jobs(repo_root: Path, session: str):
    rec = lease_records.load_record(repo_root, session)
    assert rec is not None, session
    return list(rec.get("jobs") or [])


def _only_run_id(repo_root: Path) -> str:
    store = sys.modules["runner_reg_unit.records_store"].Store(
        repo_root / "results" / "runs.db")
    records = list(store.iter_all())
    assert len(records) == 1, records
    return records[0]["run_id"]


def _setup(tmp_path, monkeypatch, execute_calls):
    repo_root = tmp_path / "repo"
    _plant_job(repo_root)
    _plant_leases(tmp_path / "var")
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "var"))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    monkeypatch.delenv("VENUE_CALLER", raising=False)
    monkeypatch.delenv("VENUE_RUN_DAEMON_CHILD", raising=False)
    dispatch, envelope = _load(repo_root, execute_calls, ADOPTED)
    return dispatch, envelope, repo_root


def test_solo_claim_registers_on_the_adopted_session_not_the_recent_lease(tmp_path, monkeypatch):
    execute_calls = []
    dispatch, _envelope, repo_root = _setup(tmp_path, monkeypatch, execute_calls)
    assert dispatch.launch([JOB]) == 0
    assert len(execute_calls) == 1
    run_id = _only_run_id(repo_root)
    assert _saved_jobs(repo_root, ADOPTED) == [run_id]
    assert _saved_jobs(repo_root, RECENT) == []


def test_envelope_claim_registers_on_the_adopted_session_not_the_recent_lease(tmp_path, monkeypatch):
    execute_calls = []
    _dispatch, envelope, repo_root = _setup(tmp_path, monkeypatch, execute_calls)
    facts = {"name": ENVELOPE, "spec": {}, "shape_id": "cpu-highram",
             "caller": "test-caller", "timeout_s": 180,
             "constituents": [{"name": JOB}], "budget": 100, "fraction": 0.5}
    # The composed per-job entry envelope_dispatch hands
    # launch_grouped: the manifest, its declaration index,
    # and its division's env stamps (a sole constituent
    # carries the envelope's whole share).
    jobs = [{"name": JOB, "index": 0, "script_name": "run.sh",
             "script": b"#!/bin/sh\n", "job": {}, "uploads": [],
             "stamps": {"workers": 1, "thread_share": 1, "pool_cap": 1}}]
    assert envelope.launch_grouped(facts, jobs) == 0
    assert len(execute_calls) == 1
    run_id = _only_run_id(repo_root)
    assert run_id.startswith(ENVELOPE)
    assert _saved_jobs(repo_root, ADOPTED) == [run_id]
    assert _saved_jobs(repo_root, RECENT) == []
