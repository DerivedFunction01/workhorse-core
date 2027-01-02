"""Lease unit tests: the reap pass's pulse phase against
the cycle budget.
Pins the furniture-gate starvation cure: a kept record's
"""

import sys

from unit_harness import NOW, cp, lease, plant_census, repo, seed_record  # noqa: F401

reap_mod = sys.modules["lease.lifecycle.reap"]


def _seed_second(repo):
    """A second kept record, acquired after the harness's
    standard record, so the pass walks standard first."""
    seed_record(repo)
    rec2 = dict(lease.load_record(repo))
    rec2["session"] = "second"
    rec2["acquired_at"] = "2026-10-29T17:05:00+00:00"
    lease.save_record(repo, rec2)


def _pulse_execs(calls, session):
    return [c for c in calls if c and c[0] == "exec" and len(c) > 2 and c[2] == session and any("lease-pulse" in str(x) for x in c)]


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


def test_starved_furniture_still_stamps_the_last_records_pulse(repo, monkeypatch):
    """Two kept records in acquisition order; the first
    record's freshness download burns the whole budget
    """
    import time as real_time

    fake = _FakeTime(real_time)
    monkeypatch.setattr(reap_mod, "time", fake)
    monkeypatch.setenv("VENUE_LEASE_REAP_BUDGET_S", "360")
    _seed_second(repo)
    plant_census(["standard", "second"])
    calls = []
    pulse_counts = {}

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "sessions":
            return cp('["standard", "second"]')
        if a and a[0] == "download":
            return cp("", rc=1)  # no heartbeat file: the loop reads stale
        if a and a[0] == "exec" and any("lease-pulse" in str(x) for x in a):
            session = a[a.index("-s") + 1]
            pulse_counts[session] = pulse_counts.get(session, 0) + 1
            if pulse_counts[session] == 2:
                fake.now = 1000.0  # the sick channel eats the budget
                return cp("", rc=1)  # the freshness read fails
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW)
    entries = {r["session"]: r for r in out["records"]}
    assert entries["standard"]["action"] == "kept"
    assert entries["second"]["action"] == "kept"
    # The second record's furniture never ran — the skip
    # is named in its entry and in the budget report, and
    assert entries["second"]["furniture"] == "skipped-budget"
    assert "furniture:second" in out["budget"]["skipped"]
    assert out["budget"]["spent_s"] > out["budget"]["budget_s"]
    # Its pulse stands anyway: dialed once, stamped on the
    # record at the pass's own time.
    assert entries["second"]["pulse"] == "ok"
    assert len(_pulse_execs(calls, "second")) == 1
    saved = lease.load_record(repo, "second")
    assert saved["last_pulse_at"] == NOW.isoformat()
    assert saved["last_pulse_result"] == "ok"


def test_not_due_record_takes_no_dial_and_its_furniture_proceeds(repo):
    """A record whose last stamp is inside the pulse
    cadence takes no dial in the pulse phase — and none
    """
    seed_record(repo)
    rec = lease.load_record(repo)
    rec["last_pulse_at"] = NOW.isoformat()
    rec["last_pulse_result"] = "ok"
    lease.save_record(repo, rec)
    plant_census(["standard"])
    calls = []

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "sessions":
            return cp('["standard"]')
        if a and a[0] == "download":
            return cp("", rc=1)  # no heartbeat file: the loop reads stale
        if a and a[0] == "exec" and any("lease-pulse" in str(x) for x in a):
            return cp("", rc=1)  # the freshness read fails: stale
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW)
    entry = out["records"][0]
    assert entry["action"] == "kept"
    assert entry["pulse"] == "not-due"
    assert len(_pulse_execs(calls, "standard")) == 1
    # The furniture proceeded: the freshness read ran and
    # found the loop stale, so a launch was owed and —
    assert entry["keepalive"] == "launched"
    assert out["budget"]["skipped"] == []


def test_in_budget_pass_pulses_each_due_record_once(repo):
    """The ordinary pass, unchanged entire: ample budget,
    two due records — each pulse dialed exactly once (the
    """
    _seed_second(repo)
    plant_census(["standard", "second"])
    calls = []

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "sessions":
            return cp('["standard", "second"]')
        if a and a[0] == "download":
            return cp("", rc=1)  # no heartbeat file: the loop reads stale
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW)
    entries = {r["session"]: r for r in out["records"]}
    assert out["budget"]["skipped"] == []
    for session in ("standard", "second"):
        assert entries[session]["action"] == "kept"
        assert entries[session]["pulse"] == "ok"
        assert len(_pulse_execs(calls, session)) == 2
        assert lease.load_record(repo, session)["last_pulse_at"] == NOW.isoformat()
