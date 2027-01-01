"""The run-dir phase holds several attempts: one hung
exec dies at the per-attempt bound and the loop retries
or verifies inside the phase, instead of a single
attempt's CLI timeout holding the whole phase budget.
"""

import json
import subprocess
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "sync"))

from runner import run_dir  # noqa: E402
from runner.upload_window import run_dir_attempt_timeout_s  # noqa: E402


def test_the_attempt_bound_is_capped_below_the_phase():
    assert run_dir_attempt_timeout_s(0, 300) == 40
    assert run_dir_attempt_timeout_s(100, 300) == 20
    assert run_dir_attempt_timeout_s(0, 10) == 10


class _Result:
    def __init__(self, stdout, returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def _drive(monkeypatch, colab):
    monkeypatch.setattr(run_dir, "colab", colab)
    monkeypatch.setattr(run_dir, "env", types.SimpleNamespace(
        get=lambda name, default=None: "0" if "BACKOFF" in name else default))
    return run_dir.ensure_run_dir("sess", "run-1")


def test_a_timed_out_create_whose_verify_lands_is_a_success(monkeypatch):
    calls = []

    def colab(*args, **kwargs):
        calls.append(args)
        mode = [a for a in args if a.startswith("VENUE_MODE=")][0]
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd="colab", timeout=40)
        assert mode == "VENUE_MODE=exists"
        return _Result(json.dumps({"exists": True}))

    assert _drive(monkeypatch, colab) is None
    timeout_arg = calls[0][calls[0].index("--timeout") + 1]
    assert timeout_arg == "40"


def test_a_failed_create_retries_inside_the_phase(monkeypatch):
    calls = []

    def colab(*args, **kwargs):
        calls.append(args)
        mode = [a for a in args if a.startswith("VENUE_MODE=")][0]
        if mode == "VENUE_MODE=exists":
            return _Result(json.dumps({"exists": False}))
        if len([c for c in calls if any(
                a == "VENUE_MODE=create" for a in c)]) == 1:
            raise subprocess.TimeoutExpired(cmd="colab", timeout=40)
        return _Result(json.dumps({"ok": True}))

    assert _drive(monkeypatch, colab) is None
    creates = [c for c in calls if any(a == "VENUE_MODE=create" for a in c)]
    assert len(creates) == 2
