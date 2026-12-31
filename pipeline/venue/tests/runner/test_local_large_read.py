import importlib.util
"""Large local outputs: the chunked read at finalize
(the read-side cure; the specimen is run
run-20261101-0001T024317Z, whose
90 MB declared output timed its single 90 s base64 pass
out through finalize_pull, and whose 46 MB checkpoint
form already had).

The pins drive the REAL LocalAdapter leaf — its _ssh
seam scripted with a venue file held in memory — through
the machinery's own finalize_pull, under a stub
foundation rooted in a tmp repo (the Batch C suite's
loader shape, trimmed to the leaves this path rides):

- a declared output in the tens-of-MB class lands
  sha-identical, read in chunks at the adapter's
  production 8 MiB chunk;
- a chunk whose every attempt times out mid-read leaves
  the finalize's failure face stamped on the saved
  record — the read unknown, never absent, never a
  truncated ok, nothing landed;
- a small output rides the single pass unchanged: one
  channel call, no chunk reads.

Harness scale, named: the large payload is 20 MiB —
three chunks at the production chunk size. The adapter
suite (test_local_adapter.py) pins the read's own
verdicts at a reduced chunk scale.
"""

import base64
import hashlib
import json
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

PKG = "runner_large_read_unit"

@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


# 20 MiB: three chunks at the adapter's 8 MiB chunk.
_LARGE = bytes(range(256)) * 81920


def _now():
    return datetime.now(timezone.utc).isoformat()


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class _ReadVenue:
    """The venue module the real adapter resolves its
    target through: the carried id "local-fixture" resolves,
    nothing else does."""

    def venue_target(self, repo, target_id=None):
        if target_id == "local-fixture":
            return {"host": "machine.invalid", "user": "agent"}
        return None

    def shape_target(self, repo, shape_id):
        return (None, None, None)


class _VenueFileSSH:
    """The venue side of the real adapter's read over one
    held file, in the read's own wire forms: the probe
    pass answers the size-guarded form (the whole file
    base64'd at or under the chunk size, the large report
    above it), and a dd pass answers its byte range.
    `failures` maps a chunk index to the outcomes its
    attempts serve in order ("timeout")."""

    def __init__(self, adapter_mod, data, failures=None):
        self.adapter_mod = adapter_mod
        self.data = data
        self.failures = {k: list(v) for k, v in (failures or {}).items()}
        self.calls = []

    def __call__(self, venue, repo, target, remote, input_bytes=None, timeout=90):
        if "dd if=" in remote:
            index = int(remote.split("skip=")[1].split(" ")[0])
            self.calls.append(("chunk", index))
            outcomes = self.failures.get(index) or []
            if outcomes and outcomes.pop(0) == "timeout":
                raise subprocess.TimeoutExpired(cmd="ssh", timeout=timeout)
            chunk = self.adapter_mod.READ_CHUNK_BYTES
            start = index * chunk
            return subprocess.CompletedProcess(
                ["ssh"], 0, base64.b64encode(self.data[start:start + chunk]) + b"\n", b"")
        self.calls.append(("probe", None))
        if len(self.data) <= self.adapter_mod.READ_CHUNK_BYTES:
            return subprocess.CompletedProcess(
                ["ssh"], 0, base64.b64encode(self.data) + b"\n", b"")
        digest = hashlib.sha256(self.data).hexdigest()
        report = f"__VENUE_LARGE__ {len(self.data)}\n{digest}  runs/x/hits.jsonl\n"
        return subprocess.CompletedProcess(["ssh"], 0, report.encode(), b"")


def _store(tmp_path):
    return sys.modules[f"{PKG}.records_store"].Store(
        tmp_path / "results" / "runs.db")


def _load(tmp_path):
    """The pull path's leaves under a stub package:
    foundation rooted at the tmp repo, the real records /
    pull / local_adapter / local_pull leaves."""
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "results" / "runs"
    foundation.RUNS_DB = tmp_path / "results" / "runs.db"
    foundation.JOBS = tmp_path / "adapters" / "colab" / "jobs"
    foundation.LOCAL_JOBS = tmp_path / "adapters" / "local" / "jobs"
    foundation.VENUE = "colab"
    foundation.now = _now
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: (Path(path).parent.mkdir(parents=True, exist_ok=True), Path(path).write_bytes(data))[1]
    foundation.colab = lambda *a, **k: None
    foundation.transfer = types.SimpleNamespace()
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = types.ModuleType(f"{PKG}.launch")
    launch.resolve_branch_ctx = lambda transport, seed_ctx: (None, {"clone_url": "git@example.invalid:example/repo.git", "dest": "tree"})
    launch.build_seed_ctx = lambda extra_args, rec: ("no seed builder in this fixture", None)
    argv_path = tmp_path / "argv.py"
    argv_path.write_text("# argv fixture\n")
    launch.PLATFORM_ARGV = argv_path
    sys.modules[f"{PKG}.launch"] = launch
    leaves = {}
    for leaf in ("outcome", "records", "pull", "local_adapter", "local_pull"):
        leaves[leaf] = load_module(f"{PKG}.{leaf}", REPO / "sync" / "runner" / f"{leaf}.py", register=True)
    leaves["foundation"] = foundation
    return leaves


def _job(tmp_path, name, manifest):
    job_dir = tmp_path / "adapters" / "local" / "jobs" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(json.dumps(manifest))
    return job_dir


def _wire(leaves, tmp_path, monkeypatch, data, failures=None):
    """The real adapter over the scripted channel,
    installed where finalize_pull constructs it."""
    fake = _VenueFileSSH(leaves["local_adapter"], data, failures=failures)
    real = leaves["local_adapter"].LocalAdapter(repo=tmp_path, venue=_ReadVenue())
    monkeypatch.setattr(leaves["local_adapter"], "_ssh", fake)
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", lambda *a, **k: real)
    return fake


def test_finalize_pulls_a_large_output_sha_identical_through_the_real_adapter(tmp_path, monkeypatch):
    """The specimen shape end to end: a declared output in
    the tens-of-MB class pulled through the machinery's
    own finalize_pull, the real adapter reading it in
    chunks over the channel, the landing sha-identical —
    where the single-pass form timed out and the record
    carried the failure instead."""
    leaves = _load(tmp_path)
    _job(tmp_path, "hits-job", {"script": "run.sh", "outputs": ["hits.jsonl"]})
    fake = _wire(leaves, tmp_path, monkeypatch, _LARGE)
    rec = {"run_id": "hits-job-20261204T024317Z", "job": "hits-job", "venue": "local",
           "state": "complete", "target": "local-fixture"}
    assert leaves["local_pull"].finalize_pull(rec) is True
    landed = tmp_path / "results" / rec["run_id"] / "hits.jsonl"
    assert landed.read_bytes() == _LARGE
    assert rec["pulled"] == [{
        "path": "hits.jsonl", "bytes": len(_LARGE),
        "sha256": hashlib.sha256(_LARGE).hexdigest(), "route": "ssh",
    }]
    assert "missing_outputs" not in rec
    assert "last_pull_error" not in rec
    # One probe pass, then one pass per 8 MiB chunk.
    assert fake.calls == [("probe", None), ("chunk", 0), ("chunk", 1), ("chunk", 2)]
    saved = _store(tmp_path).read(rec["run_id"])
    assert saved["pulled"] == rec["pulled"]


def test_finalize_stamps_a_mid_read_channel_failure_on_the_face(tmp_path, monkeypatch):
    """A chunk whose every attempt times out mid-read: the
    read is unknown — never absent, never a truncated ok —
    and the finalize stamps the failure (pull_failures,
    last_pull_error, missing_outputs) on the saved record,
    landing nothing."""
    leaves = _load(tmp_path)
    _job(tmp_path, "hits-job", {"script": "run.sh", "outputs": ["hits.jsonl"]})
    fake = _wire(leaves, tmp_path, monkeypatch, _LARGE, failures={1: ["timeout"] * 3})
    rec = {"run_id": "hits-job-20261204T024317Z", "job": "hits-job", "venue": "local",
           "state": "complete", "target": "local-fixture"}
    assert leaves["local_pull"].finalize_pull(rec) is True
    assert "pulled" not in rec
    assert rec["missing_outputs"] == ["hits.jsonl"]
    assert "chunk 1" in rec["pull_failures"]["hits.jsonl"]
    assert "did not answer" in rec["pull_failures"]["hits.jsonl"]
    assert not (tmp_path / "results" / rec["run_id"] / "hits.jsonl").exists()
    assert rec["state"] == "complete"
    saved = _store(tmp_path).read(rec["run_id"])
    assert saved["missing_outputs"] == ["hits.jsonl"]
    assert "chunk 1" in saved["pull_failures"]["hits.jsonl"]
    # The failed chunk spent all its attempts; the read
    # stopped there rather than assembling around the gap.
    assert fake.calls == [("probe", None), ("chunk", 0)] + [("chunk", 1)] * 3


def test_finalize_small_output_rides_the_single_pass_through_the_real_adapter(tmp_path, monkeypatch):
    """The small-file form is unchanged at the machinery
    level too: one pass, no chunk reads, the bytes landed."""
    leaves = _load(tmp_path)
    _job(tmp_path, "pull-job", {"script": "run.sh", "outputs": ["result.json"]})
    payload = b'{"rows": 3}'
    fake = _wire(leaves, tmp_path, monkeypatch, payload)
    rec = {"run_id": "pull-job-20261201T000000Z", "job": "pull-job", "venue": "local",
           "state": "complete", "target": "local-fixture"}
    assert leaves["local_pull"].finalize_pull(rec) is True
    assert (tmp_path / "results" / rec["run_id"] / "result.json").read_bytes() == payload
    assert fake.calls == [("probe", None)]
