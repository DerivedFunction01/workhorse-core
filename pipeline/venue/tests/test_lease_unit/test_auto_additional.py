"""Lease unit tests: the auto-acquire duty's additional-session
demands, with stub colab callables (no subprocess). An additional
demand asks for a second live lease of its caller and shape: one
live lease does not satisfy it, and the duty counts live leases
before it consumes the demand."""

from unit_harness import NOW, _auto_stub, gate_permissive, lease, repo  # noqa: F401


def _seed(repo, session, caller, deadline="2026-10-30T01:00:00+00:00"):
    rec = {
        "session": session,
        "shape": "cpu",
        "shape_spec": {"gpu": None, "tpu": None, "high_mem": False},
        "rate_cu_per_hour": 0.08,
        "acquired_at": "2026-10-29T17:00:00+00:00",
        "deadline": deadline,
        "last_used_at": "2026-10-29T17:30:00+00:00",
        "jobs": [],
        "caller": caller,
    }
    lease.save_record(repo, rec)
    return rec


def _records(repo, caller):
    return [r for r in lease.all_records(repo) if r.get("caller") == caller]


def test_request_face_carries_the_additional_marker_only_when_set(repo, tmp_path, monkeypatch):
    """The schema pin: an additional demand's face carries the
    boolean marker; an ordinary demand's face carries no such key,
    so the duty's ordinary reading is untouched by the field's
    existence."""
    lease.write_request(repo, reason="plain", shape="cpu", now_dt=NOW, caller="lane-x")
    assert "additional" not in lease.load_request(repo)
    lease.write_request(repo, reason="second", shape="cpu", now_dt=NOW, caller="lane-x", additional=True)
    assert lease.load_request(repo)["additional"] is True


def test_ordinary_demand_satisfied_by_one_live_lease(repo, tmp_path, monkeypatch):
    """(i) The standing behavior, unchanged: one live lease of the
    caller's at the shape satisfies an ordinary demand — the duty
    consumes it as satisfied-live and creates nothing."""
    monkeypatch.setenv("VENUE_RUNNER_AUTO_ACQUIRE", "1")
    alive = {"standard"}
    stub = _auto_stub(alive)
    _seed(repo, "standard", "lane-x")
    lease.write_request(repo, reason="ordinary", shape="cpu", now_dt=NOW, caller="lane-x")
    out = lease.auto_acquire(stub, repo, now_dt=NOW)
    assert out["action"] == "satisfied-live"
    assert out["session"] == "standard"
    assert lease.load_request(repo) is None
    assert len(_records(repo, "lane-x")) == 1
    assert alive == {"standard"}


def test_additional_demand_not_satisfied_by_one_live_lease(repo, tmp_path, monkeypatch):
    """(ii) One live lease does not consume an additional demand as
    satisfied: the duty mints a parallel lease instead, and the
    demand is consumed by that creation — two live leases of the
    caller's stand after the pass."""
    monkeypatch.setenv("VENUE_RUNNER_AUTO_ACQUIRE", "1")
    alive = {"standard"}
    stub = _auto_stub(alive)
    _seed(repo, "standard", "lane-x")
    lease.write_request(repo, reason="second session", shape="cpu", now_dt=NOW, caller="lane-x", additional=True)
    out = lease.auto_acquire(stub, repo, now_dt=NOW)
    assert out["action"] == "auto-acquired"
    assert out["caller"] == "lane-x"
    assert lease.load_request(repo) is None
    recs = _records(repo, "lane-x")
    assert len(recs) == 2
    assert {r["session"] for r in recs} <= alive


def test_additional_demand_satisfied_once_the_second_lease_stands(repo, tmp_path, monkeypatch):
    """(iii) With two live leases of the caller's at the shape
    already standing, an additional demand reads satisfied-live,
    names both sessions, and creates nothing further."""
    monkeypatch.setenv("VENUE_RUNNER_AUTO_ACQUIRE", "1")
    alive = {"standard", "second-a"}
    stub = _auto_stub(alive)
    _seed(repo, "standard", "lane-x")
    _seed(repo, "second-a", "lane-x", deadline="2026-10-30T03:00:00+00:00")
    lease.write_request(repo, reason="second session", shape="cpu", now_dt=NOW, caller="lane-x", additional=True)
    out = lease.auto_acquire(stub, repo, now_dt=NOW)
    assert out["action"] == "satisfied-live"
    assert set(out["sessions"]) == {"standard", "second-a"}
    assert lease.load_request(repo) is None
    assert len(_records(repo, "lane-x")) == 2
    assert alive == {"standard", "second-a"}


def test_additional_demand_with_no_live_lease_creates_the_first_then_stands(repo, tmp_path, monkeypatch):
    """(iv) An additional demand under a caller with no live lease
    behaves as an ordinary first-session demand: the first pass
    creates the caller's first lease through the ordinary creation
    path (the record carries the demand's caller) and the demand
    stands unconsumed, short of the count; the next pass mints the
    second lease and consumes it."""
    monkeypatch.setenv("VENUE_RUNNER_AUTO_ACQUIRE", "1")
    alive = set()
    stub = _auto_stub(alive)
    lease.write_request(repo, reason="second session", shape="cpu", now_dt=NOW, caller="lane-x", additional=True)
    out = lease.auto_acquire(stub, repo, now_dt=NOW)
    assert out["action"] == "auto-acquired-standing"
    assert out["live"] == 1 and out["want"] == 2
    recs = _records(repo, "lane-x")
    assert len(recs) == 1 and recs[0]["session"] in alive
    assert lease.load_request(repo) is not None
    out = lease.auto_acquire(stub, repo, now_dt=NOW)
    assert out["action"] == "auto-acquired"
    assert len(_records(repo, "lane-x")) == 2
    assert lease.load_request(repo) is None


def test_additional_demand_counts_only_its_own_callers_leases(repo, tmp_path, monkeypatch):
    """The per-caller reading holds on the counting path: another
    caller's live lease at the shape is not counted toward this
    demand's level, so the duty still creates."""
    monkeypatch.setenv("VENUE_RUNNER_AUTO_ACQUIRE", "1")
    alive = {"standard", "other-1"}
    stub = _auto_stub(alive)
    _seed(repo, "standard", "lane-x")
    _seed(repo, "other-1", "lane-y", deadline="2026-10-30T03:00:00+00:00")
    lease.write_request(repo, reason="second session", shape="cpu", now_dt=NOW, caller="lane-x", additional=True)
    out = lease.auto_acquire(stub, repo, now_dt=NOW)
    assert out["action"] == "auto-acquired"
    assert len(_records(repo, "lane-x")) == 2
    assert len(_records(repo, "lane-y")) == 1
