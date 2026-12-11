"""The seal key's race: two first-ever seals on a
keyless tree must both stay openable.

The specimen: the register formation's racing
reproduction, run on a tree whose key did not yet
stand, hit a second hole in the seal path —
ensure_key is check-then-create, so both seals saw
the key absent and both minted one, and the second
staged rename overwrote the first key after the
first seal had already loaded it and sealed its
blobs under it. Those blobs are unopenable forever:
their integrity tag names a key that no longer
stands. (On the specimen's real tree the key long
existed, so the register pin plants it first; this
pin's subject is the creation it steps around.)

The cure is the register's discipline extended to
the key store (sealed.ensure_key): a blocking flock
on the key's sibling lock file held across the
existence check and the create, so the second
creator waits, then sees the key the first created
and mints nothing. These pins drive the real seal
verb (local_seal.seal_job) from two threads whose
key writes are widened into the specimen's exact
interleave — seal-b's existence check before
seal-a's key lands, seal-b's rename held until
seal-a has loaded the key it created: against the
unlocked form the racing pin strands seal-a's blobs
deterministically; against the locked form both
seals' blobs open under the one surviving key and
verify-sealed passes on both. The holds are
timeout-bounded, because under the locked form
seal-b cannot reach its write until seal-a's whole
ensure has landed, so it must not wait for a load
that can only happen after it releases the lock.
The existing-key and single-seal shapes are pinned
unchanged: a standing key is never overwritten,
and a first seal creates it once, mode 600, as hex
text of the key bytes.
"""

import json
import stat
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-04T05:00:00+00:00"
EVIDENCE = "flag class: specimen, count 1"


def load_seal_machinery():
    sealed = load_module("sealed_for_key_race", REPO / "sync" / "sealed.py")
    local_seal = load_module(
        "local_seal_for_key_race", REPO / "sync" / "runner" / "local_seal.py")
    return sealed, local_seal


def write_job(repo: Path, name: str, body: str) -> Path:
    job_dir = repo / "adapters" / "local" / "jobs" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(json.dumps({"script": "run.sh"}))
    (job_dir / "run.sh").write_text(body)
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


def widen_key_creation(monkeypatch, sealed):
    """Widen the check-then-create window the specimen
    hit, deterministically. seal-b's key write is the
    held one: entering it proves seal-b has already
    passed its existence check, so it releases seal-a
    (gated on that proof) and then holds its rename
    until seal-a has loaded the key it created — the
    exact window in which the pre-cure form overwrites
    a key already in use. Both holds are
    timeout-bounded for the locked form's sake (see
    the module docstring). Returns the gate seal-a
    waits on before starting."""
    real_write = sealed.staged_write
    real_load = sealed.load_key
    b_checked = threading.Event()
    a_loaded = threading.Event()

    def held_write(path, data, mode=None):
        if path.name == "sealed.key" and threading.current_thread().name == "seal-b":
            b_checked.set()
            a_loaded.wait(timeout=2.0)
        return real_write(path, data, mode=mode)

    def signalling_load(venue_root):
        key = real_load(venue_root)
        if threading.current_thread().name == "seal-a":
            a_loaded.set()
        return key

    monkeypatch.setattr(sealed, "staged_write", held_write)
    monkeypatch.setattr(sealed, "load_key", signalling_load)
    return b_checked


def test_racing_first_seals_on_keyless_tree_keep_both_blobs_openable(
        tmp_path, monkeypatch):
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    write_job(repo, "race-a", "#!/bin/sh\necho a\n")
    write_job(repo, "race-b", "#!/bin/sh\necho b\n")
    assert not sealed.key_path(repo).exists()
    gate = widen_key_creation(monkeypatch, sealed)
    seams = seams_for(sealed, repo)
    results = {}

    def run_a():
        gate.wait(timeout=5)
        results["race-a"] = local_seal.seal_job("race-a", EVIDENCE, seams)

    def run_b():
        results["race-b"] = local_seal.seal_job("race-b", EVIDENCE, seams)

    threads = [threading.Thread(target=run_a, name="seal-a"),
               threading.Thread(target=run_b, name="seal-b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == {"race-a": 0, "race-b": 0}
    monkeypatch.undo()
    register = sealed.load_register(repo)
    assert sorted(e["job"] for e in register["jobs"]) == ["race-a", "race-b"]
    # The hard requirement, in the machinery's own
    # verdict: both jobs' blobs open under the one
    # surviving key, and verify-sealed passes on both.
    verify = seams_for(sealed, repo)
    assert local_seal.verify_sealed("race-a", verify) == 0
    assert local_seal.verify_sealed("race-b", verify) == 0


def test_ensure_key_serializes_concurrent_creators(tmp_path, monkeypatch):
    sealed, _ = load_seal_machinery()
    repo = tmp_path / "tree"
    gate = widen_key_creation(monkeypatch, sealed)
    loaded = {}

    def create(name):
        if name == "seal-a":
            gate.wait(timeout=5)
        sealed.ensure_key(repo)
        loaded[name] = sealed.load_key(repo)

    threads = [threading.Thread(target=create, args=(name,), name=name)
               for name in ("seal-a", "seal-b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    monkeypatch.undo()
    # One key was minted: both creators loaded the
    # same bytes, and the key that stands is those
    # bytes — no creator's key was overwritten after
    # it was loaded.
    assert loaded["seal-a"] == loaded["seal-b"]
    assert sealed.load_key(repo) == loaded["seal-a"]


def test_existing_key_is_never_overwritten(tmp_path):
    sealed, _ = load_seal_machinery()
    repo = tmp_path / "tree"
    path = sealed.ensure_key(repo)
    standing = path.read_bytes()
    blob = sealed.seal_bytes(sealed.load_key(repo), b"payload")
    start = threading.Barrier(2)

    def again():
        start.wait()
        assert sealed.ensure_key(repo) == path

    threads = [threading.Thread(target=again) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert path.read_bytes() == standing
    assert sealed.open_bytes(sealed.load_key(repo), blob) == b"payload"


def test_single_first_seal_shape_unchanged(tmp_path):
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    write_job(repo, "solo", "#!/bin/sh\necho solo\n")
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("solo", EVIDENCE, seams) == 0
    path = sealed.key_path(repo)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    key = sealed.load_key(repo)
    assert len(key) == sealed.KEY_LEN
    assert path.read_text(encoding="ascii").strip() == key.hex()
    # A second ensure mints nothing: same path, same key.
    assert sealed.ensure_key(repo) == path
    assert sealed.load_key(repo) == key
    assert local_seal.verify_sealed("solo", seams_for(sealed, repo)) == 0
