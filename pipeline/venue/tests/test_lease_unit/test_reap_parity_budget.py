"""Lease unit tests: the reap pass's venue-state parity
phase against the cycle budget.

Pins the starvation cure: the parity phase classifies the
home sessions and the fleet aggregate from the pass's own
reads (the shared snapshot, the records' live-jobs
projections) and makes no Colab traffic of its own, so it
runs with the unconditional legs — after lifecycle, ahead
of the budget-gated furniture. Standing last behind the
budget gate, it was skipped on every pass whose furniture
overran the cycle budget against sick channels, and the
fleet's state files froze at the last sample that fit
while the passes themselves completed and reported. The
budget report stays honest throughout: an overrunning
pass still names the furniture it skipped and what it
spent.
"""

import importlib
import json
import sys

from unit_harness import NOW, cp, lease, repo, seed_record  # noqa: F401

reap_mod = sys.modules["lease.lifecycle.reap"]
foundation = importlib.import_module("lease.core.foundation")


def _state(repo, key):
    path = foundation.var_dir(repo) / f"venue-state-{key}.json"
    return json.loads(path.read_text())


class _FakeTime:
    """reap.py's time namespace with a hand-driven monotonic
    clock (its sleep/time delegate to the real module)."""

    def __init__(self, real):
        self._real = real
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        return self._real.sleep(s)

    def time(self):
        return self._real.time()


def test_overrun_pass_still_samples_colab(repo, monkeypatch):
    """The furniture phases burn the whole cycle budget
    mid-pass (the freshness download jumps the clock past
    it): the keepalive launch defers and the listener
    census skips, both named in the budget report — and
    the parity sample still lands, for the session and
    the fleet aggregate, stamped at the pass's own time."""
    import time as real_time

    fake = _FakeTime(real_time)
    monkeypatch.setattr(reap_mod, "time", fake)
    monkeypatch.setenv("VENUE_LEASE_REAP_BUDGET_S", "360")
    seed_record(repo)
    calls = []

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "sessions":
            return cp('["standard"]')
        if a and a[0] == "download":
            fake.now = 1000.0  # the sick channel eats the budget
            return cp("", rc=1)  # no heartbeat file: the loop reads stale
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW)
    entry = out["records"][0]
    assert entry["action"] == "kept"
    assert entry["keepalive"] == "launch-deferred"
    # The overrun is reported, not hidden: the furniture
    # phases the budget ate are named, and the spend shows
    # past the budget line.
    assert "keepalive-launch:standard" in out["budget"]["skipped"]
    assert "listeners:standard" in out["budget"]["skipped"]
    assert out["budget"]["spent_s"] > out["budget"]["budget_s"]
    # The sample landed anyway — the phase never stood
    # behind the gate the overrun exhausted.
    assert "venue-state:colab" not in out["budget"]["skipped"]
    state = _state(repo, "standard")
    assert state["venue"] == "standard"
    assert state["state"] == "idle"
    assert state["sampled_at"] == NOW.isoformat()
    fleet = _state(repo, "colab")
    assert fleet["venue"] == "colab"
    assert fleet["sampled_at"] == NOW.isoformat()


def test_in_budget_pass_samples_as_before(repo):
    """Ample budget: the pass samples exactly as it did
    standing last — the session and aggregate state files
    land at the pass's time and nothing is skipped."""
    seed_record(repo)

    def stub(*a, **k):
        if a and a[0] == "sessions":
            return cp('["standard"]')
        if a and a[0] == "download":
            return cp("", rc=1)  # no heartbeat: launch path, harmless here
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW)
    assert out["records"][0]["action"] == "kept"
    assert out["budget"]["skipped"] == []
    state = _state(repo, "standard")
    assert state["venue"] == "standard"
    assert state["sampled_at"] == NOW.isoformat()
    fleet = _state(repo, "colab")
    assert fleet["venue"] == "colab"
    assert fleet["sampled_at"] == NOW.isoformat()
