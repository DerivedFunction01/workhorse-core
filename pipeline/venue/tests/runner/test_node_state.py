"""The node-state mirror: a fresh route-check on a
node-owned local target prices the node's own evidence -
its samples and its liveness face - mirrored at fire
time, the target's lease record standing only in the
node's own var.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.runner import node_state, routecheck  # noqa: E402
from sync.runner.venue_sample import SampleStore  # noqa: E402
import sync.lease.core.foundation as foundation  # noqa: E402

CFG = {"venue_targets": {"local": {"other-family-00": {"node_var": "/node/var"}}}}


def _sample(minutes_ago: float) -> dict:
    at = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return {"at": at.isoformat(), "venue": "other-family-00",
            "cores": 16, "errors": [], "jobs": []}


def _face(open_episodes: dict) -> str:
    return json.dumps({"session": "other-family-00", "open": open_episodes,
                       "updated_at": datetime.now(timezone.utc).isoformat()})


def _stub_fetch(monkeypatch, *, samples=(), face=None):
    def fetch(var_dir, target, remote_path, run):
        if remote_path.endswith(".jsonl"):
            return "\n".join(json.dumps(s) for s in samples)
        if remote_path.endswith(".json"):
            return face
        return None

    monkeypatch.setattr(node_state, "_fetch_text", fetch)
    monkeypatch.setattr(foundation, "load_config", lambda repo: CFG)


def test_mirror_appends_only_newer_samples(tmp_path, monkeypatch):
    store = SampleStore(root=tmp_path)
    store.append(_sample(30))
    _stub_fetch(monkeypatch, samples=[_sample(20), _sample(2)], face=None)
    stamp = node_state.refresh_from_node(tmp_path, "other-family-00")
    assert stamp is not None
    assert len(store.history("other-family-00")) == 3


def test_mirror_replaces_the_liveness_face(tmp_path, monkeypatch):
    (tmp_path / "liveness-other-family-00.json").write_text(_face(
        {"pulse-stale": {"since": "2027-01-01T15:50:01+00:00", "detail": "frozen"}}))
    node_face = _face({"idle-capacity": {"since": "2027-01-01T17:00:00+00:00",
                                         "detail": "no live job trees"}})
    _stub_fetch(monkeypatch, samples=[], face=node_face)
    node_state.refresh_from_node(tmp_path, "other-family-00")
    mirrored = json.loads((tmp_path / "liveness-other-family-00.json").read_text())
    assert set(mirrored["open"]) == {"idle-capacity"}, "the node's face replaces the frozen one"


def test_mirror_noop_without_declaration(tmp_path, monkeypatch):
    monkeypatch.setattr(foundation, "load_config",
                        lambda repo: {"venue_targets": {"local": {"other-family-00": {}}}})
    assert node_state.refresh_from_node(tmp_path, "other-family-00") is None


def _verdict(tmp_path):
    (tmp_path / "lease-other-family-00.json").write_text(
        json.dumps({"venue": "local", "session": "other-family-00"}))
    return routecheck.session_verdict("other-family-00", var_dir=tmp_path,
                                      runs_dir=tmp_path, fresh=False)


def test_verdict_ok_on_the_nodes_idle_face(tmp_path, monkeypatch):
    _stub_fetch(monkeypatch, samples=[], face=_face(
        {"idle-capacity": {"since": "2027-01-01T17:00:00+00:00", "detail": "capacity available"}}))
    node_state.refresh_from_node(tmp_path, "other-family-00")
    verdict, why = _verdict(tmp_path)
    assert verdict == "OK", why


def test_verdict_stale_on_the_nodes_own_blocking_face(tmp_path, monkeypatch):
    _stub_fetch(monkeypatch, samples=[], face=_face(
        {"pulse-stale": {"since": "2027-01-01T15:50:01+00:00", "detail": "the node's own finding"}}))
    node_state.refresh_from_node(tmp_path, "other-family-00")
    verdict, why = _verdict(tmp_path)
    assert verdict == "STALE", why


def test_mirror_writes_ride_the_platform_writer(tmp_path, monkeypatch):
    """The mirror's writes never touch the lease binding:
    with the binding's write raising, the face still lands
    through the platform writer."""
    writes = {}

    class _Writer:
        @staticmethod
        def staged_write(path, data, mode=None):
            writes[str(path)] = data

    def _raise(*a, **k):
        raise RuntimeError("the performed binding is not stood in here")

    monkeypatch.setattr(foundation, "staged_write", _raise)
    monkeypatch.setattr(foundation, "WRITER", _Writer)
    _stub_fetch(monkeypatch, samples=[], face=_face(
        {"idle-capacity": {"since": "2027-01-01T17:00:00+00:00", "detail": "capacity available"}}))
    node_state.refresh_from_node(tmp_path, "other-family-00")
    dest = str(tmp_path / "liveness-other-family-00.json")
    assert dest in writes, "the mirrored face landed through the platform writer"


def test_mirror_fresh_runs_on_the_config_declaration(tmp_path, monkeypatch):
    """mirror_fresh gates on the config declaration alone:
    no lease record stands in this var (the record's home
    is the node's var), and the mirror still runs."""
    _stub_fetch(monkeypatch, samples=[_sample(1)], face=None)
    node_state.mirror_fresh(tmp_path, "other-family-00")
    store = SampleStore(root=tmp_path)
    assert len(store.history("other-family-00")) == 1


def test_mirror_carries_the_heartbeat_face(tmp_path, monkeypatch):
    def fetch(var_dir, target, remote_path, run):
        if remote_path.endswith("duty-heartbeat.json"):
            return json.dumps({"at": "2027-01-01T18:00:00+00:00"})
        return None

    monkeypatch.setattr(node_state, "_fetch_text", fetch)
    monkeypatch.setattr(foundation, "load_config", lambda repo: CFG)
    node_state.refresh_from_node(tmp_path, "other-family-00")
    mirrored = json.loads((tmp_path / "duty-heartbeat-other-family-00.json").read_text())
    assert mirrored["at"] == "2027-01-01T18:00:00+00:00"
