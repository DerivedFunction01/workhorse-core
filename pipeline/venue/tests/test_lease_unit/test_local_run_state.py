"""Lease unit tests: the local container run-state reader
(launch-path plan, Step 2).

read_run_state is the tri-state truth every local finalize
path reads: "exit" (exit file present — code, output tail,
and the completion time from the exit file's own mtime),
"running" (run dir present, no exit file yet), "dead"
(run dir present, no exit file, and root.pid naming a
process that is not alive — the wrapper is gone without
writing the exit file, so the run cannot progress),
"absent" (no run dir), and "unknown" for everything that
is not a reading — no target, a path-unsafe run id, a
failed or garbled SSH read. A lost read is never a
verdict, so every failure face lands on "unknown", and
the reader is a pure read: it never starts a transport.
"""

import subprocess
from datetime import datetime, timezone

from unit_harness import lease, repo  # noqa: F401

TARGET = {"host": "machine.invalid", "user": "agent"}
REC = {"run_id": "job-local-20261124T171326Z", "job": "job", "shape": "local"}


class _Done:
    def __init__(self, stdout: bytes, returncode: int = 0):
        self.stdout = stdout
        self.returncode = returncode


def _script_run(monkeypatch, lv, done=None, raises=None):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if raises is not None:
            raise raises
        return done

    monkeypatch.setattr(lv.subprocess, "run", fake_run)
    return calls


def test_exit_reading_carries_code_mtime_and_tail(repo, monkeypatch):
    lv = lease.local_venue
    mtime = 1764000000
    out = f"KIND=exit\nCODE=0\nMTIME={mtime}\nTAIL\ngate ok\nsecond line\n".encode()
    calls = _script_run(monkeypatch, lv, _Done(out))
    reading = lv.read_run_state(repo, REC, target=TARGET)
    assert reading["reading"] == "exit"
    assert reading["exit_code"] == 0
    # The completion time is the exit file's mtime, not the read's.
    assert reading["finished_at"] == datetime.fromtimestamp(mtime, timezone.utc).isoformat()
    assert reading["output_tail"] == "gate ok\nsecond line\n"
    # One SSH read of the run's own dir, nothing launched.
    assert len(calls) == 1 and REC["run_id"] in calls[0][-1]


def test_exit_reading_nonzero_code(repo, monkeypatch):
    lv = lease.local_venue
    out = b"KIND=exit\nCODE=3\nMTIME=1764000000\nTAIL\nboom\n"
    _script_run(monkeypatch, lv, _Done(out))
    reading = lv.read_run_state(repo, REC, target=TARGET)
    assert reading["reading"] == "exit" and reading["exit_code"] == 3


def test_running_and_absent_readings(repo, monkeypatch):
    lv = lease.local_venue
    _script_run(monkeypatch, lv, _Done(b"KIND=running\n"))
    assert lv.read_run_state(repo, REC, target=TARGET) == {"reading": "running"}
    _script_run(monkeypatch, lv, _Done(b"KIND=absent\n"))
    assert lv.read_run_state(repo, REC, target=TARGET) == {"reading": "absent"}


def test_dead_reading_carries_the_root_pid(repo, monkeypatch):
    lv = lease.local_venue
    calls = _script_run(monkeypatch, lv, _Done(b"KIND=dead\nPID=491770\n"))
    reading = lv.read_run_state(repo, REC, target=TARGET)
    assert reading == {"reading": "dead", "root_pid": 491770}
    # The one read asks the container for the pid's
    # liveness itself (root.pid + kill -0 in the remote
    # form) — the verdict is the container's, not a
    # second channel's.
    remote = calls[0][-1]
    assert "root.pid" in remote and "kill -0" in remote


def test_failed_reads_are_unknown_never_verdicts(repo, monkeypatch):
    lv = lease.local_venue
    _script_run(monkeypatch, lv, _Done(b"", returncode=255))
    assert lv.read_run_state(repo, REC, target=TARGET) == {"reading": "unknown"}
    _script_run(monkeypatch, lv, raises=subprocess.TimeoutExpired("ssh", 90))
    assert lv.read_run_state(repo, REC, target=TARGET) == {"reading": "unknown"}
    _script_run(monkeypatch, lv, _Done(b"garbage\n"))
    assert lv.read_run_state(repo, REC, target=TARGET) == {"reading": "unknown"}
    _script_run(monkeypatch, lv, _Done(b"KIND=exit\nCODE=NaN\nMTIME=1\nTAIL\n"))
    assert lv.read_run_state(repo, REC, target=TARGET) == {"reading": "unknown"}


def test_path_unsafe_run_id_never_reaches_ssh(repo, monkeypatch):
    lv = lease.local_venue
    calls = _script_run(monkeypatch, lv, _Done(b"KIND=exit\nCODE=0\nMTIME=1\nTAIL\n"))
    rec = dict(REC, run_id="../escape")
    assert lv.read_run_state(repo, rec, target=TARGET) == {"reading": "unknown"}
    assert calls == []


def test_no_target_resolves_unknown(repo, monkeypatch):
    """A repo with no local target configured: the reader
    reports unknown rather than guessing a machine."""
    lv = lease.local_venue
    calls = _script_run(monkeypatch, lv, _Done(b"KIND=running\n"))
    assert lv.read_run_state(repo, REC) == {"reading": "unknown"}
    assert calls == []


def _plant_two_target_config(repo):
    """Overwrite the fixture config: two local targets keyed
    machine-a / machine-b, and the shape "local" bound to
    machine-a. No target is keyed "local" — that id is the
    retired pre-split form a record from that era carries."""
    import json

    cfg = {
        "enabled": True,
        "venue_targets": {
            "local": {
                "machine-a": {"host": "a.invalid", "user": "agent", "port": 2222},
                "machine-b": {"host": "b.invalid", "user": "agent", "port": 2223},
            }
        },
        "venue_shapes": {
            "local": [{"id": "local", "label": "Local", "target": "machine-a"}]
        },
    }
    (repo / "config" / "lease.json").write_text(json.dumps(cfg))


def test_retired_carried_target_falls_through_to_shape_binding(repo, monkeypatch):
    """The retired-target specimen (catalog-group-gate-
    local-20261125T131329Z, carried target "local"
    against a config keyed by machine): the reader resolves
    the record's shape binding and reads THAT machine, so
    the record can settle — before the cure run_target
    returned the carried resolution (None) unconditionally
    and every read landed "unknown", a lost read that is
    never a verdict, so the record could never settle.
    Composed with the sweep's absent-past-bound orphan pin
    (test_local_record_truth), the "absent" reading below
    is the settle."""
    lv = lease.local_venue
    _plant_two_target_config(repo)
    calls = _script_run(monkeypatch, lv, _Done(b"KIND=absent\n"))
    rec = dict(REC, target="local")
    assert lv.read_run_state(repo, rec) == {"reading": "absent"}
    # The read went to the shape-bound machine (port 2222),
    # not the second target and not nowhere.
    assert len(calls) == 1
    argv = calls[0]
    assert "2222" in argv and "agent@a.invalid" in argv


def test_retired_carried_target_falls_through_to_sole_target(repo, monkeypatch):
    """The second fall-through leg: the carried id is retired
    AND the record's shape no longer resolves — the venue's
    only target serves the read."""
    import json

    lv = lease.local_venue
    _plant_two_target_config(repo)
    cfg = json.loads((repo / "config" / "lease.json").read_text())
    cfg["venue_targets"]["local"] = {"machine-a": cfg["venue_targets"]["local"]["machine-a"]}
    cfg["venue_shapes"]["local"] = []
    (repo / "config" / "lease.json").write_text(json.dumps(cfg))
    _script_run(monkeypatch, lv, _Done(b"KIND=running\n"))
    rec = dict(REC, target="local", shape="retired-shape")
    assert lv.read_run_state(repo, rec) == {"reading": "running"}


def test_resolving_carried_target_still_wins(repo, monkeypatch):
    """The fall-through never re-routes a record whose
    carried id still resolves: machine-b's record reads
    machine-b although its shape binds machine-a."""
    lv = lease.local_venue
    _plant_two_target_config(repo)
    calls = _script_run(monkeypatch, lv, _Done(b"KIND=running\n"))
    rec = dict(REC, target="machine-b")
    assert lv.read_run_state(repo, rec) == {"reading": "running"}
    assert "2223" in calls[0] and "agent@b.invalid" in calls[0]
