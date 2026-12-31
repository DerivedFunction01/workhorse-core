"""The seal register's race: two seals in flight at
once must both land.
The specimen: a lane sealed a job from an agent shell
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
    """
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
