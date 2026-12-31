import importlib.util
"""Staged uploads (the local staging seam): the refusal's
object is the RESOLVED source, not the declared string.

Regression pin for a dispatch outage: the
manifest loader's canonical form re-expresses a local
manifest's venue-root-declared uploads ("var/<job>/<file>",
the standing harvest/lane form) as manifest-relative
entries carrying .. back to the venue root — and the two
staging legs (bin/venue-run's local main, the envelope
composition) still applied the pre-unification predicate
that refused any entry with a .. part, so every upload-form
local job refused at dispatch. The seam now resolves each
entry against the manifest dir and refuses only what the
staging rule exists to bar: an absolute or non-string
entry, an empty or already-claimed basename, and a
resolution that lands outside the venue root.
"""

import json
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

STARTED = "2026-11-29T17:40:00+00:00"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def load_shape():
    return load_module(
        "manifest_shape_staged_unit",
        REPO / "sync" / "runner" / "manifest_shape.py",
        register=True,
    )


def load_claims(root: Path, runs: Path):
    """claims.py over a stub foundation rooted at a scratch
    venue tree, so load_manifest's normalization computes
    the canonical form against that tree."""
    package = types.ModuleType("runner_staged_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_staged_unit"] = package
    foundation = types.ModuleType("runner_staged_unit.foundation")
    foundation.REPO = root
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STARTED
    foundation.epoch = lambda value: None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules["runner_staged_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_staged_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    return load_module("runner_staged_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)


def scratch_tree(tmp_path):
    """A scratch venue root carrying the specimen form: a
    local job whose uploads are declared venue-root-relative
    under var/, as the lanes and the harvest declare them."""
    root = tmp_path / "venue"
    job_dir = root / "adapters" / "local" / "jobs" / "spec-job"
    job_dir.mkdir(parents=True)
    (job_dir / "run.sh").write_text("#!/bin/sh\ntrue\n")
    var_dir = root / "var" / "spec-job"
    var_dir.mkdir(parents=True)
    (var_dir / "data.py").write_bytes(b"DATA")
    (var_dir / "knowns.csv").write_bytes(b"a,b\n")
    manifest = {
        "caller": "specimen-lane",
        "script": "run.sh",
        "shape": "local",
        "timeout_s": 3600,
        "uploads": ["var/spec-job/data.py", "var/spec-job/knowns.csv"],
        "venue": "local",
    }
    (job_dir / "job.json").write_text(json.dumps(manifest))
    return root, job_dir


def test_venue_root_uploads_stage_after_normalization(tmp_path):
    """The specimen: the loader canonicalizes the declared
    uploads into ..-carrying manifest-relative entries, and
    the staging seam stages them under their basenames with
    their bytes — no refusal."""
    shape = load_shape()
    root, job_dir = scratch_tree(tmp_path)
    claims = load_claims(root, tmp_path / "runs")
    job = claims.load_manifest(job_dir / "job.json")
    assert all(".." in Path(entry).parts for entry in job["uploads"])
    uploads, error = shape.staged_uploads(
        job, manifest_dir=job_dir, venue_root=root, reserved={"run.sh"}
    )
    assert error is None
    assert uploads == [("data.py", b"DATA"), ("knowns.csv", b"a,b\n")]


def test_resolution_escaping_the_venue_root_refuses(tmp_path):
    shape = load_shape()
    root, job_dir = scratch_tree(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"SECRET")
    # The job dir stands five levels under the scratch
    # parent (venue/adapters/local/jobs/spec-job), so five
    # climbs from it land outside the venue root.
    job = {"uploads": ["../../../../../outside.txt"]}
    uploads, error = shape.staged_uploads(
        job, manifest_dir=job_dir, venue_root=root, reserved={"run.sh"}
    )
    assert uploads is None
    assert "does not stage" in error


def test_basename_collision_and_script_name_refuse(tmp_path):
    shape = load_shape()
    root, job_dir = scratch_tree(tmp_path)
    (job_dir / "data.py").write_bytes(b"DATA")
    job = {"uploads": ["data.py", "data.py"]}
    _uploads, error = shape.staged_uploads(
        job, manifest_dir=job_dir, venue_root=root, reserved={"run.sh"}
    )
    assert error is not None
    # An upload staging under the script's own basename
    # collides with the script already in the run dir.
    job = {"uploads": ["run.sh"]}
    _uploads, error = shape.staged_uploads(
        job, manifest_dir=job_dir, venue_root=root, reserved={"run.sh"}
    )
    assert error is not None


def test_absolute_and_nonstring_entries_refuse(tmp_path):
    shape = load_shape()
    root, job_dir = scratch_tree(tmp_path)
    for bad in ["/etc/passwd", {"local": "data.py"}]:
        uploads, error = shape.staged_uploads(
            {"uploads": [bad]}, manifest_dir=job_dir, venue_root=root, reserved=set()
        )
        assert uploads is None
        assert "does not stage" in error


def sealed_tree(tmp_path):
    """A sealed job's tree: the script files stand only as
    <name>.sealed blobs beside the manifest; the data
    uploads stand in plaintext. The manifest declares its
    uploads in the venue-root form the lanes use."""
    root = tmp_path / "venue"
    job_dir = root / "adapters" / "local" / "jobs" / "sealed-job"
    job_dir.mkdir(parents=True)
    (job_dir / "run.sh.sealed").write_bytes(b"BLOB-RUN")
    (job_dir / "stream.py.sealed").write_bytes(b"BLOB-STREAM")
    (job_dir / "data.csv").write_bytes(b"a,b\n")
    manifest = {
        "caller": "specimen-lane",
        "script": "run.sh",
        "shape": "local",
        "timeout_s": 3600,
        "uploads": [
            "adapters/local/jobs/sealed-job/stream.py",
            "adapters/local/jobs/sealed-job/data.csv",
        ],
        "venue": "local",
    }
    (job_dir / "job.json").write_text(json.dumps(manifest))
    return root, job_dir


def test_sealed_uploads_stage_from_opened_blobs(tmp_path):
    """The sealed specimen (specimen-stream-batch2):
    a sealed job whose manifest uploads name
    its own sealed files refused pre-dispatch — presence
    read only plaintext, and staging raised on the absent
    file behind it. Presence now accepts the standing
    blob for a register-carried name, and staging ships
    the caller's opened, hash-verified blob bytes beside
    the plaintext uploads."""
    shape = load_shape()
    root, job_dir = sealed_tree(tmp_path)
    claims = load_claims(root, tmp_path / "runs")
    job = claims.load_manifest(job_dir / "job.json")
    assert job["uploads"] == ["stream.py", "data.csv"]
    error = shape.presence_error(
        job,
        script_path=job_dir / "run.sh.sealed",
        uploads_base=job_dir,
        sealed_files={"run.sh", "stream.py"},
    )
    assert error is None
    uploads, error = shape.staged_uploads(
        job,
        manifest_dir=job_dir,
        venue_root=root,
        reserved={"run.sh"},
        sealed_bytes={"stream.py": b"STREAM-BYTES"},
    )
    assert error is None
    assert uploads == [("stream.py", b"STREAM-BYTES"), ("data.csv", b"a,b\n")]


def test_sealed_upload_without_blob_or_bytes_refuses(tmp_path):
    """A register name alone stages nothing: no standing
    blob fails presence, and no opened bytes fails staging
    as a refusal — never a raised absence."""
    shape = load_shape()
    root, job_dir = sealed_tree(tmp_path)
    claims = load_claims(root, tmp_path / "runs")
    job = claims.load_manifest(job_dir / "job.json")
    (job_dir / "stream.py.sealed").unlink()
    error = shape.presence_error(
        job,
        script_path=job_dir / "run.sh.sealed",
        uploads_base=job_dir,
        sealed_files={"run.sh", "stream.py"},
    )
    assert error is not None and "stream.py" in error
    uploads, error = shape.staged_uploads(
        job, manifest_dir=job_dir, venue_root=root, reserved={"run.sh"}
    )
    assert uploads is None
    assert "does not stage" in error
