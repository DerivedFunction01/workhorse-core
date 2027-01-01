"""Lease unit tests: a local lease whose door entry is
unavailable in the probing process reads unverified,
never unknown."""


from unit_harness import NOW, lease, repo  # noqa: F401


def _seed_local(repo):
    rec = {
        "session": "hp-local",
        "venue": "local",
        "target": "hp-target",
        "shape": "local-compact",
        "shape_spec": {"gpu": None, "tpu": None, "high_mem": False},
        "rate_cu_per_hour": None,
        "acquired_at": "2026-10-29T17:00:00+00:00",
        "deadline": "2026-10-30T01:00:00+00:00",
        "last_used_at": "2026-10-29T17:30:00+00:00",
        "jobs": [],
    }
    lease.save_record(repo, rec)
    return rec


def test_extend_local_unverified_entry_when_the_door_entry_is_unavailable(repo, monkeypatch):
    _seed_local(repo)
    monkeypatch.setattr(lease.local_venue, "probe_for_record", lambda *a, **k: None)
    monkeypatch.setattr(lease.local_venue, "entry_available_for_record", lambda *a, **k: False)
    out = lease.extend(None, repo, "hp-local", 2, now_dt=NOW)
    assert out["action"] == "extend-unverified-entry"
    assert lease.load_record(repo, "hp-local")["deadline"] == "2026-10-30T01:00:00+00:00"


def test_extend_local_probe_none_with_entry_available_stays_unknown(repo, monkeypatch):
    _seed_local(repo)
    monkeypatch.setattr(lease.local_venue, "probe_for_record", lambda *a, **k: None)
    monkeypatch.setattr(lease.local_venue, "entry_available_for_record", lambda *a, **k: True)
    out = lease.extend(None, repo, "hp-local", 2, now_dt=NOW)
    assert out["action"] == "extend-unknown"
    assert lease.load_record(repo, "hp-local")["deadline"] == "2026-10-30T01:00:00+00:00"
