"""Lease unit tests: the reap cycle budget.
Pins the cure for the exit-124s: a pass classifies
every record from ONE shared snapshot, lifecycle legs complete
outside it, and furniture runs whole or not at all. Under the
census contract (venue-refresh Step 16) the snapshot is
sessions.list_snapshot reading the CLI census file, never a
dialed listing: a test's session world is planted in the
census (plant_census / remove_census from the harness), and
the one-snapshot pin counts list_snapshot calls at the
module seam (reap_mod.sessions.list_snapshot).
"""

import sys
from datetime import timedelta

from unit_harness import NOW, cp, lease, plant_census, remove_census, repo, seed_record  # noqa: F401

reap_mod = sys.modules["lease.lifecycle.reap"]


def _seed_second(repo):
    seed_record(repo)
    rec2 = dict(lease.load_record(repo))
    rec2["session"] = "second"
    lease.save_record(repo, rec2)


def test_one_listing_serves_every_verdict(repo, monkeypatch):
    """Two records, one pass: exactly one list_snapshot call
    at the module seam serves both records' state verdicts
    and the pass's unattributed detection. The snapshot's
    world is the planted census, carrying both records'
    names; the colab stub is never dialed for a listing.
    """
    _seed_second(repo)
    plant_census(["standard", "second"])
    calls = []
    real_snapshot = reap_mod.sessions.list_snapshot

    def counting_snapshot(*a, **k):
        calls.append(a)
        return real_snapshot(*a, **k)

    monkeypatch.setattr(reap_mod.sessions, "list_snapshot", counting_snapshot)

    def stub(*a, **k):
        if a and a[0] == "download":
            return cp("", rc=1)  # no heartbeat: launch path, harmless here
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW)
    assert {r["session"]: r["action"] for r in out["records"]} == {"standard": "kept", "second": "kept"}
    assert len(calls) == 1
    assert out["budget"]["skipped"] == []


def test_failed_snapshot_costs_one_retry_sequence(repo):
    """A failed snapshot — the census file removed, so the
    snapshot reads unreadable — classifies every record
    kept-unknown (never dead), with the census read_error
    on the verdict. The retry-count pin is dropped: it
    retired with the Step 16 census contract (a local
    census read has no channel to retry against, so the
    snapshot is a single read, as in test_session_state).
    """
    seed_record(repo)
    remove_census()

    def boom(*a, **k):
        raise AssertionError("the snapshot must not dial the CLI callable")

    out = lease.reap(boom, repo, now_dt=NOW)
    assert out["action"] == "kept-unknown"
    assert out["read_error"] == "census-unreadable"
    assert lease.load_record(repo) is not None


def test_budget_never_skips_lifecycle(repo, monkeypatch):
    """Budget zero: a past-deadline record still releases —
    the budget gates furniture, never lifecycle."""
    monkeypatch.setenv("VENUE_LEASE_REAP_BUDGET_S", "0")
    seed_record(repo)
    plant_census(["standard"])
    calls = []

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "stop":
            # The modeled stop drops the census entry, so the
            # stop seam's alive re-read sees the session gone.
            plant_census(())
            return cp("")
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW + timedelta(days=2))
    assert out["action"] == "released-deadline"
    assert lease.load_record(repo) is None
    assert not [c for c in calls if c and c[0] == "exec"]
    assert out["budget"]["skipped"] == ["listeners:standard"]


def test_budget_skips_furniture_whole(repo, monkeypatch):
    """Budget zero on a kept record: the furniture is
    skipped whole — no identity exec, no freshness
    """
    monkeypatch.setenv("VENUE_LEASE_REAP_BUDGET_S", "0")
    seed_record(repo)
    plant_census(["standard"])
    calls = []

    def stub(*a, **k):
        calls.append(a)
        return cp("")

    out = lease.reap(stub, repo, now_dt=NOW)
    assert out["action"] == "kept"
    entry = out["records"][0]
    assert entry["furniture"] == "skipped-budget"
    assert entry["pulse"] == "ok"
    assert "keepalive" not in entry
    assert lease.load_record(repo)["last_pulse_at"] == NOW.isoformat()
    # The pulse's exec is the only dial the pass made: no
    # identity exec, no freshness download, no upload.
    assert not [c for c in calls if c and c[0] in ("download", "upload")]
    assert not [c for c in calls if c and c[0] == "exec" and not any("lease-pulse" in str(x) for x in c)]
    assert "furniture:standard" in out["budget"]["skipped"]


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


def _stale_keepalive_stub(calls, on_download=None):
    """A world whose keepalive loop reads stale. Freshness is
    exec-class under the current contract (keepalive.exec_fresh
    rides kernel_pulse, the lease-pulse exec): the cadenced
    pulse — the first lease-pulse exec of the pass — answers,
    and the furniture phase's freshness pulse — the second —
    fails, so a launch is owed. on_download fires on that
    freshness pulse (the read that used to be the heartbeat
    download). Other execs (identity probe, keepalive launch)
    answer clean.
    """
    plant_census(["standard"])
    pulse_execs = {"n": 0}

    def stub(*a, **k):
        calls.append(a)
        if a and a[0] == "exec" and any("lease-pulse" in str(x) for x in a):
            pulse_execs["n"] += 1
            if pulse_execs["n"] == 1:
                return cp("")
            if on_download is not None:
                on_download()
            return cp("", rc=1)  # the freshness pulse fails: stale
        if a and a[0] == "download":
            return cp("", rc=1)
        return cp("")

    return stub


def test_stale_keepalive_launch_deferred_when_budget_expires(repo, monkeypatch):
    """The freshness read happens inside the budget; by the
    launch phase the budget is gone, so no upload is attempted
    """
    import time as real_time

    fake = _FakeTime(real_time)
    monkeypatch.setattr(reap_mod, "time", fake)
    monkeypatch.setenv("VENUE_LEASE_REAP_BUDGET_S", "360")
    seed_record(repo)
    calls = []
    stub = _stale_keepalive_stub(calls, on_download=lambda: setattr(fake, "now", 1000.0))
    out = lease.reap(stub, repo, now_dt=NOW)
    entry = out["records"][0]
    assert entry["keepalive"] == "launch-deferred"
    assert entry["pulse"] == "ok"
    assert not [c for c in calls if c and c[0] == "upload"]
    assert "keepalive-launch:standard" in out["budget"]["skipped"]


def test_stale_keepalive_launches_in_the_deferred_phase(repo):
    """Ample budget: the launch the furniture phase owed
    executes in the launch phase and its verdict lands on the
    """
    seed_record(repo)
    calls = []
    stub = _stale_keepalive_stub(calls)
    out = lease.reap(stub, repo, now_dt=NOW)
    entry = out["records"][0]
    assert entry["keepalive"] == "launched"
    assert entry["pulse"] == "ok"
    assert [c for c in calls if c and c[0] == "upload"]
