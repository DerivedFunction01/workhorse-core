"""The seal register's race: two seals in flight at
once must both land.

The specimen: a lane sealed a job from an agent shell
while another lane's seal was in flight; both seals'
blobs and printed hashes stood, but the first seal's
register entry was gone — each seal had loaded the
same register base, appended its own entry, and saved,
and the second save erased the first entry. Only
--verify-sealed's refusal named the loss.

The cure is the register's one locked update form
(sealed.update_register): an flock held across the
load, the mutation, and the save. These pins drive
the real seal verb (local_seal.seal_job) from two
threads whose register loads are widened and
rendezvoused so the pre-cure interleave — both loads
before either save — is the one the threads take:
against the unlocked form the racing pin loses an
entry deterministically; against the locked form
both entries stand, the register's count is the two
jobs, and verify-sealed passes on both. The single
seal's shape is pinned unchanged: the register file
stays the one whole-JSON document its readers parse,
and a re-seal replaces its job's entry rather than
duplicating it.
"""

import json
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-04T04:30:00+00:00"
EVIDENCE = "flag class: specimen, count 1"


def load_seal_machinery():
    sealed = load_module("sealed_for_race", REPO / "sync" / "sealed.py")
    local_seal = load_module(
        "local_seal_for_race", REPO / "sync" / "runner" / "local_seal.py")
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


def widen_loads(monkeypatch, sealed) -> None:
    """Widen the read-modify-write window the specimen
    hit: the first two register loads rendezvous (so
    both seals hold the same base before either saves,
    the pre-cure interleave) and every load sleeps
    briefly on its return. The rendezvous is
    best-effort with a timeout: under the locked form
    the second load cannot start until the first
    seal's whole update has landed, so it must not
    wait for a partner that cannot arrive.

The racing pin plants the master key before the
threads start, as the specimen's tree stood: the
key is a once-ever creation, and this pin's subject
is the register every seal writes, not the key's
creation."""
    real_load = sealed.load_register
    rendezvous = threading.Barrier(2)
    calls = []
    calls_lock = threading.Lock()

    def slow_load(venue_root):
        register = real_load(venue_root)
        with calls_lock:
            calls.append(1)
            early = len(calls) <= 2
        if early:
            try:
                rendezvous.wait(timeout=1.0)
            except threading.BrokenBarrierError:
                pass
        time.sleep(0.4)
        return register

    monkeypatch.setattr(sealed, "load_register", slow_load)


def test_racing_seals_keep_both_entries(tmp_path, monkeypatch):
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    write_job(repo, "race-a", "#!/bin/sh\necho a\n")
    write_job(repo, "race-b", "#!/bin/sh\necho b\n")
    sealed.ensure_key(repo)
    widen_loads(monkeypatch, sealed)
    seams = seams_for(sealed, repo)
    start = threading.Barrier(2)
    results = {}

    def run(name):
        start.wait()
        results[name] = local_seal.seal_job(name, EVIDENCE, seams)

    threads = [threading.Thread(target=run, args=(name,))
               for name in ("race-a", "race-b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == {"race-a": 0, "race-b": 0}
    monkeypatch.undo()
    register = sealed.load_register(repo)
    names = sorted(entry["job"] for entry in register["jobs"])
    assert names == ["race-a", "race-b"]
    assert len(register["jobs"]) == 2
    verify = seams_for(sealed, repo)
    assert local_seal.verify_sealed("race-a", verify) == 0
    assert local_seal.verify_sealed("race-b", verify) == 0


def test_update_register_serializes_concurrent_mutators(tmp_path):
    sealed, _ = load_seal_machinery()
    repo = tmp_path / "tree"
    start = threading.Barrier(2)

    def append(name):
        def mutator(register):
            time.sleep(0.3)
            register["jobs"] = register.get("jobs", []) + [
                {"job": name, "sealed_at": STARTED,
                 "evidence": EVIDENCE, "files": []}]
            return register

        start.wait()
        sealed.update_register(repo, mutator)

    threads = [threading.Thread(target=append, args=(name,))
               for name in ("one", "two")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    register = sealed.load_register(repo)
    assert sorted(e["job"] for e in register["jobs"]) == ["one", "two"]


def test_single_seal_and_reseal_shape_unchanged(tmp_path):
    sealed, local_seal = load_seal_machinery()
    repo = tmp_path / "tree"
    job_dir = write_job(repo, "solo", "#!/bin/sh\necho solo\n")
    seams = seams_for(sealed, repo)
    assert local_seal.seal_job("solo", EVIDENCE, seams) == 0
    raw = json.loads(sealed.register_path(repo).read_text(encoding="utf-8"))
    assert sorted(raw.keys()) == ["jobs"]
    assert len(raw["jobs"]) == 1
    entry = raw["jobs"][0]
    assert sorted(entry.keys()) == ["evidence", "files", "job", "sealed_at"]
    assert entry["job"] == "solo"
    assert entry["files"][0]["name"] == "run.sh"
    # A re-seal of the same job replaces its entry:
    # the count stands at one, the new evidence lands.
    (job_dir / "run.sh").write_text("#!/bin/sh\necho solo again\n")
    assert local_seal.seal_job("solo", "flag class: specimen, count 2", seams) == 0
    register = sealed.load_register(repo)
    assert len(register["jobs"]) == 1
    assert register["jobs"][0]["evidence"] == "flag class: specimen, count 2"
    assert local_seal.verify_sealed("solo", seams_for(sealed, repo)) == 0
