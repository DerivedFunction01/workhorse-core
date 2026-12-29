"""Lease unit tests: acquire_local's parity ports (venue
parity Batch B1; census 5.9, 5.3, 1.6/5.2).

The pins, against the scratch fixture repo:

1. every local acquire journals one caller-claims line —
   seam "acquire" on a registration, "adopt" on an
   adoption — carrying the Colab journal line's fields
   (ts, session, caller, seam);
2. an adoption first verifies its target's transport
   (the bind-probe analog): a transport that does not
   answer refuses the adoption, named; a live one proceeds;
3. a target pin (target_id) is a preference: an unknown
   pin refuses pin-unavailable, journaling nothing; a
   known pin refused on transport fails over like an
   unpinned acquire, its outcome on the result; only a
   binding pin holds its refusal.
"""

import json

from unit_harness import NOW, cp, lease, repo  # noqa: F401


def _var(tmp_path, monkeypatch):
    var = tmp_path / "var"
    var.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(var))
    return var


def _config(repo):
    return json.loads((repo / "config" / "lease.json").read_text())


def _write_config(repo, cfg):
    (repo / "config" / "lease.json").write_text(json.dumps(cfg, sort_keys=True, separators=(",", ":")))


def _claims(var):
    path = var / "caller-claims.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _plain_config(repo):
    cfg = _config(repo)
    cfg["venue_shapes"] = {"local": [{"id": "local", "label": "Local machine"}]}
    cfg["venue_targets"] = {"local": {"host": "one.invalid", "user": "agent", "session": "local-fixture"}}
    _write_config(repo, cfg)


def _bound_config(repo):
    cfg = _config(repo)
    cfg["venue_shapes"] = {"local": [{"id": "local", "label": "Local machine", "target": "machine-a"}]}
    cfg["venue_targets"] = {"local": {
        "machine-a": {"host": "a.invalid", "user": "agent", "session": "local-a"},
        "machine-b": {"host": "b.invalid", "user": "agent", "session": "local-b"},
    }}
    _write_config(repo, cfg)


def test_acquire_local_journals_created_and_adopted(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _plain_config(repo)
    monkeypatch.setattr(lease.local_venue, "ensure_transport", lambda target: True)
    out = lease.acquire_local(repo, "local", caller="alpha", hours=2, now_dt=NOW)
    assert out["action"] == "created"
    claims = _claims(var)
    assert len(claims) == 1
    assert claims[0]["session"] == "local-fixture"
    assert claims[0]["caller"] == "alpha"
    assert claims[0]["seam"] == "acquire"
    assert claims[0]["ts"]
    out2 = lease.acquire_local(repo, "local", caller="beta", hours=2, now_dt=NOW)
    assert out2["action"] == "adopted"
    claims = _claims(var)
    assert len(claims) == 2
    assert claims[1]["session"] == "local-fixture"
    assert claims[1]["caller"] == "beta"
    assert claims[1]["seam"] == "adopt"


def test_adopt_over_a_dead_transport_refuses(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    out = lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)
    assert out["action"] == "created"
    monkeypatch.setattr(lease.local_venue, "ensure_transport", lambda target: False)
    monkeypatch.setattr(lease.local_venue, "ADOPT_ENSURE_PAUSE_S", 0)
    out2 = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW)
    assert out2["action"] == "refused-transport"
    assert "transport" in out2["reason"]
    # The refusal journals no adoption, and the standing
    # registration is untouched.
    assert [c["seam"] for c in _claims(var)] == ["acquire"]
    assert lease.load_record(repo, "local-a") is not None


def test_adopt_over_a_live_transport_proceeds(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    out = lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)
    assert out["action"] == "created"
    monkeypatch.setattr(lease.local_venue, "ensure_transport", lambda target: True)
    out2 = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW)
    assert out2["action"] == "adopted"
    assert [c["seam"] for c in _claims(var)] == ["acquire", "adopt"]


def test_acquire_local_unknown_pin_refuses(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    out = lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW, target_id="ghost")
    assert out["action"] == "pin-unavailable"
    assert "ghost" in out["reason"]
    # Nothing registered, nothing journaled: the pin is
    # never silently substituted with the shape's binding.
    assert lease.load_record(repo, "local-a") is None
    assert lease.load_record(repo, "local-fixture") is None
    assert _claims(var) == []


def test_acquire_local_pin_binds_the_named_target(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    out = lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW, target_id="machine-b")
    assert out["action"] == "created"
    rec = out["record"]
    assert rec["target"] == "machine-b"
    assert rec["session"] == "local-b"
    claims = _claims(var)
    assert len(claims) == 1
    assert claims[0]["session"] == "local-b"
    assert claims[0]["seam"] == "acquire"


def test_adopt_over_a_flapping_transport_retries_the_ensure(repo, tmp_path, monkeypatch):
    """Route cure, second leg: the adoption
    ensure is consulted under a bounded retry — a route
    whose establishment flaps at minute scale answers
    False inside the window and True on the next ensure,
    and the adoption takes the second answer instead of
    refusing on the first."""
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    out = lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)
    assert out["action"] == "created"
    answers = iter([False, False, True])
    calls = []
    def flaky(target):
        calls.append(target)
        return next(answers)
    monkeypatch.setattr(lease.local_venue, "ensure_transport", flaky)
    monkeypatch.setattr(lease.local_venue, "ADOPT_ENSURE_PAUSE_S", 0)
    out2 = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW)
    assert out2["action"] == "adopted"
    assert len(calls) == 3


def _transport_by_host(monkeypatch, live_hosts):
    monkeypatch.setattr(lease.local_venue, "ensure_transport",
                        lambda target: (target or {}).get("host") in live_hosts)
    monkeypatch.setattr(lease.local_venue, "ADOPT_ENSURE_PAUSE_S", 0)


def test_unpinned_refusal_fails_over_to_standing_registration(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    assert lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)["action"] == "created"
    assert lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW, target_id="machine-b")["action"] == "created"
    _transport_by_host(monkeypatch, {"b.invalid"})
    out = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW)
    assert out["action"] == "adopted"
    assert out["record"]["session"] == "local-b"
    assert out["record"]["target"] == "machine-b"
    claims = _claims(var)
    assert claims[-1]["session"] == "local-b" and claims[-1]["seam"] == "adopt"


def test_unpinned_refusal_fails_over_and_registers_on_validated_target(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    assert lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)["action"] == "created"
    _transport_by_host(monkeypatch, {"b.invalid"})
    out = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW)
    assert out["action"] == "created"
    assert out["record"]["session"] == "local-b"
    assert out["record"]["target"] == "machine-b"
    assert [(c["session"], c["seam"]) for c in _claims(var)] == [
        ("local-a", "acquire"), ("local-b", "acquire")]


def test_unpinned_refusal_stands_when_no_target_validates(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    assert lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)["action"] == "created"
    assert lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW, target_id="machine-b")["action"] == "created"
    _transport_by_host(monkeypatch, set())
    out = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW)
    assert out["action"] == "refused-transport"
    # No adoption and no registration was journaled for the
    # refused dispatch on either target.
    assert [c["seam"] for c in _claims(var)] == ["acquire", "acquire"]


def test_pinned_refusal_fails_over_with_the_pin_face(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    assert lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)["action"] == "created"
    _transport_by_host(monkeypatch, {"b.invalid"})
    out = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW, target_id="machine-a")
    assert out["action"] == "created"
    assert out["record"]["session"] == "local-b"
    assert out["pin_outcome"] == {"target": "machine-a", "outcome": "refused-transport",
                                  "failed_over_to": "machine-b"}


def test_binding_pin_holds_its_refusal(repo, tmp_path, monkeypatch):
    var = _var(tmp_path, monkeypatch)
    _bound_config(repo)
    assert lease.acquire_local(repo, "local", caller="alpha", now_dt=NOW)["action"] == "created"
    _transport_by_host(monkeypatch, {"b.invalid"})
    out = lease.acquire_local(repo, "local", caller="beta", now_dt=NOW, target_id="machine-a",
                              pin_binding=True)
    assert out["action"] == "refused-transport"
    assert out["pin_outcome"]["binding"] is True
    assert lease.load_record(repo, "local-b") is None
