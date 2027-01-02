"""Lease unit tests: the reap's gate probe pulse against
the cycle budget.
Pins the probe-starvation cure: a pending record's one
"""

import json
import sys

from unit_harness import NOW, cp, gate_permissive, lease, plant_census, repo  # noqa: F401

reap_mod = sys.modules["lease.lifecycle.reap"]

PROVEN = "sess-proven"
PENDING = "sess-pending"
DUE = "sess-due"
PROVEN_HOST = "proven.example"
PENDING_HOST = "pending.example"
DUE_HOST = "due.example"


def seed(repo, session, host, **over):
    rec = {
        "session": session,
        "host": host,
        "shape": "cpu",
        "shape_spec": {"gpu": None, "tpu": None, "high_mem": False},
        "rate_cu_per_hour": 0.08,
        "acquired_at": "2026-10-29T17:00:00+00:00",
        "deadline": "2026-10-30T01:00:00+00:00",
        "last_used_at": "2026-10-29T17:30:00+00:00",
        "jobs": [],
    }
    rec.update(over)
    lease.save_record(repo, rec)
    return rec


def target(call):
    if "-s" in call:
        return call[call.index("-s") + 1]
    return None


def dials(calls, session):
    """Every session-targeting channel call: exec, download,
    upload, stop, new — the acts that reach a session's tunnel."""
    return [c for c in calls if c and c[0] in ("exec", "download", "upload", "stop", "new") and target(c) == session]


def pulse_execs(calls, session):
    return [c for c in dials(calls, session) if c[0] == "exec" and any("lease-pulse" in str(x) for x in c)]


def entry(out, session):
    return next(r for r in out["records"] if r["session"] == session)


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


def test_starved_furniture_still_dials_the_pending_records_probe(repo, monkeypatch):
    """A probe pass: the proven record walks first and its
    freshness download burns the whole budget mid-furniture,
    """
    import time as real_time

    fake = _FakeTime(real_time)
    monkeypatch.setattr(reap_mod, "time", fake)
    monkeypatch.setenv("VENUE_LEASE_REAP_BUDGET_S", "360")
    seed(repo, PROVEN, PROVEN_HOST)
    seed(repo, PENDING, PENDING_HOST, acquired_at="2026-10-29T17:05:00+00:00")
    calls = []
    pulse_counts = {}

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "sessions":
            return cp(json.dumps(sorted({PROVEN, PENDING})))
        if a and a[0] == "download":
            return cp("", rc=1)  # no heartbeat file: the loop reads stale
        if a and a[0] == "exec" and any("lease-pulse" in str(x) for x in a):
            session = a[a.index("-s") + 1]
            pulse_counts[session] = pulse_counts.get(session, 0) + 1
            if pulse_counts[session] == 2:
                fake.now = 1000.0  # the sick channel eats the budget
                return cp("", rc=1)  # the freshness read fails
        return cp("")

    gate = lease.GateScope(pending_hosts=frozenset({PENDING_HOST}), probe_hosts=frozenset({PENDING_HOST}))
    plant_census({PROVEN: f"https://{PROVEN_HOST}", PENDING: f"https://{PENDING_HOST}"})
    out = lease.reap(stub, repo, now_dt=NOW, gate=gate)
    assert entry(out, PROVEN)["pulse"] == "ok"
    pending = entry(out, PENDING)
    assert pending["action"] == "kept"
    # The pending record's furniture never ran — the skip
    # is named in its entry and in the budget report, and
    assert pending["furniture"] == "skipped-budget"
    assert f"furniture:{PENDING}" in out["budget"]["skipped"]
    assert out["budget"]["spent_s"] > out["budget"]["budget_s"]
    # Its probe stands anyway: dialed exactly once, the
    # only dial the record took, and stamped at the pass's
    assert pending["pulse"] == "ok"
    assert pending["gate"] == "probe"
    assert len(pulse_execs(calls, PENDING)) == 1
    assert dials(calls, PENDING) == pulse_execs(calls, PENDING)
    saved = lease.load_record(repo, PENDING)
    assert saved["last_pulse_at"] == NOW.isoformat()
    assert saved["last_pulse_result"] == "ok"
    assert out["gate"] == {"pending_sessions": [PENDING], "probe_sessions": [PENDING]}


def test_pending_record_takes_no_dial_until_its_own_host_is_due(repo):
    """The reservation, entire: on a non-probe pass the
    pending records take no dial at all — the cadenced-pulse
    """
    seed(repo, PENDING, PENDING_HOST)
    seed(repo, DUE, DUE_HOST)
    alive = {PENDING, DUE}

    def run(gate):
        calls = []

        def stub(*a, **k):
            calls.append(a)
            if a and a[0] == "sessions":
                return cp(json.dumps(sorted(alive)))
            if a and a[0] == "download":
                return cp("", rc=1)  # no heartbeat file: the loop reads stale
            return cp("")

        hosts = {PENDING: PENDING_HOST, DUE: DUE_HOST}
        plant_census({name: f"https://{hosts[name]}" for name in alive})
        return lease.reap(stub, repo, now_dt=NOW, gate=gate), calls

    both_pending = frozenset({PENDING_HOST, DUE_HOST})
    out, calls = run(lease.GateScope(pending_hosts=both_pending))
    assert dials(calls, PENDING) == []
    assert dials(calls, DUE) == []
    assert entry(out, PENDING)["pulse"] == "gated"
    assert entry(out, DUE)["pulse"] == "gated"

    out, calls = run(lease.GateScope(pending_hosts=both_pending, probe_hosts=frozenset({DUE_HOST})))
    assert dials(calls, PENDING) == []
    pending = entry(out, PENDING)
    assert pending["pulse"] == "gated"
    assert pending["gate"] == "pending"
    assert "last_pulse_at" not in (lease.load_record(repo, PENDING) or {})
    assert len(pulse_execs(calls, DUE)) == 1
    assert entry(out, DUE)["gate"] == "probe"
    assert lease.load_record(repo, DUE)["last_pulse_at"] == NOW.isoformat()
    assert out["gate"] == {"pending_sessions": sorted([PENDING, DUE]), "probe_sessions": [DUE]}


def test_probe_pass_dials_exactly_once_across_phase_and_furniture(repo):
    """The ordinary probe pass, budget ample: the pending
    record's furniture runs — and the record is still
    """
    seed(repo, PROVEN, PROVEN_HOST)
    seed(repo, PENDING, PENDING_HOST)
    calls = []

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "sessions":
            return cp(json.dumps(sorted({PROVEN, PENDING})))
        if a and a[0] == "download":
            return cp("", rc=1)  # no heartbeat file: the loop reads stale
        return cp("")

    gate = lease.GateScope(pending_hosts=frozenset({PENDING_HOST}), probe_hosts=frozenset({PENDING_HOST}))
    plant_census({PROVEN: f"https://{PROVEN_HOST}", PENDING: f"https://{PENDING_HOST}"})
    out = lease.reap(stub, repo, now_dt=NOW, gate=gate)
    pending = entry(out, PENDING)
    assert "furniture" not in pending
    assert pending["gate"] == "probe"
    assert pending["pulse"] == "ok"
    assert len(pulse_execs(calls, PENDING)) == 1
    assert dials(calls, PENDING) == pulse_execs(calls, PENDING)
    saved = lease.load_record(repo, PENDING)
    assert saved["last_pulse_at"] == NOW.isoformat()
    assert saved["last_pulse_result"] == "ok"
    assert out["gate"] == {"pending_sessions": [PENDING], "probe_sessions": [PENDING]}
