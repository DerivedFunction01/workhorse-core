"""The seal entry's atomicity: a seal lands whole
or not at all.

The specimen: firing a job's seal, a payload copy
carrying a restrictive mode (220, inherited from its
Colab source file) died mid-seal — two state files
had sealed when the copy failed. The pre-cure seal
wrote each blob to its final name and unlinked its
plaintext as it went, and wrote the register entry
last, so the partial seal left the entry holding
only the files that run sealed, blobs orphaned
outside it, and nothing on the register's face
marking the seal incomplete; the executor recovered
by hand (blobs removed, plaintexts restored
byte-exact, one clean re-seal). The register and
key formations closed the store's concurrency
surface (the flock discipline); this is its
crash/interruption surface.

The cure is stage-then-swap (local_seal.seal_job):
every blob is staged to a staging sibling and
verified against its plaintext before anything
standing moves, and the swap — renames and
plaintext unlinks, no content writes — rides
inside sealed.update_register's flock, the register
save as the commit. A staging manifest stands in
the job dir from the first staged write, so a kill
leaves the interruption named on a face, and the
next seal of the job recovers it before scanning:
an uncommitted swap is unswapped (backed-up blobs
renamed back, swapped-in blobs removed, unlinked
plaintexts restored from the blobs themselves), a
committed one is only reaped.

These pins inject each staged failure
deterministically (a counted raise at the blob
write, at the plaintext unlink, at the register
save — no sleeps, no races) and craft the post-kill
states by hand: against the pre-cure seal each
specimen pin leaves the partial state the specimen
left (a blob standing with its plaintext gone and
no entry, or the old entry naming the old hash over
a new blob); against the cured seal the standing
state after every failure is byte-identical to the
state before it — the prior entry whole and
verify-sealed green on it, every plaintext standing,
and no staging, backup, or manifest residue.
"""

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-04T05:55:00+00:00"
EVIDENCE = "flag class: specimen, count 1"
FILES = {
    "a.sh": "#!/bin/sh\necho a\n",
    "b.sh": "#!/bin/sh\necho b\n",
    "c.py": "#!/usr/bin/env python3\nprint('c')\n",
}
FILES_V2 = {
    "a.sh": "#!/bin/sh\necho a v2\n",
    "b.sh": "#!/bin/sh\necho b v2\n",
    "c.py": "#!/usr/bin/env python3\nprint('c v2')\n",
}


def load_seal_machinery():
    sealed = load_module("sealed_for_atomicity", REPO / "sync" / "sealed.py")
    local_seal = load_module(
        "local_seal_for_atomicity", REPO / "sync" / "runner" / "local_seal.py")
    return sealed, local_seal


def write_job(repo: Path, name: str, bodies: dict) -> Path:
    job_dir = repo / "adapters" / "local" / "jobs" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(json.dumps({"script": "a.sh"}))
    for file_name, body in bodies.items():
        (job_dir / file_name).write_text(body)
    return job_dir


def seams_for(sealed, repo: Path) -> dict:
    def fail(message):
        raise AssertionError(message)

    return {
        "fail": fail,
        "sealed": sealed,
        "repo": repo,
        "jobs_dir": repo / "adapters" / "local" / "jobs",
        "now": lambda: STARTED,
    }


def dir_faces(job_dir: Path) -> dict:
    return {
        p.name: p.read_bytes()
        for p in sorted(job_dir.iterdir())
        if p.is_file()
    }


def assert_no_residue(job_dir: Path):
    for name in dir_faces(job_dir):
        assert not name.endswith((".stage", ".backup")), name
        assert name != ".seal-manifest.json", name


def assert_plaintexts_standing(job_dir: Path, bodies: dict):
    for name, body in bodies.items():
        assert (job_dir / name).read_bytes() == body.encode()


def fail_nth_blob_write(monkeypatch, sealed, n):
    """Raise at the nth blob staged_write (the
    manifest's and register's .json writes and the
    key write are not blob writes)."""
    real_write = sealed.staged_write
    calls = {"count": 0}

    def flaky(path, data, mode=None):
        if not path.name.endswith(".json") and path.name != "sealed.key":
            calls["count"] += 1
            if calls["count"] == n:
                raise OSError("injected blob write failure")
        return real_write(path, data, mode=mode)

    monkeypatch.setattr(sealed, "staged_write", flaky)


def fail_nth_plaintext_unlink(monkeypatch, names, n):
    real_unlink = Path.unlink
    calls = {"count": 0}

    def flaky(self, missing_ok=False):
        if not missing_ok and self.name in names:
            calls["count"] += 1
            if calls["count"] == n:
                raise OSError("injected unlink failure")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", flaky)


def fail_register_save(monkeypatch, sealed):
    def flaky(venue_root, register):
        raise OSError("injected register save failure")

    monkeypatch.setattr(sealed, "save_register", flaky)


def test_blob_write_failure_leaves_no_partial_seal(tmp_path, monkeypatch):
    """The specimen's own shape: the seal dies at the
    second file's blob write. Nothing standing moves:
    no entry, no final blob, every plaintext intact."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    sealed.ensure_key(repo)
    fail_nth_blob_write(monkeypatch, sealed, 2)
    with pytest.raises(OSError, match="injected blob write failure"):
        local_seal.seal_job("atomic", EVIDENCE, seams_for(sealed, repo))
    monkeypatch.undo()
    assert sealed.entry_for(sealed.load_register(repo), "atomic") is None
    assert_plaintexts_standing(job_dir, FILES)
    assert not any(name.endswith(".sealed") for name in dir_faces(job_dir))
    assert_no_residue(job_dir)


def test_read_failure_leaves_no_partial_seal(tmp_path, monkeypatch):
    """The specimen's literal point: a candidate's
    read fails (the restrictive-mode copy class) after
    the first file has been read. The pre-cure seal
    had already blobbed and unlinked that first file;
    the cured seal reads every candidate before the
    first staged write, so nothing standing moves."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    sealed.ensure_key(repo)
    real_read = Path.read_bytes

    def flaky(self):
        if self.parent == job_dir and self.name == "b.sh":
            raise PermissionError("injected read failure (mode 220 class)")
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", flaky)
    with pytest.raises(PermissionError, match="injected read failure"):
        local_seal.seal_job("atomic", EVIDENCE, seams_for(sealed, repo))
    monkeypatch.undo()
    assert sealed.entry_for(sealed.load_register(repo), "atomic") is None
    assert_plaintexts_standing(job_dir, FILES)
    assert not any(name.endswith(".sealed") for name in dir_faces(job_dir))
    assert_no_residue(job_dir)


def test_unlink_failure_leaves_no_partial_seal(tmp_path, monkeypatch):
    """The seal dies at the second plaintext unlink,
    inside the swap: the register save never runs, so
    the swap rolls back — unlinked plaintexts are
    restored from their staged blobs, swapped-in
    blobs are removed, the entry never appears."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    sealed.ensure_key(repo)
    fail_nth_plaintext_unlink(monkeypatch, set(FILES), 2)
    with pytest.raises(OSError, match="injected unlink failure"):
        local_seal.seal_job("atomic", EVIDENCE, seams_for(sealed, repo))
    monkeypatch.undo()
    assert sealed.entry_for(sealed.load_register(repo), "atomic") is None
    assert_plaintexts_standing(job_dir, FILES)
    assert not any(name.endswith(".sealed") for name in dir_faces(job_dir))
    assert_no_residue(job_dir)


def test_register_save_failure_leaves_no_partial_seal(tmp_path, monkeypatch):
    """The seal dies at the register save, after the
    whole swap: the commit never lands, the swap
    rolls back, and the job stands exactly as it did
    before the seal was attempted."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    sealed.ensure_key(repo)
    fail_register_save(monkeypatch, sealed)
    with pytest.raises(OSError, match="injected register save failure"):
        local_seal.seal_job("atomic", EVIDENCE, seams_for(sealed, repo))
    monkeypatch.undo()
    assert sealed.entry_for(sealed.load_register(repo), "atomic") is None
    assert_plaintexts_standing(job_dir, FILES)
    assert not any(name.endswith(".sealed") for name in dir_faces(job_dir))
    assert_no_residue(job_dir)


def test_register_save_failure_keeps_prior_entry_whole(tmp_path, monkeypatch):
    """The re-seal boundary: a re-seal dying at the
    register save keeps the old entry byte-identical
    — register file, blobs, and verify verdict — with
    the re-seal's plaintexts restored standing."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("atomic", EVIDENCE, seams) == 0
    register_bytes = sealed.register_path(repo).read_bytes()
    blobs_before = {
        name: data for name, data in dir_faces(job_dir).items()
        if name.endswith(".sealed")
    }
    for name, body in FILES_V2.items():
        (job_dir / name).write_text(body)
    fail_register_save(monkeypatch, sealed)
    with pytest.raises(OSError, match="injected register save failure"):
        local_seal.seal_job("atomic", "flag class: specimen, count 2", seams)
    monkeypatch.undo()
    assert sealed.register_path(repo).read_bytes() == register_bytes
    blobs_after = {
        name: data for name, data in dir_faces(job_dir).items()
        if name.endswith(".sealed")
    }
    assert blobs_after == blobs_before
    assert_plaintexts_standing(job_dir, FILES_V2)
    assert_no_residue(job_dir)
    assert local_seal.verify_sealed("atomic", seams_for(sealed, repo)) == 0


def test_blob_write_failure_keeps_prior_entry_whole(tmp_path, monkeypatch):
    """The re-seal form of the specimen: the old
    entry's blobs are not overwritten before the
    commit, so a staging failure leaves the prior
    entry whole and verify-sealed green on it."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("atomic", EVIDENCE, seams) == 0
    register_bytes = sealed.register_path(repo).read_bytes()
    for name, body in FILES_V2.items():
        (job_dir / name).write_text(body)
    fail_nth_blob_write(monkeypatch, sealed, 2)
    with pytest.raises(OSError, match="injected blob write failure"):
        local_seal.seal_job("atomic", "flag class: specimen, count 2", seams)
    monkeypatch.undo()
    assert sealed.register_path(repo).read_bytes() == register_bytes
    assert_plaintexts_standing(job_dir, FILES_V2)
    assert_no_residue(job_dir)
    assert local_seal.verify_sealed("atomic", seams_for(sealed, repo)) == 0


def craft_manifest(local_seal, sealed, job_dir, bodies, phase):
    files = [
        {"name": name, "sha256": sealed.sha256_hex(body.encode()),
         "bytes": len(body.encode())}
        for name, body in sorted(bodies.items())
    ]
    manifest = {"job": job_dir.name, "phase": phase, "files": files}
    local_seal._write_manifest(sealed, job_dir, manifest)


def test_kill_during_staging_recovers_at_next_seal(tmp_path):
    """A kill in the staging phase leaves the manifest
    and one staging sibling standing and nothing else
    moved; the next seal reaps both and seals clean."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    sealed.ensure_key(repo)
    key = sealed.load_key(repo)
    craft_manifest(local_seal, sealed, job_dir, FILES, "staging")
    blob = sealed.seal_bytes(key, FILES["a.sh"].encode())
    sealed.staged_write(job_dir / "a.sh.sealed.stage", blob)
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("atomic", EVIDENCE, seams) == 0
    entry = sealed.entry_for(sealed.load_register(repo), "atomic")
    assert sorted(f["name"] for f in entry["files"]) == sorted(FILES)
    assert_no_residue(job_dir)
    assert local_seal.verify_sealed("atomic", seams_for(sealed, repo)) == 0


def test_kill_mid_swap_recovers_at_next_seal(tmp_path):
    """A kill inside the swap, crafted by hand at the
    specimen's points: file a fully swapped (backup
    standing, new blob at the final name, plaintext
    unlinked), file b staged only, file c untouched.
    The register still holds the v1 entry. The next
    seal first unswaps a (plaintext restored from the
    swapped-in blob, the v1 blob renamed back), reaps
    b's staging sibling, and then seals the v2 set
    whole."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("atomic", EVIDENCE, seams) == 0
    key = sealed.load_key(repo)
    for name, body in FILES_V2.items():
        (job_dir / name).write_text(body)
    craft_manifest(local_seal, sealed, job_dir, FILES_V2, "swapping")
    final_a = job_dir / "a.sh.sealed"
    Path.rename(final_a, job_dir / "a.sh.sealed.backup")
    sealed.staged_write(final_a, sealed.seal_bytes(key, FILES_V2["a.sh"].encode()))
    (job_dir / "a.sh").unlink()
    sealed.staged_write(
        job_dir / "b.sh.sealed.stage",
        sealed.seal_bytes(key, FILES_V2["b.sh"].encode()))
    assert local_seal.seal_job("atomic", "flag class: specimen, count 2", seams) == 0
    entry = sealed.entry_for(sealed.load_register(repo), "atomic")
    assert {f["name"]: f["sha256"] for f in entry["files"]} == {
        name: sealed.sha256_hex(body.encode()) for name, body in FILES_V2.items()
    }
    faces = dir_faces(job_dir)
    assert sorted(faces) == sorted(
        ["job.json"] + [name + ".sealed" for name in FILES])
    assert local_seal.verify_sealed("atomic", seams_for(sealed, repo)) == 0


def test_kill_after_commit_reaps_at_next_seal(tmp_path, monkeypatch):
    """A kill after the register save, before the
    backups are reaped: the entry stands committed,
    the backups and the manifest stand beside it. The
    next seal reads the entry against the manifest,
    sees the commit, and reaps only — no byte of the
    committed state moves."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("atomic", EVIDENCE, seams) == 0
    for name, body in FILES_V2.items():
        (job_dir / name).write_text(body)
    real_unlink = Path.unlink
    fired = {"done": False}

    def kill_at_reap(self, missing_ok=False):
        if (
            not fired["done"]
            and missing_ok
            and self.name.endswith(".sealed.backup")
        ):
            fired["done"] = True
            raise OSError("injected kill at post-commit reap")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", kill_at_reap)
    with pytest.raises(OSError, match="injected kill at post-commit reap"):
        local_seal.seal_job("atomic", "flag class: specimen, count 2", seams)
    monkeypatch.undo()
    entry = sealed.entry_for(sealed.load_register(repo), "atomic")
    assert {f["name"]: f["sha256"] for f in entry["files"]} == {
        name: sealed.sha256_hex(body.encode()) for name, body in FILES_V2.items()
    }
    register_bytes = sealed.register_path(repo).read_bytes()
    blobs_before = {
        name: data for name, data in dir_faces(job_dir).items()
        if name.endswith(".sealed")
    }
    with pytest.raises(AssertionError, match="no unsealed script files"):
        local_seal.seal_job("atomic", "flag class: specimen, count 3", seams)
    assert sealed.register_path(repo).read_bytes() == register_bytes
    blobs_after = {
        name: data for name, data in dir_faces(job_dir).items()
        if name.endswith(".sealed")
    }
    assert blobs_after == blobs_before
    assert_no_residue(job_dir)
    assert local_seal.verify_sealed("atomic", seams_for(sealed, repo)) == 0


def test_completed_seal_shape_unchanged(tmp_path):
    """A completed seal's faces are the pre-cure
    faces: the entry's keys and file set, the blob
    set exactly the entry's files, the plaintexts
    gone, no residue, and a re-seal replacing the
    entry rather than duplicating it."""
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "atomic", FILES)
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("atomic", EVIDENCE, seams) == 0
    raw = json.loads(sealed.register_path(repo).read_text(encoding="utf-8"))
    assert sorted(raw.keys()) == ["jobs"]
    assert len(raw["jobs"]) == 1
    entry = raw["jobs"][0]
    assert sorted(entry.keys()) == ["evidence", "files", "job", "sealed_at"]
    assert sorted(f["name"] for f in entry["files"]) == sorted(FILES)
    faces = dir_faces(job_dir)
    assert sorted(faces) == sorted(
        ["job.json"] + [name + ".sealed" for name in FILES])
    assert local_seal.verify_sealed("atomic", seams_for(sealed, repo)) == 0
    for name, body in FILES_V2.items():
        (job_dir / name).write_text(body)
    assert local_seal.seal_job("atomic", "flag class: specimen, count 2", seams) == 0
    register = sealed.load_register(repo)
    assert len(register["jobs"]) == 1
    assert register["jobs"][0]["evidence"] == "flag class: specimen, count 2"
    assert sorted(dir_faces(job_dir)) == sorted(
        ["job.json"] + [name + ".sealed" for name in FILES])
    assert local_seal.verify_sealed("atomic", seams_for(sealed, repo)) == 0
