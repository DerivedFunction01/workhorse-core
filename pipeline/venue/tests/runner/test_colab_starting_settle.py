import importlib.util
"""The Colab stale-starting settle (sync/runner/
starting_settle.py, driven through the sweep's census):
a starting record whose launcher died mid-window settles
failed / launch-lost on launcher-side stamps alone, past
the two-hour bound — and never on attendance stamps, a
live daemon driver, a fresh progress stamp, or a fresh
window heartbeat.

The specimen: sixteen Colab launches sat in
starting / uploading for hours while their channel
stalled; the settle is the cure's backstop (the
upload-window cure's leg d, split from
test_upload_window_cure.py along the section's own seam
when the heartbeat pins carried that file over the size
cap — the local leg's twin lives in
test_local_starting_settle.py). The clock reads launcher
stamps only: started_at, resumed_at, claim_adopted_at,
launch_at, the window's per-file progress stamp, and its
per-funnel-call heartbeat (launch_window_at) — a live
window refreshes one of them as it works; a dead one
ages from its last. The pins drive the sweep against a
stub foundation rooted in a tmp dir.
"""

import json
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")

STARTED = "2026-12-02T00:00:00+00:00"


def _evict_package(pkg: str) -> None:
    """Drop a stub package and every submodule loaded
    under it (test_upload_window_cure's discipline,
    restated): modules a loader pulls implicitly by
    import cache in sys.modules across tests and would
    keep the FIRST test's stub bindings — each load
    starts clean."""
    for name in [k for k in sys.modules if k == pkg or k.startswith(pkg + ".")]:
        del sys.modules[name]


# --- (d): the Colab stale-starting settle -----------------------------


class _SweepLeaseFoundation:
    ABSENT_CONFIRM_S = 900

    def clear_absent_stamp(self, repo, session):
        pass

    def absent_since(self, repo, session):
        return None

    def stamp_absent(self, repo, session, since, at):
        pass


class _SweepLease:
    foundation = _SweepLeaseFoundation()

    def __init__(self, live):
        self._live = live

    def live_sessions(self, colab, repo):
        return [{"session": s} for s in self._live]


def load_sweep(runs: Path, var: Path, live: set):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    _evict_package("runner_uwc_sweep_unit")
    package = types.ModuleType("runner_uwc_sweep_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_uwc_sweep_unit"] = package
    foundation = types.ModuleType("runner_uwc_sweep_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None

    def _json_object_from_output(stdout):
        data, _end = json.JSONDecoder().raw_decode(stdout[stdout.index("{"):])
        if not isinstance(data, dict):
            raise ValueError("CLI output's first JSON value is not an object")
        return data

    foundation.json_object_from_output = _json_object_from_output
    foundation.colab = None
    foundation.lease = _SweepLease(live)
    sys.modules["runner_uwc_sweep_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_uwc_sweep_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module("runner_uwc_sweep_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    load_module("runner_uwc_sweep_unit.reader", REPO / "sync" / "runner" / "reader.py", register=True)
    return load_module("runner_uwc_sweep_unit.sweep", REPO / "sync" / "runner" / "sweep.py", register=True)


def _store(runs: Path):
    return sys.modules["runner_uwc_sweep_unit.records_store"].Store(runs.parent / "runs.db")


def _plant(runs: Path, rec: dict) -> None:
    _store(runs).append_with_outbox(rec)


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _iso_ago(**kw) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat()


def _starting_rec(run_id: str, **over) -> dict:
    rec = {"run_id": run_id, "job": "job", "state": "starting",
           "session": "live-session", "started_at": _iso_ago(hours=3),
           "launch_phase": "uploading", "timeout_s": 18000, "caller": "specimen"}
    rec.update(over)
    return rec


def test_frozen_colab_starting_settles_with_phase_named(tmp_path):
    """The wedge specimen: started three hours ago, frozen
    in the uploading phase, attendance stamps fresh (the
    record has been attended the whole time — the clock
    reads launcher stamps alone). The settle fires:
    failed, launch-lost, the frozen phase named."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {"live-session"})
    rid = "job-20261202T090000Z"
    fresh = datetime.now(timezone.utc).isoformat()
    _plant(runs, _starting_rec(rid, last_evidence_at=fresh, collector_at=fresh))
    findings, live_ok = sweep.orphan_sweep()
    assert live_ok
    after = _read(runs, rid)
    assert after["state"] == "failed" and after["launch_lost"] is True
    assert "frozen in launch phase 'uploading'" in after["error"]
    assert "freshest launcher stamp" in after["error"]
    assert any(f["run_id"] == rid for f in findings)


def test_moving_progress_stamp_never_settles(tmp_path):
    """A window still landing files: the start is ancient
    but the per-file progress stamp is fresh — the record
    stands at starting, untouched."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {"live-session"})
    rid = "job-20261202T090100Z"
    now_iso = datetime.now(timezone.utc).isoformat()
    _plant(runs, _starting_rec(
        rid, upload_progress={"file": "seed.tar", "bytes_moved": 123, "at": now_iso}))
    findings, _ = sweep.orphan_sweep()
    after = _read(runs, rid)
    assert after["state"] == "starting" and "launch_lost" not in after
    assert not any(f["run_id"] == rid for f in findings)


def test_fresh_window_heartbeat_never_settles(tmp_path):
    """A window in a fileless stretch — a branch clone, a
    seed apply: the birth is ancient and no file has
    landed, but the heartbeat is fresh off the window's
    last funnel call. The clock reads it as launcher
    evidence and the record stands."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {"live-session"})
    rid = "job-20261202T090050Z"
    _plant(runs, _starting_rec(rid, launch_window_at=datetime.now(timezone.utc).isoformat()))
    findings, _ = sweep.orphan_sweep()
    after = _read(runs, rid)
    assert after["state"] == "starting" and "launch_lost" not in after
    assert not any(f["run_id"] == rid for f in findings)


def test_window_ages_from_its_last_heartbeat(tmp_path):
    """The dead window's side of the pair: birth five
    hours old, the last heartbeat three hours old — past
    the bound on the heartbeat's own age, so the settle
    fires; the age the error names is the heartbeat's,
    not the birth's (the freshest launcher stamp is the
    heartbeat's)."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {"live-session"})
    rid = "job-20261202T090060Z"
    _plant(runs, _starting_rec(rid, started_at=_iso_ago(hours=5),
                               launch_window_at=_iso_ago(hours=3)))
    findings, _ = sweep.orphan_sweep()
    after = _read(runs, rid)
    assert after["state"] == "failed" and after["launch_lost"] is True
    assert "180 min after its freshest launcher stamp" in after["error"]
    assert any(f["run_id"] == rid for f in findings)


def test_fresh_launcher_stamp_never_settles(tmp_path):
    """A resumed window: the resume stamp is fresh, so the
    current incarnation is young whatever the birth says."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {"live-session"})
    rid = "job-20261202T090200Z"
    _plant(runs, _starting_rec(rid, resumed_at=datetime.now(timezone.utc).isoformat()))
    findings, _ = sweep.orphan_sweep()
    after = _read(runs, rid)
    assert after["state"] == "starting" and "launch_lost" not in after
    assert not any(f["run_id"] == rid for f in findings)


def test_live_daemon_driver_never_settles(tmp_path):
    """Ancient stamps, but the daemon driver is alive —
    a daemon queued behind the session launch lock is
    healthy in this state at any age."""
    runs, var = tmp_path / "runs", tmp_path / "var"
    sweep = load_sweep(runs, var, {"live-session"})
    rid = "job-20261202T090300Z"
    _plant(runs, _starting_rec(rid, daemon_child_pid=os.getpid()))
    findings, _ = sweep.orphan_sweep()
    after = _read(runs, rid)
    assert after["state"] == "starting" and "launch_lost" not in after
    assert not any(f["run_id"] == rid for f in findings)
