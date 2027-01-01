"""The verify-probe phase holds several attempts: one
hung exec dies at the per-attempt bound and the loop
retries inside the phase, instead of a single attempt's
kernel timeout holding the whole phase budget.
"""

import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "sync"))

from runner import upload_plain  # noqa: E402
from runner.upload_window import probe_attempt_timeout_s  # noqa: E402


def test_the_probe_attempt_bound_is_capped_below_the_phase():
    assert probe_attempt_timeout_s(0, 300) == 40
    assert probe_attempt_timeout_s(100, 300) == 20
    assert probe_attempt_timeout_s(0, 10) == 10


def test_a_timed_out_probe_retries_inside_the_phase(monkeypatch):
    payload = b"probe me"
    sha = hashlib.sha256(payload).hexdigest()
    calls = []

    def colab(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd="colab", timeout=40)
        return types.SimpleNamespace(
            stdout=json.dumps({"size": len(payload), "sha256": sha}),
            stderr="", returncode=0)

    monkeypatch.setattr(upload_plain, "colab", colab)
    monkeypatch.setattr(upload_plain, "env", types.SimpleNamespace(
        get=lambda name, default=None: {
            "VENUE_RUN_PROBE_TIMEOUT_S": "300",
            "VENUE_RUN_PROBE_ATTEMPTS": "3",
            "VENUE_RUN_PROBE_BACKOFF_S": "0",
        }.get(name, default)))
    outcome, error, _detail = upload_plain.probe_slot(
        "sess", Path("/probe.py"), "dest.bin", len(payload), sha,
        window_started=__import__("time").monotonic(), budget_s=600,
        heartbeat=None)
    assert outcome == "match", error
    assert len(calls) == 2
    timeout_arg = calls[0][calls[0].index("--timeout") + 1]
    assert timeout_arg == "40"
