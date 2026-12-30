"""Discovery resolver specimens: name/tag matching, the
cache's write/invalidate/re-resolve, the route-check
defect face, and the host-state verdict split."""

import importlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from unit_harness import NOW, lease, repo  # noqa: F401

CHECKOUT = Path(__file__).resolve().parent.parent.parent


def _discovery():
    return importlib.import_module("lease.lifecycle.discovery")


def _stamp(when):
    return when.isoformat().replace("+00:00", "Z")


def _device(name="venue-node", ip="100.64.0.9", seen=None, tags=None):
    return {
        "id": "node-1",
        "name": f"{name}.tailnet.ts.net",
        "hostname": name,
        "addresses": [ip],
        "created": "2026-10-01T00:00:00Z",
        "lastSeen": _stamp(seen or NOW),
        "tags": tags or [],
    }


def _migrated(**kw):
    target = {
        "host": "127.0.0.1",
        "port": 2222,
        "user": "agent",
        "session": "venue-node",
        "node_name": "venue-node",
    }
    target.update(kw)
    return target


def _fetch(devices, calls):
    def fetch():
        calls.append(1)
        return devices

    return fetch


def test_name_and_tag_matching_selects_the_tagged_record(repo):
    d = _discovery()
    tagged = _device(ip="100.64.0.9", tags=["tag:venue"])
    untagged = _device(ip="100.64.0.10")
    res = d.resolve("venue-node", _migrated(tag="venue"), now_dt=NOW,
                    fetch=_fetch([untagged, tagged], []), repo=repo)
    assert res["state"] == "fresh"
    assert res["address"] == "100.64.0.9"


def test_tag_mismatch_is_absent_and_no_dest(repo):
    d = _discovery()
    devices = [_device(tags=["tag:other"])]
    res = d.resolve("venue-node", _migrated(tag="venue"), now_dt=NOW,
                    fetch=_fetch(devices, []), repo=repo)
    assert res["state"] == "absent"
    assert d.dest_for(_migrated(tag="venue"), repo=repo,
                      fetch=_fetch(devices, []), now_dt=NOW) is None


def test_name_only_matching_before_migration(repo):
    d = _discovery()
    res = d.resolve("venue-node", _migrated(), now_dt=NOW,
                    fetch=_fetch([_device()], []), repo=repo)
    assert res["state"] == "fresh"
    assert res["address"] == "100.64.0.9"


def test_unmigrated_target_keeps_the_configured_dest(repo):
    d = _discovery()
    target = {"host": "127.0.0.1", "user": "agent",
              "fwd_dest": ["100.64.0.9", 22]}
    assert d.dest_for(target) == ("100.64.0.9", 22)


def test_resolution_writes_the_cache_and_serves_it(repo):
    d = _discovery()
    calls = []
    fetch = _fetch([_device()], calls)
    res = d.resolve("venue-node", _migrated(), now_dt=NOW,
                    fetch=fetch, repo=repo)
    assert res["address"] == "100.64.0.9"
    entry = d.cache_read("venue-node", repo=repo)
    assert entry["address"] == "100.64.0.9"
    assert entry["created"] == "2026-10-01T00:00:00Z"
    assert entry["resolved_at"] == NOW.isoformat()
    again = d.resolve("venue-node", _migrated(), now_dt=NOW,
                      fetch=fetch, repo=repo)
    assert again["cached"] is True
    assert len(calls) == 1


def test_invalidate_and_stale_entry_reresolve_in_one_read(repo):
    d = _discovery()
    calls = []
    fetch = _fetch([_device()], calls)
    d.resolve("venue-node", _migrated(), now_dt=NOW, fetch=fetch, repo=repo)
    assert d.invalidate("venue-node", repo=repo) is True
    assert d.cache_read("venue-node", repo=repo) is None
    d.resolve("venue-node", _migrated(), now_dt=NOW, fetch=fetch, repo=repo)
    assert len(calls) == 2
    stale = dict(d.cache_read("venue-node", repo=repo))
    stale["resolved_at"] = _stamp(NOW - timedelta(hours=2))
    d.cache_write("venue-node", stale, repo=repo)
    d.resolve("venue-node", _migrated(), now_dt=NOW, fetch=fetch, repo=repo)
    assert len(calls) == 3


def test_failed_read_serves_the_cache_and_never_fabricates(repo):
    d = _discovery()
    d.resolve("venue-node", _migrated(), now_dt=NOW,
              fetch=_fetch([_device()], []), repo=repo)

    def boom():
        raise OSError("control plane unreachable")

    res = d.resolve("venue-node", _migrated(), now_dt=NOW,
                    fetch=boom, repo=repo, force=True)
    assert res["address"] == "100.64.0.9"
    empty = d.resolve("other-node", _migrated(node_name="other-node"),
                      now_dt=NOW, fetch=boom, repo=repo)
    assert empty["state"] == "unknown"
    assert empty["address"] is None


def test_host_state_verdict_split(repo):
    d = _discovery()
    fresh = _device(seen=NOW - timedelta(minutes=3))
    stale = _device(seen=NOW - timedelta(hours=2))
    assert d.device_state(fresh, NOW) == "fresh"
    assert d.device_state(stale, NOW) == "stale"
    assert d.device_state(None, NOW) == "absent"


def test_bearer_seam_rides_the_fake_transport(repo):
    d = _discovery()
    d._reset_memo()
    seen = []

    def http(method, url, headers, body=None):
        seen.append((method, url, headers.get("Authorization")))
        return 200, json.dumps({"devices": [_device()]})

    env = {"VENUE_TAILSCALE_BEARER": "tok-1"}
    devices = d.fetch_devices(http=http, env=env)
    assert devices[0]["hostname"] == "venue-node"
    assert len(seen) == 1
    assert seen[0][0] == "GET"
    assert seen[0][1].endswith("/tailnet/-/devices")
    assert seen[0][2] == "Bearer tok-1"


def test_bearer_falls_back_to_the_read_client_exchange(repo, tmp_path,
                                                        monkeypatch):
    d = _discovery()
    d._reset_memo()
    d._EXCHANGE.update({"token": "", "expires_at": 0.0})
    store = tmp_path / "read-client.env"
    store.write_text("TAILSCALE_READ_CLIENT_ID=cid\n"
                     "TAILSCALE_READ_CLIENT_SECRET=sec\n")
    monkeypatch.setattr(d, "_CLIENT_FILE_DEFAULT", str(store))
    monkeypatch.setattr(d.foundation, "env", {})
    seen = []

    def http(method, url, headers, body=None):
        seen.append((method, url))
        if url.endswith("/oauth/token"):
            return 200, json.dumps(
                {"access_token": "minted-1", "expires_in": 3600})
        return 200, json.dumps({"devices": [_device()]})

    devices = d.fetch_devices(http=http)
    assert devices[0]["hostname"] == "venue-node"
    assert [s[1].rsplit("/", 1)[-1] for s in seen] == ["token", "devices"]
    assert d.bearer_token(http=http) == "minted-1"
    assert len(seen) == 2


def test_no_credential_is_a_failed_read_not_a_verdict(repo, monkeypatch):
    d = _discovery()
    d._reset_memo()
    monkeypatch.setattr(d, "bearer_token", lambda env=None, http=None: "")
    try:
        d.fetch_devices(env={})
        raise AssertionError("a credential-less read must fail")
    except RuntimeError:
        pass
    res = d.resolve("venue-node", _migrated(), now_dt=NOW, repo=repo)
    assert res["state"] == "unknown"
    assert res["address"] is None


def test_mesh_face_for_a_migrated_target(repo, monkeypatch):
    lv = lease.local_venue
    d = _discovery()
    cfg = {"venue_targets": {"local": {"venue-node": _migrated()}}}
    (repo / "config" / "lease.json").write_text(json.dumps(cfg))
    monkeypatch.setattr(
        d, "device_list",
        lambda fetch=None: [_device(seen=NOW - timedelta(minutes=3))])
    face = lv.host_mesh(repo, target_id="venue-node", now_dt=NOW)
    assert face["state"] == "on-mesh"
    monkeypatch.setattr(
        d, "device_list",
        lambda fetch=None: [_device(seen=NOW - timedelta(hours=2))])
    face = lv.host_mesh(repo, target_id="venue-node",
                        now_dt=NOW + timedelta(minutes=10))
    assert face["state"] == "off-mesh"
    monkeypatch.setattr(d, "device_list", lambda fetch=None: [])
    face = lv.host_mesh(repo, target_id="venue-node",
                        now_dt=NOW + timedelta(minutes=20))
    assert face["state"] == "off-mesh"


def test_fwd_dest_for_a_migrated_target_resolves(repo, monkeypatch):
    lv = lease.local_venue
    d = _discovery()
    monkeypatch.setattr(
        d, "device_list", lambda fetch=None: [_device(ip="100.64.0.9")])
    assert lv._fwd_dest(_migrated()) == ("100.64.0.9", 22)
    monkeypatch.setattr(d, "device_list", lambda fetch=None: [])
    d.invalidate("venue-node", repo=None)
    assert lv._fwd_dest(_migrated()) is None


def test_route_check_defect_face(repo, monkeypatch):
    from module_loader import load_module

    rc = load_module("route_check_spec", CHECKOUT / "var" / "route-check.py")
    assert rc.hand_set_dest({"fwd_dest": ["100.64.0.9", 22]}) is True
    assert rc.hand_set_dest({"node_name": "venue-node"}) is False
    assert rc.discovery_face("venue-node", {"node_name": None}) is None
    d = _discovery()
    monkeypatch.setattr(d, "cache_read", lambda *a, **k: None)
    monkeypatch.setattr(d, "cache_write", lambda *a, **k: None)
    monkeypatch.setattr(
        d, "device_list",
        lambda fetch=None: [_device(
            ip="100.64.0.9", seen=datetime.now(timezone.utc))])
    face = rc.discovery_face("venue-node", _migrated())
    assert face["state"] == "fresh"
    assert face["address"] == "100.64.0.9"
