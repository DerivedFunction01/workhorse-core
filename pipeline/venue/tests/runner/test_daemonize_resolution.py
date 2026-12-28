"""The daemonize pre-claim's manifest resolution: both
adapter trees, through the entry classification's own rule.

The defect: dispatch's --daemonize branch resolved the
job manifest under the Colab tree alone (foundation.JOBS).
A local-only job could not daemonize at all — the
pre-claim refused "no job manifest at adapters/colab/
jobs/…" — and a name both trees hold claimed against the
Colab manifest: specimen-mining-peel4's daemonize
attempt (record …T071821Z) claimed venue "colab" over
work that is local, and no execution ever followed. The
venue stamp compounded it: pre_claim stamped no venue,
so the record machinery's default — this package's own
kind, "colab" — landed on every claim regardless of the
job's kind.

These pins drive dispatch.launch's daemonize branch
against a stub foundation rooted in a tmp repo laid out
as adapters/{local,colab}/jobs, with the child's spawn
faked at claims.subprocess.Popen: the resolution, the
preflight validation over the RESOLVED manifest (each
test's unchosen twin is shape-invalid, so validating the
wrong tree refuses), the claimed record's venue, and
the neither-tree refusal writing no record.
"""

import importlib.util
import json
import subprocess
import sys
import types
from datetime import datetime
from pathlib import Path
from unittest import mock

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

# The real env home, loaded by path: the production
# foundation binds env the same way.
@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _real_env():
    spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", REPO / "env.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


STARTED = "2026-12-01T07:18:21+00:00"
FAKE_PID = 424242
# The shape-invalid twin: a dict-form uploads entry — the
# preflight's own refusal specimen. A manifest carrying it
# can never be the validated one in a passing test.
INVALID_UPLOADS = [{"path": "var/x.sh", "dest": "x.sh"}]


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


# The lease seam's caller resolution, absent-claim case:
# no claim presented resolves to None (unattributed).
def _resolve_caller(repo, flag=None, env=None):
    if flag is not None or env is not None:
        raise AssertionError("a presented claim is outside this harness")
    return None


# The lease core's load_config, mirrored: the repo's
# config/lease.json, defaulting to disabled.
def _load_config(repo):
    try:
        return json.loads((Path(repo) / "config" / "lease.json").read_text())
    except (OSError, ValueError):
        return {"enabled": False}


def load_dispatch(repo_root: Path):
    """Load dispatch + its real resolution/claims/records
    leaves under a stub package: the foundation rooted at
    the tmp repo, and inert stubs for the sibling leaves
    the daemonize branch never calls (execute, launch,
    pull, replace, venue_actuate)."""
    package = types.ModuleType("runner_daemonize_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_daemonize_unit"] = package
    foundation = types.ModuleType("runner_daemonize_unit.foundation")
    foundation.REPO = repo_root
    foundation.env = _real_env()
    foundation.RUNS = repo_root / "results" / "runs"
    foundation.RUNS_DB = repo_root / "results" / "runs.db"
    foundation.JOBS = repo_root / "adapters" / "colab" / "jobs"
    foundation.LOCAL_JOBS = repo_root / "adapters" / "local" / "jobs"
    foundation.TOKEN = repo_root / "token"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = None
    foundation.colab_bin = lambda: "/stub/bin/colab"
    foundation.boot_id = lambda: "daemonize-boot"
    foundation.lease = types.SimpleNamespace(
        resolve_caller=_resolve_caller, load_config=_load_config)
    foundation.mirror = lambda op: None
    # The real foundation binds the real registry module
    # (foundation.repo_registry = _load.sync("repo_registry"));
    # the stub binds the same module, loaded by path.
    foundation.repo_registry = load_module(
        "repo_registry_daemonize", REPO / "sync" / "repo_registry.py")
    sys.modules["runner_daemonize_unit.foundation"] = foundation

    def close_launch_failure(rec, error, leg):
        # dispatch imports this name from the execute leaf
        # at load, so the stub surface carries it even
        # though the daemonize branch never calls it: the
        # real helper's semantics over this harness's real
        # records leaf, resolved at call time (the stub
        # registers before records loads) — mark_terminal,
        # then the consumption stamp.
        records = sys.modules["runner_daemonize_unit.records"]
        records.mark_terminal(rec, "failed", error=error)
        records.stamp_consumption(
            rec,
            f"closed by venue-runner: launch failure delivered to caller "
            f"{rec.get('caller')} at dispatch; no payload ran "
            f"(outcome_class {rec.get('outcome_class') or 'launch'}; leg: {leg})",
            collector=rec.get("caller"))

    for leaf, attrs in (
        ("execute", {"execute": None, "close_launch_failure": close_launch_failure}),
        ("launch", {"build_seed_ctx": None, "orphan_notes": None, "transport_setup": None}),
        ("pull", {"normalize_manifest_outputs": None}),
        ("replace", {"acquire_session": None, "record_pin": None}),
        ("venue_actuate", {"load_state": None, "saturation_refusal": None, "share_for": None, "divided_share": None}),
    ):
        stub = types.ModuleType(f"runner_daemonize_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_daemonize_unit.{leaf}"] = stub
    load_module("runner_daemonize_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module("runner_daemonize_unit.entry_dispatch", REPO / "sync" / "runner" / "entry_dispatch.py", register=True)
    claims = load_module("runner_daemonize_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    dispatch = load_module("runner_daemonize_unit.dispatch", REPO / "sync" / "runner" / "dispatch.py", register=True)
    return dispatch, claims


def _manifest(tree_root: Path, name: str, manifest: dict, script: bool = True):
    job_dir = tree_root / name
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(json.dumps(manifest))
    if script:
        (job_dir / "run.sh").write_text("#!/bin/sh\n")


def _local_manifest(name):
    # The local form's declaration: manifest-relative script.
    return {"name": name, "venue": "local", "script": "run.sh", "uploads": [],
            "footprint": {"workers": 1}, "heartbeat": "hb.txt"}


def _colab_manifest(repo_root: Path, name):
    # The Colab form's declaration: venue-root script path,
    # as the production manifests name it.
    return {"name": name, "venue": "colab",
            "script": f"adapters/colab/jobs/{name}/run.sh", "uploads": [],
            "footprint": {"workers": 1}, "heartbeat": "hb.txt", "timeout_s": 180,
            "results": {"route": "pull"}}


class _FakeProc:
    pid = FAKE_PID


def _daemonize(dispatch, claims, monkeypatch, job_name):
    """Run the daemonize branch with the child's spawn
    faked; returns (exit code, popen calls)."""
    monkeypatch.delenv("VENUE_RUN_DAEMON_CHILD", raising=False)
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return _FakeProc()

    fake_subprocess = types.SimpleNamespace(
        Popen=fake_popen, STDOUT=subprocess.STDOUT, DEVNULL=subprocess.DEVNULL)
    with mock.patch.object(claims, "subprocess", fake_subprocess):
        rc = dispatch.launch([job_name, "--daemonize"])
    return rc, calls


def _read(repo_root: Path, run_id: str) -> dict:
    store = sys.modules["runner_daemonize_unit.records_store"].Store(
        repo_root / "results" / "runs.db")
    return store.read(run_id)


def _claimed_record(repo_root: Path, printed: str) -> dict:
    run_id = json.loads(printed)["run_id"]
    store = sys.modules["runner_daemonize_unit.records_store"].Store(
        repo_root / "results" / "runs.db")
    return store.read(run_id)


def test_local_only_job_daemonizes_against_its_local_manifest(tmp_path, capsys, monkeypatch):
    repo_root = tmp_path / "repo"
    name = "local-only-job"
    _manifest(repo_root / "adapters" / "local" / "jobs", name, _local_manifest(name))
    dispatch, claims = load_dispatch(repo_root)
    rc, calls = _daemonize(dispatch, claims, monkeypatch, name)
    assert rc == 0
    out = capsys.readouterr().out
    rec = _claimed_record(repo_root, out)
    assert rec["state"] == "claiming"
    assert rec["claim_by"] == "daemonize-parent"
    # The claim carries the resolved kind, not the record
    # machinery's package default.
    assert rec["venue"] == "local"
    assert rec["daemon_child_pid"] == FAKE_PID
    assert len(calls) == 1
    argv, kwargs = calls[0]
    assert argv[1].endswith("venue-run")
    assert argv[2] == name
    assert kwargs["env"]["VENUE_RUN_ID"] == rec["run_id"]


def test_both_trees_local_declared_daemonizes_against_the_local_manifest(tmp_path, capsys, monkeypatch):
    """The peel4 case: a name in both trees whose local
    manifest declares "local" claims against the LOCAL
    manifest — the Colab twin is shape-invalid, so
    validating it would refuse the fire (exit 1)."""
    repo_root = tmp_path / "repo"
    name = "both-trees-job"
    _manifest(repo_root / "adapters" / "local" / "jobs", name, _local_manifest(name))
    _manifest(repo_root / "adapters" / "colab" / "jobs", name,
              {"name": name, "venue": "colab", "uploads": INVALID_UPLOADS}, script=False)
    dispatch, claims = load_dispatch(repo_root)
    rc, calls = _daemonize(dispatch, claims, monkeypatch, name)
    assert rc == 0
    rec = _claimed_record(repo_root, capsys.readouterr().out)
    assert rec["venue"] == "local"
    assert len(calls) == 1


def test_both_trees_colab_declared_still_resolves_colab(tmp_path, capsys, monkeypatch):
    """The unchanged half: a name in both trees whose
    Colab manifest declares "colab" (the local twin
    declares nothing) resolves Colab exactly as before —
    the local twin is shape-invalid, so validating it
    would refuse the fire."""
    repo_root = tmp_path / "repo"
    name = "colab-declared-job"
    _manifest(repo_root / "adapters" / "local" / "jobs", name,
              {"name": name, "uploads": INVALID_UPLOADS}, script=False)
    _manifest(repo_root / "adapters" / "colab" / "jobs", name, _colab_manifest(repo_root, name))
    dispatch, claims = load_dispatch(repo_root)
    rc, calls = _daemonize(dispatch, claims, monkeypatch, name)
    assert rc == 0
    rec = _claimed_record(repo_root, capsys.readouterr().out)
    assert rec["venue"] == "colab"
    assert len(calls) == 1


def test_neither_tree_refuses_truthfully_and_writes_no_record(tmp_path, capsys, monkeypatch):
    repo_root = tmp_path / "repo"
    name = "ghost-job"
    _manifest(repo_root / "adapters" / "local" / "jobs", "other-job", _local_manifest("other-job"))
    _manifest(repo_root / "adapters" / "colab" / "jobs", "other-job", _colab_manifest(repo_root, "other-job"))
    dispatch, claims = load_dispatch(repo_root)
    rc, calls = _daemonize(dispatch, claims, monkeypatch, name)
    assert rc == 2
    err = capsys.readouterr().err
    assert "no job manifest" in err
    assert name in err
    assert "neither adapter tree" in err
    store = sys.modules["runner_daemonize_unit.records_store"].Store(
        repo_root / "results" / "runs.db")
    assert list(store.iter_all()) == []
    assert calls == []


def test_pre_claim_stamps_the_passed_venue_over_the_record_default(tmp_path):
    """The derivation pin: an unstamped claim takes the
    record machinery's default venue (the stub foundation's
    "test-venue", standing in for the package's "colab");
    a passed venue — the parent's resolved kind — is what
    the claim carries."""
    repo_root = tmp_path / "repo"
    _dispatch, claims = load_dispatch(repo_root)
    stamped = claims.pre_claim("job", "job-20261201T071821Z", None, None, venue="local")
    assert stamped["venue"] == "local"
    on_disk = _read(repo_root, "job-20261201T071821Z")
    assert on_disk["venue"] == "local"
    unstamped = claims.pre_claim("job", "job-20261201T071822Z", None, None)
    assert unstamped["venue"] == "test-venue"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
