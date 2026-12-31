"""Lease unit tests: named adoption's server-evidence tier —
the assignments read pricing the shape when a tree carries
none of the session's local evidence (no subprocess)."""

import json
from datetime import timedelta

from unit_harness import HELP_TEXT, NOW, cp, lease, plant_kit_config, repo  # noqa: F401

SESSION = "stray-1"
EP = "m-hm-tunnel1"
sessions_mod = getattr(lease.sessions, "sessions", lease.sessions)


def plant_census(repo, monkeypatch, session=SESSION):
    monkeypatch.setenv("HOME", str(repo / "home"))
    state = repo / "home" / ".config" / "colab-cli" / "sessions.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({session: {"url": "https://proxy.invalid/session", "endpoint": EP}}))


def world_stub():
    def stub(*args, **kwargs):
        if args and args[0] == "usage":
            return cp("balance: 500 CU (stub)")
        if args and args[0] == "new":
            return cp(HELP_TEXT)
        return cp("")

    return stub


def wire(monkeypatch, rows):
    calls = []

    def read(*a, **k):
        calls.append(1)
        return rows

    monkeypatch.setattr(sessions_mod, "assignments_list", read)
    return calls


def assignment(accelerator, cls="high_ram", endpoint=EP):
    return {"endpoint": endpoint, "shape_class": cls, "variant": "DEFAULT", "accelerator": accelerator}


def test_server_shape_cpu_highram_binds(repo, monkeypatch):
    plant_census(repo, monkeypatch)
    wire(monkeypatch, [assignment("NONE")])
    out = lease.adopt_orphan(world_stub(), repo, SESSION, hours=4, caller="alpha", now_dt=NOW)
    assert out["action"] == "adopted"
    rec = out["record"]
    assert rec["shape"] == "cpu-highram" and rec["deadline_source"] == "hours"
    assert lease.load_record(repo, SESSION) is not None


def test_server_shape_standard_binds_cpu(repo, monkeypatch):
    plant_census(repo, monkeypatch)
    wire(monkeypatch, [assignment("NONE", cls="standard")])
    out = lease.adopt_orphan(world_stub(), repo, SESSION, hours=4, caller="alpha", now_dt=NOW)
    assert out["action"] == "adopted" and out["record"]["shape"] == "cpu"


def test_server_shape_unreadable_read_stands_ambiguous(repo, monkeypatch):
    plant_census(repo, monkeypatch)
    wire(monkeypatch, None)
    out = lease.adopt_orphan(world_stub(), repo, SESSION, hours=4, caller="alpha", now_dt=NOW)
    assert out["action"] == "adopt-shape-ambiguous" and out["shape_class"] is None
    assert lease.all_records(repo) == []


def test_server_shape_foreign_endpoint_stands_ambiguous(repo, monkeypatch):
    plant_census(repo, monkeypatch)
    wire(monkeypatch, [assignment("NONE", endpoint="m-hm-other")])
    out = lease.adopt_orphan(world_stub(), repo, SESSION, hours=4, caller="alpha", now_dt=NOW)
    assert out["action"] == "adopt-shape-ambiguous"
    assert lease.all_records(repo) == []


def test_server_shape_unknown_accelerator_falls_to_class(repo, monkeypatch):
    plant_census(repo, monkeypatch)
    wire(monkeypatch, [assignment("L4")])
    out = lease.adopt_orphan(world_stub(), repo, SESSION, hours=4, caller="alpha", now_dt=NOW)
    assert out["action"] == "adopted" and out["record"]["shape"] == "cpu-highram"


def test_server_shape_not_consulted_with_local_evidence(repo, monkeypatch):
    plant_census(repo, monkeypatch)
    calls = wire(monkeypatch, [assignment("T4")])
    plant_kit_config(repo, SESSION, deadline=NOW + timedelta(hours=5), acquired_at=NOW - timedelta(hours=1))
    out = lease.adopt_orphan(world_stub(), repo, SESSION, caller="alpha", now_dt=NOW)
    assert out["action"] == "adopted" and out["record"]["shape"] == "cpu-highram"
    assert calls == []
