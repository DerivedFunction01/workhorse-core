import importlib.util
"""The seal-population guard (claims.load_manifest /
unsealed_job_files): a dispatch may not execute an
untracked job whose scripts stand in readable plaintext
in the served tree.

The population pin (test_sealed_jobs) states the rule
over the whole job population; this guard is its
enforcement at the one load every dispatch passes — an
untracked local job's plaintext scripts refuse naming
the job, the files, and the seal verb; an untracked
colab job's readable scripts refuse naming the strip
remedy, and stand once their read bits are stripped.
Tracked files are the repo's own source form and stand
outside the population on both trees; a job in the
sealed register is the seal machinery's jurisdiction,
not this guard's; a data file is not a script and never
refuses; the poll verb's non-executing load opts out by
the tracked-state flag's one name; and a manifest
standing outside the tree the claims instance serves
is outside the population entirely.

The claims module loads through a stub foundation in
the test_manifest_load harness form, with one
difference that is the guard's own definition: the
foundation's REPO is the scratch tree the test builds,
so the claims instance serves that tree — its register
and key live in the scratch var store, and its job
trees are the population under verdict.
"""

import itertools
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest
import testsupport

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-02T15:45:00+00:00"
IDENT = ["-c", "user.name=T", "-c", "user.email=t@t"]
_counter = itertools.count()


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def load_claims(repo_root: Path, runs: Path):
    tag = f"sealguard_{next(_counter)}"
    package = types.ModuleType(tag)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[tag] = package
    foundation = types.ModuleType(f"{tag}.foundation")
    foundation.REPO = repo_root
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STARTED
    foundation.epoch = lambda value: None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{tag}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module(f"{tag}.records", REPO / "sync" / "runner" / "records.py", register=True)
    return load_module(f"{tag}.claims", REPO / "sync" / "runner" / "claims.py", register=True)


def load_seal_machinery():
    sealed = load_module("sealed_for_sealguard", REPO / "sync" / "sealed.py")
    local_seal = load_module(
        "local_seal_for_sealguard", REPO / "sync" / "runner" / "local_seal.py")
    return sealed, local_seal


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *IDENT, *args],
                   check=True, capture_output=True, text=True)


def init_repo(root: Path) -> Path:
    return testsupport.synthetic_repo_at(root)


def write_job(repo: Path, kind: str, name: str, manifest=None, files=None) -> Path:
    job_dir = repo / "adapters" / kind / "jobs" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    body = {"script": "run.sh"} if manifest is None else manifest
    (job_dir / "job.json").write_text(json.dumps(body))
    for rel, text in (files or {}).items():
        target = job_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return job_dir


def commit_all(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "one")


@pytest.fixture()
def served(tmp_path):
    """A scratch git tree with one committed neighbour
    job, and a claims instance serving it."""
    repo = init_repo(tmp_path / "tree")
    write_job(repo, "local", "committed", files={"run.sh": "#!/bin/sh\ntrue\n"})
    commit_all(repo)
    claims = load_claims(repo, tmp_path / "runs")
    return repo, claims


def test_plaintext_untracked_local_job_refuses(served):
    repo, claims = served
    job_dir = write_job(
        repo, "local", "fresh",
        manifest={"script": "run.sh", "uploads": [
            "adapters/local/jobs/fresh/helper.py",
            "adapters/local/jobs/fresh/data.bin",
        ]},
        files={
            "run.sh": "#!/bin/sh\ntrue\n",
            "helper.py": "print('help')\n",
            "data.bin": "payload",
        })
    with pytest.raises(claims.JobUnsealed) as caught:
        claims.load_manifest(job_dir / "job.json")
    message = str(caught.value)
    assert "fresh" in message and "run.sh" in message and "helper.py" in message
    assert "bin/venue-run --seal fresh" in message
    # A data file is not a script: it never refuses.
    assert caught.value.unsealed == ["helper.py", "run.sh"]
    assert caught.value.missing is False


def test_extensionless_shebang_script_refuses(served):
    repo, claims = served
    job_dir = write_job(
        repo, "local", "shebanged",
        manifest={"script": "worker"},
        files={"worker": "#!/usr/bin/env python3\nprint('work')\n"})
    with pytest.raises(claims.JobUnsealed) as caught:
        claims.load_manifest(job_dir / "job.json")
    assert caught.value.unsealed == ["worker"]


def test_sealed_local_job_loads(served):
    repo, claims = served
    job_dir = write_job(
        repo, "local", "sealedjob",
        manifest={"script": "run.sh", "uploads": ["helper.py"]},
        files={"run.sh": "#!/bin/sh\ntrue\n", "helper.py": "print('help')\n"})
    sealed, local_seal = load_seal_machinery()

    def fail(message):
        raise AssertionError(message)

    seams = {
        "fail": fail,
        "sealed": sealed,
        "repo": repo,
        "jobs_dir": repo / "adapters" / "local" / "jobs",
        "now": lambda: STARTED,
    }
    assert local_seal.seal_job("sealedjob", "flag class: specimen, count 1", seams) == 0
    # The seal's own form: plaintext gone, blobs standing,
    # the job in the register the load consults.
    assert not (job_dir / "run.sh").exists()
    assert (job_dir / "run.sh.sealed").exists()
    assert sealed.entry_for(sealed.load_register(repo), "sealedjob") is not None
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_registered_job_plaintext_is_the_seal_machinerys_refusal(served):
    """A plaintext reappearing beside a sealed job's
    manifest refuses at the dispatch's open
    (local_seal.open_for_dispatch), not at this load:
    the register's jurisdiction boundary, pinned so the
    load guard never double-refuses the sealed form."""
    repo, claims = served
    job_dir = write_job(
        repo, "local", "sealedjob",
        files={"run.sh": "#!/bin/sh\ntrue\n"})
    sealed, local_seal = load_seal_machinery()
    seams = {
        "fail": lambda message: (_ for _ in ()).throw(AssertionError(message)),
        "sealed": sealed,
        "repo": repo,
        "jobs_dir": repo / "adapters" / "local" / "jobs",
        "now": lambda: STARTED,
    }
    assert local_seal.seal_job("sealedjob", "flag class: specimen, count 1", seams) == 0
    (job_dir / "run.sh").write_text("#!/bin/sh\n# reappeared plaintext\ntrue\n")
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_tracked_plaintext_job_loads(served):
    repo, claims = served
    job_dir = write_job(
        repo, "local", "trackedjob",
        files={"run.sh": "#!/bin/sh\ntrue\n"})
    commit_all(repo)
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_colab_readable_script_refuses_and_stripped_loads(served):
    repo, claims = served
    job_dir = write_job(
        repo, "colab", "colabjob",
        manifest={"script": "adapters/colab/jobs/colabjob/run.sh"},
        files={"run.sh": "#!/bin/sh\ntrue\n"})
    script = job_dir / "run.sh"
    os.chmod(script, 0o644)
    with pytest.raises(claims.JobUnsealed) as caught:
        claims.load_manifest(job_dir / "job.json")
    message = str(caught.value)
    assert "colabjob" in message and "run.sh" in message
    assert "strip" in message and "read permission" in message
    # The colab cured form: no read permission stands.
    os.chmod(script, 0o000)
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_colab_tracked_readable_script_loads(served):
    repo, claims = served
    job_dir = write_job(
        repo, "colab", "trackedcolab",
        manifest={"script": "adapters/colab/jobs/trackedcolab/run.sh"},
        files={"run.sh": "#!/bin/sh\ntrue\n"})
    commit_all(repo)
    os.chmod(job_dir / "run.sh", 0o644)
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_opt_out_load_reads_a_plaintext_job(served):
    """The poll verb's form: a non-executing load opts
    out of the load's dispatch-state guards by the one
    name, so a run launched from a plaintext job still
    collects."""
    repo, claims = served
    job_dir = write_job(
        repo, "local", "fresh",
        files={"run.sh": "#!/bin/sh\ntrue\n"})
    job = claims.load_manifest(job_dir / "job.json", check_tracked_state=False)
    assert job["script"] == "run.sh"


def test_data_only_job_loads_unsealed(served):
    """Nothing the manifest ships is a script standing
    in the directory — its declared uploads are data,
    and its extensionless declared file carries no
    shebang — so no seal verdict fires."""
    repo, claims = served
    job_dir = write_job(
        repo, "local", "datajob",
        manifest={"script": "run.sh", "uploads": ["data.bin", "tool"]},
        files={"data.bin": "payload", "tool": "plain text, no shebang\n"})
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"


def test_manifest_outside_the_served_tree_loads(tmp_path):
    """The population is the served tree's: a claims
    instance serving one root verdicts nothing about a
    manifest standing in another tree (the harness form
    every scratch-tree load in the suite takes)."""
    served_repo = init_repo(tmp_path / "served")
    claims = load_claims(served_repo, tmp_path / "runs")
    other = init_repo(tmp_path / "other")
    job_dir = write_job(
        other, "local", "elsewhere",
        files={"run.sh": "#!/bin/sh\ntrue\n"})
    job = claims.load_manifest(job_dir / "job.json")
    assert job["script"] == "run.sh"
