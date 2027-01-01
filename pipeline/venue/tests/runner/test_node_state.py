"""The node-state mirror: a fresh route-check on a
node-owned local target prices the node's own evidence -
its samples and its liveness face - mirrored at fire
time. The VM-side liveness pass skips node-owned targets
for the same reason: their faces are the node's own.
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

CFG = {"venue_targets": {"local": {"dlihp-venue": {"node_var": "/node/var"}}}}


def _sample(minutes_ago: float) -> dict:
    at = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return {"at": at.isoformat(), "venue": "dlihp-venue",
            "cores": 16, "errors": [], "jobs": []}


def _face(open_episodes: dict) -> str:
    return json.dumps({"session": "dlihp-venue", "open": open_episodes,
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
    stamp = node_state.refresh_from_node(tmp_path, "dlihp-venue")
    assert stamp is not None
    assert len(store.history("dlihp-venue")) == 3


def test_mirror_replaces_the_liveness_face(tmp_path, monkeypatch):
    (tmp_path / "liveness-dlihp-venue.json").write_text(_face(
        {"pulse-stale": {"since": "2027-01-01T15:50:01+00:00", "detail": "frozen"}}))
    node_face = _face({"idle-capacity": {"since": "2027-01-01T17:00:00+00:00",
                                         "detail": "no live job trees"}})
    _stub_fetch(monkeypatch, samples=[], face=node_face)
    node_state.refresh_from_node(tmp_path, "dlihp-venue")
    mirrored = json.loads((tmp_path / "liveness-dlihp-venue.json").read_text())
    assert set(mirrored["open"]) == {"idle-capacity"}, "the node's face replaces the frozen one"


def test_mirror_noop_without_declaration(tmp_path, monkeypatch):
    monkeypatch.setattr(foundation, "load_config",
                        lambda repo: {"venue_targets": {"local": {"dlihp-venue": {}}}})
    assert node_state.refresh_from_node(tmp_path, "dlihp-venue") is None


def _verdict(tmp_path):
    (tmp_path / "lease-dlihp-venue.json").write_text(
        json.dumps({"venue": "local", "session": "dlihp-venue"}))
    return routecheck.session_verdict("dlihp-venue", var_dir=tmp_path,
                                      runs_dir=tmp_path, fresh=False)


def test_verdict_ok_on_the_nodes_idle_face(tmp_path, monkeypatch):
    _stub_fetch(monkeypatch, samples=[], face=_face(
        {"idle-capacity": {"since": "2027-01-01T17:00:00+00:00", "detail": "capacity available"}}))
    node_state.refresh_from_node(tmp_path, "dlihp-venue")
    verdict, why = _verdict(tmp_path)
    assert verdict == "OK", why


def test_verdict_stale_on_the_nodes_own_blocking_face(tmp_path, monkeypatch):
    _stub_fetch(monkeypatch, samples=[], face=_face(
        {"pulse-stale": {"since": "2027-01-01T15:50:01+00:00", "detail": "the node's own finding"}}))
    node_state.refresh_from_node(tmp_path, "dlihp-venue")
    verdict, why = _verdict(tmp_path)
    assert verdict == "STALE", why
