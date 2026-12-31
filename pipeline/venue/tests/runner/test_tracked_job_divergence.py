import importlib.util
"""The tracked-state guard (claims.load_manifest /
diverged_job_files): a dispatch may not execute a tracked
job whose working-tree files diverge from their committed
state.

The incident these pins hold: three union-gate dispatches
executed a run.sh hardcoding another union, because the
generic job's tracked files stood modified in the main
checkout and the local runner executes the job from the
checkout. The guard refuses at the one load every dispatch
passes — modified, staged, deleted, or renamed tracked
files refuse naming the job and the files; a clean tracked
job and an untracked (authoring-form) job load normally;
an untracked file the manifest itself ships refuses,
while an undeclared untracked sibling does not; a
declared file provisioned untracked from a tracked
<name>.example seed loads (the repo's seeding form); and
the poll verb's non-executing load opts out by name.

The claims module loads through the same stub foundation
as test_manifest_load.py; the job trees stand in scratch
git repos under tmp_path.
"""

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest
import testsupport

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-02T14:30:00+00:00"
IDENT = ["-c", "user.name=T", "-c", "user.email=t@t"]


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def load_claims(runs: Path):
    package = types.ModuleType("runner_divergence_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_divergence_unit"] = package
    foundation = types.ModuleType("runner_divergence_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STARTED
    foundation.epoch = lambda value: None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules["runner_divergence_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_divergence_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    return load_module("runner_divergence_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *IDENT, *args],
                   check=True, capture_output=True, text=True)


def init_repo(root: Path) -> Path:
    return testsupport.synthetic_repo_at(root)


def write_job(repo: Path, name: str = "demo", manifest=None, files=None) -> Path:
    job_dir = repo / "adapters" / "local" / "jobs" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    body = {"script": "run.sh"} if manifest is None else manifest
    (job_dir / "job.json").write_text(json.dumps(body))
    (job_dir / "run.sh").write_text("#!/bin/sh\ntrue\n")
    for rel, text in (files or {}).items():
        target = job_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return job_dir


def commit_all(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "one")


@pytest.fixture()
def claims(tmp_path):
    return load_claims(tmp_path / "runs")


def test_modified_tracked_script_refuses(claims, tmp_path):
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo)
    commit_all(repo)
    (job_dir / "run.sh").write_text("#!/bin/sh\n# checkout edit\nexit 9\n")
    with pytest.raises(claims.JobDiverged) as caught:
        claims.load_manifest(job_dir / "job.json")
    message = str(caught.value)
    assert "demo" in message and "run.sh" in message and "modified" in message
    assert caught.value.missing is False
    assert ("run.sh", "modified") in caught.value.diverged


def test_staged_modification_refuses(claims, tmp_path):
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo)
    commit_all(repo)
    (job_dir / "job.json").write_text(json.dumps({"script": "run.sh", "caller": "other"}))
    git(repo, "add", "adapters/local/jobs/demo/job.json")
    with pytest.raises(claims.JobDiverged) as caught:
        claims.load_manifest(job_dir / "job.json")
    assert "job.json" in str(caught.value)


def test_deleted_tracked_file_refuses(claims, tmp_path):
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo, files={"helper.py": "print('help')\n"})
    commit_all(repo)
    (job_dir / "helper.py").unlink()
    with pytest.raises(claims.JobDiverged) as caught:
        claims.load_manifest(job_dir / "job.json")
    assert ("helper.py", "deleted") in caught.value.diverged


def test_clean_tracked_job_loads(claims, tmp_path):
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo)
    commit_all(repo)
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_untracked_job_dir_loads(claims, tmp_path):
    repo = init_repo(tmp_path / "tree")
    # A tracked neighbour, so the tree is a real worktree
    # whose other content stands committed.
    write_job(repo, name="committed")
    commit_all(repo)
    job_dir = write_job(repo, name="authored")
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_untracked_declared_upload_refuses(claims, tmp_path):
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo, manifest={"script": "run.sh", "uploads": ["data.bin"]})
    commit_all(repo)
    (job_dir / "data.bin").write_bytes(b"payload")
    with pytest.raises(claims.JobDiverged) as caught:
        claims.load_manifest(job_dir / "job.json")
    assert "data.bin" in str(caught.value)
    assert "untracked" in str(caught.value)


def test_untracked_declared_upload_with_tracked_example_loads(claims, tmp_path):
    """The provisioning form (the gate-wrap example job's
    shape): a tracked <name>.example seed, its instance
    provisioned untracked — the declared file's untracked
    standing is by design and the job loads."""
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(
        repo,
        manifest={"script": "run.sh", "uploads": ["data.bin"]},
        files={"data.bin.example": "the seed form\n"})
    commit_all(repo)
    (job_dir / "data.bin").write_bytes(b"provisioned instance")
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_untracked_declared_upload_with_untracked_example_refuses(claims, tmp_path):
    """An untracked .example proves nothing: with both the
    declared file and its would-be seed uncommitted, the
    refusal stands."""
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo, manifest={"script": "run.sh", "uploads": ["data.bin"]})
    commit_all(repo)
    (job_dir / "data.bin").write_bytes(b"payload")
    (job_dir / "data.bin.example").write_text("uncommitted seed\n")
    with pytest.raises(claims.JobDiverged) as caught:
        claims.load_manifest(job_dir / "job.json")
    assert "data.bin" in str(caught.value)


def test_untracked_undeclared_sibling_loads(claims, tmp_path):
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo)
    commit_all(repo)
    (job_dir / "notes.txt").write_text("scratch notes\n")
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_union_gate_shape_refuses(claims, tmp_path):
    """The incident's own shape: the real union-gate job's
    files, committed into a scratch repo, then run.sh
    overwritten with a baked instance naming another
    union's work — the dispatch refuses, naming the job
    and run.sh. The real tree is read, never written."""
    real_dir = REPO / "adapters" / "local" / "jobs" / "union-gate"
    repo = init_repo(tmp_path / "tree")
    job_dir = repo / "adapters" / "local" / "jobs" / "union-gate"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_bytes((real_dir / "job.json").read_bytes())
    (job_dir / "run.sh").write_bytes((real_dir / "run.sh").read_bytes())
    commit_all(repo)
    (job_dir / "run.sh").write_text(
        "#!/usr/bin/env bash\n"
        "# baked instance: a clone of build/reconcile-items-manifest\n"
        "check.py venue && check.py scheduling\n")
    with pytest.raises(claims.JobDiverged) as caught:
        claims.load_manifest(job_dir / "job.json")
    message = str(caught.value)
    assert "union-gate" in message and "run.sh" in message


def test_opt_out_load_reads_a_diverged_job(claims, tmp_path):
    """The poll verb's form: a non-executing load opts out
    by name, so a job edited after its launch still reads
    for the run's collection."""
    repo = init_repo(tmp_path / "tree")
    job_dir = write_job(repo)
    commit_all(repo)
    (job_dir / "run.sh").write_text("#!/bin/sh\n# edited after launch\ntrue\n")
    job = claims.load_manifest(job_dir / "job.json", check_tracked_state=False)
    assert job["script"] == "run.sh"


def test_job_outside_a_worktree_loads(claims, tmp_path):
    job_dir = tmp_path / "loose" / "demo"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps({"script": "run.sh"}))
    (job_dir / "run.sh").write_text("#!/bin/sh\ntrue\n")
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"
