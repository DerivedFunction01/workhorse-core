"""The birth/settle enumerations (birth, claims_expire,
driver_face) select the stated records over the
database."""

import copy
import os
import subprocess as sp
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

OLD = "2026-11-23T11:00:00+00:00"
FUTURE = "2999-01-01T00:00:00+00:00"


def _epoch(value):
    """ISO stamp to epoch, else None."""
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _load(pkg, runs, var):
    """One stub package: records, claims, birth."""
    evict_package(pkg)
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType(pkg)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[pkg] = package
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.now = lambda: OLD
    foundation.epoch = _epoch
    foundation.VENUE = "test-venue"
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    foundation.env = types.SimpleNamespace(mapping=lambda: {})
    sys.modules[f"{pkg}.foundation"] = foundation
    records = load_module(f"{pkg}.records",
                          REPO / "sync" / "runner" / "records.py",
                          register=True)
    claims = load_module(f"{pkg}.claims",
                         REPO / "sync" / "runner" / "claims.py",
                         register=True)
    birth = load_module(f"{pkg}.birth",
                        REPO / "sync" / "runner" / "birth.py",
                        register=True)
    return records, claims, birth


def _dead_pid():
    """A pid provably dead: spawned and reaped."""
    proc = sp.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _plant(pkg, population):
    """Plant the population in the package's database."""
    store = sys.modules[f"{pkg}.records_store"]
    for rec in population:
        store.default_store().append_with_outbox(
            copy.deepcopy(rec))


def _states(records, population):
    """Final states by run id, read through the layer."""
    return {rec["run_id"]: records.load_run_record(
        rec["run_id"])["state"] for rec in population}


def _run_case(tmp_path, name, population, passes):
    """One reader case over the database."""
    pkg = f"runner_s3b_{name}"
    root = tmp_path / name
    runs = root / "runs"
    records, claims, birth = _load(pkg, runs, root / "var")
    _plant(pkg, population)
    mods = {"birth": birth, "claims": claims}
    findings = {}
    for label, fn in passes(mods):
        got = fn()
        findings[label] = sorted(f["run_id"] for f in got)
    return findings, _states(records, population)


def test_birth_pass(tmp_path):
    """settle_launch_losts selects the birth-lost only."""
    dead = _dead_pid()
    population = [
        {"run_id": "run-birth-lost", "job": "job", "venue": "colab",
         "state": "starting", "started_at": OLD,
         "birth_form": "foreground", "birth_pid": dead},
        {"run_id": "run-birth-live", "job": "job", "venue": "colab",
         "state": "starting", "started_at": OLD,
         "birth_form": "foreground", "birth_pid": os.getpid()},
        {"run_id": "run-done", "job": "job", "venue": "colab",
         "state": "complete", "started_at": OLD},
    ]
    findings, states = _run_case(
        tmp_path, "birth", population,
        lambda m: [("birth", m["birth"].settle_launch_losts)])
    assert findings == {"birth": ["run-birth-lost"]}
    assert states == {"run-birth-lost": "failed",
                      "run-birth-live": "starting",
                      "run-done": "complete"}


def test_daemon_orphan_pass(tmp_path):
    """settle_daemon_orphans settles the stale orphan
    and withholds the fresh one."""
    dead = _dead_pid()
    fresh = datetime.now(timezone.utc).isoformat()
    population = [
        {"run_id": "run-orphan", "job": "job", "venue": "colab",
         "state": "claiming", "started_at": OLD,
         "birth_form": "daemonize", "daemon_child_pid": dead,
         "claim_deadline": OLD, "claim_adopted_at": OLD},
        {"run_id": "run-orphan-fresh", "job": "job",
         "venue": "colab", "state": "starting",
         "started_at": OLD, "birth_form": "daemonize",
         "daemon_child_pid": dead, "launch_window_at": fresh},
        {"run_id": "run-done", "job": "job", "venue": "colab",
         "state": "complete", "started_at": OLD},
    ]
    findings, states = _run_case(
        tmp_path, "orphan", population,
        lambda m: [("orphan", m["claims"].settle_daemon_orphans)])
    assert findings == {"orphan": ["run-orphan"]}
    assert states == {"run-orphan": "failed",
                      "run-orphan-fresh": "starting",
                      "run-done": "complete"}


def test_expired_claims_pass(tmp_path):
    """settle_expired_claims settles the stillborn
    expired claim only."""
    population = [
        {"run_id": "run-expired", "job": "job", "venue": "colab",
         "state": "claiming", "started_at": OLD,
         "advance_deadline": OLD},
        {"run_id": "run-unexpired", "job": "job", "venue": "colab",
         "state": "claiming", "started_at": OLD,
         "advance_deadline": FUTURE},
        {"run_id": "run-done", "job": "job", "venue": "colab",
         "state": "complete", "started_at": OLD},
    ]
    findings, states = _run_case(
        tmp_path, "expire", population,
        lambda m: [("expire", m["claims"].settle_expired_claims)])
    assert findings == {"expire": ["run-expired"]}
    assert states == {"run-expired": "failed",
                      "run-unexpired": "claiming",
                      "run-done": "complete"}
