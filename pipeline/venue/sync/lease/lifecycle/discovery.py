"""Discovery: a local target's node address resolved at
dial time from the tailnet's own device record, never
from a hand-recorded address. The read rides one
injected bearer credential whose form stands open."""

import ipaddress
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ..core import foundation
from . import mesh_state

_API_BASE = "https://api.tailscale.com/api/v2"
_DEVICES_PATH = "/tailnet/-/devices"
FRESH_S = 15 * 60
_MEMO_TTL_S = 30


# --- credential -------------------------------------------------------
# One seam: bearer_token() returns the configured
# bearer, else the read client's own exchange.

_BEARER_ENV = "VENUE_TAILSCALE_BEARER"
_CLIENT_FILE_ENV = "VENUE_TAILSCALE_READ_CLIENT_FILE"
_CLIENT_FILE_DEFAULT = "/home/hatch/workspace/.keys/tailscale-read-client.env"
_EXCHANGE = {"token": "", "expires_at": 0.0}


def _read_client(http=None):
    """A bearer minted from the planted read client:
    the OAuth client-credentials exchange, memoized
    in-process. Empty on any failure."""
    now = time.time()
    if _EXCHANGE["token"] and now < _EXCHANGE["expires_at"] - 60:
        return _EXCHANGE["token"]
    path = foundation.env.get(_CLIENT_FILE_ENV) or _CLIENT_FILE_DEFAULT
    try:
        fields = {}
        for line in Path(path).read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                fields[key.strip()] = value.strip()
        body = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": fields["TAILSCALE_READ_CLIENT_ID"],
            "client_secret": fields["TAILSCALE_READ_CLIENT_SECRET"],
        }).encode()
        status, text = (http or _http)(
            "POST", _API_BASE + "/oauth/token",
            {"Content-Type": "application/x-www-form-urlencoded"}, body)
        if status != 200:
            return ""
        payload = json.loads(text)
        token = payload.get("access_token") or ""
        if token:
            _EXCHANGE.update({
                "token": token,
                "expires_at": now + float(payload.get("expires_in") or 3600)})
        return token
    except Exception:  # noqa: BLE001 — no credential, no read
        return ""


def bearer_token(env=None, http=None):
    """The bearer <redacted> for the device-list read:
    the offered mapping, else the venue environment,
    else the read client's exchange."""
    if env is not None:
        return env.get(_BEARER_ENV) or ""
    return foundation.env.get(_BEARER_ENV) or _read_client(http=http)


def _http(method, url, headers, body=None):
    """One HTTP call: (status, text). HTTP errors are
    answers; a transport failure raises, and the caller
    degrades — the mesh read's form."""
    req = urllib.request.Request(url, data=body, method=method)
    for name, value in headers.items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


# --- the device-list read ---------------------------------------------


def fetch_devices(http=None, env=None):
    """The tailnet's device list from the control plane,
    under the seam's bearer <redacted> Raises on any
    failure; the caller degrades to unknown."""
    token = bearer_token(env=env, http=http)
    if not token:
        raise RuntimeError("no control-plane credential stands")
    status, text = (http or _http)(
        "GET", _API_BASE + _DEVICES_PATH,
        {"Authorization": f"Bearer {token}"})
    if status != 200:
        raise RuntimeError(f"the devices read answered {status}")
    return json.loads(text).get("devices") or []


_MEMO = {"devices": None, "at": 0.0}


def device_list(fetch=None):
    """The resolver's device-list read: an injected
    fetch stands in for the live read (the test form);
    the live read is memoized in-process."""
    if fetch is not None:
        return fetch()
    now = time.monotonic()
    if _MEMO["devices"] is not None and now - _MEMO["at"] <= _MEMO_TTL_S:
        return _MEMO["devices"]
    devices = fetch_devices()
    _MEMO.update({"devices": devices, "at": now})
    return devices


def _reset_memo():
    """Drop the in-process device-list memo (the test
    form: each specimen reads its own list)."""
    _MEMO.update({"devices": None, "at": 0.0})


# --- matching ---------------------------------------------------------


def _names(device):
    """The names a device record answers to: its
    hostname, its full DNS name, and that name's first
    label (funnel_grant's resolution form)."""
    name = device.get("name") or ""
    return {device.get("hostname") or "", name, name.split(".")[0]}


def _tag_form(tag):
    """A target's tag in the device record's form: the
    record carries tags prefixed, the config may not."""
    return tag if tag.startswith("tag:") else f"tag:{tag}"


def match_device(devices, node_name, tag=None):
    """The device record standing under a node name,
    narrowed to the target's tag when it declares one.
    None when no record stands under the name."""
    for device in devices or []:
        if node_name not in _names(device):
            continue
        if tag:
            carried = device.get("tags") or []
            if _tag_form(tag) not in carried and tag not in carried:
                continue
        return device
    return None


def _match_by_address(devices, address):
    """The device record carrying one address — the
    pre-migration bridge: a target with no planted node
    name is found by the address it stands on today."""
    for device in devices or []:
        if address in (device.get("addresses") or []):
            return device
    return None


def device_state(device, now_dt):
    """A matched record's connected face: "fresh" when
    seen within the mesh bound, "stale" when older —
    the host-state distinction the verdicts price."""
    if device is None:
        return "absent"
    seen = mesh_state._parse_ts(device.get("lastSeen"))
    if seen is None:
        return "stale"
    age = (now_dt - seen).total_seconds()
    return "fresh" if age <= mesh_state._ON_MESH_WITHIN_S else "stale"


def _node_address(device, target):
    """The node's current tailnet IPv4 from its record:
    the address on the target's overlay network when one
    is declared, else the first IPv4 it carries."""
    network = None
    overlay = target.get("overlay_network")
    if overlay:
        try:
            network = ipaddress.ip_network(overlay)
        except ValueError:
            network = None
    fallback = None
    for addr in device.get("addresses") or []:
        try:
            parsed = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if not isinstance(parsed, ipaddress.IPv4Address):
            continue
        if network is not None and parsed in network:
            return addr
        if fallback is None:
            fallback = addr
    return fallback


def configured_dest(target):
    """The standing configured destination, parsed: the
    pre-migration bridge and the fallback while the
    field stands (step 5 deletes it)."""
    dest = target.get("fwd_dest") if isinstance(target, dict) else None
    if isinstance(dest, list) and len(dest) == 2 and dest[0]:
        try:
            return str(dest[0]), int(dest[1])
        except (TypeError, ValueError):
            return None
    return None


def _dest_port(target):
    """The destination port a resolution carries: the
    standing field's port while it stands, else the
    node's SSH port (the funnel backend's form)."""
    dest = configured_dest(target)
    return dest[1] if dest is not None else 22


# --- the discovery cache ----------------------------------------------
# Var-class state, written only here: the resolved
# address and its stamps. Never lease config.


def _cache_dir(repo=None, cache_dir=None):
    """The cache's home: the caller's var dir, else the
    venue tree's own var (the state a var/ tool reads)."""
    if cache_dir is not None:
        return Path(cache_dir)
    if repo is not None:
        return foundation.var_dir(repo)
    offered = foundation.env.get("VENUE_RUNNER_VAR")
    return Path(offered) if offered else foundation.venue_dir() / "var"


def _cache_name(target_id):
    """The cache file for one target, its id made
    path-safe (the probe cache's form)."""
    safe = "".join(
        c if c.isalnum() or c in "-_" else "-" for c in (target_id or "local"))
    return f"discovery-{safe}.json"


def cache_age_s(entry, now_dt):
    """The standing age of a cache entry, from its
    resolution stamp; None when the stamp does not
    parse or stands in the future."""
    try:
        resolved = foundation.parse_dt(entry["resolved_at"])
    except (KeyError, TypeError, ValueError):
        return None
    if resolved.tzinfo is None:
        resolved = resolved.replace(tzinfo=timezone.utc)
    age = (now_dt - resolved).total_seconds()
    return age if age >= 0 else None


def cache_read(target_id, repo=None, cache_dir=None):
    """The standing cache entry for a target, or None
    when none stands or it does not parse."""
    entry = foundation.load_json(
        _cache_dir(repo, cache_dir) / _cache_name(target_id), None)
    return entry if isinstance(entry, dict) else None


def cache_write(target_id, entry, repo=None, cache_dir=None):
    """Write one resolution to the cache (staged sibling
    + rename, the record discipline). Best-effort: a
    failed write costs a re-resolution, never a read."""
    try:
        foundation.staged_write(
            _cache_dir(repo, cache_dir) / _cache_name(target_id),
            json.dumps(entry).encode())
    except Exception:
        pass


def invalidate(target_id, repo=None, cache_dir=None):
    """Drop a target's cache entry — the failed-leg act:
    the entry that fed a failed dial is removed, and
    the next resolve re-reads the control plane."""
    try:
        (_cache_dir(repo, cache_dir) / _cache_name(target_id)).unlink()
        return True
    except OSError:
        return False


# --- resolution -------------------------------------------------------


def _from_entry(entry, now_dt):
    """A resolution read off a cache entry: its state is
    priced from the record's last-seen stamp, never
    from the entry's age alone."""
    return {
        "state": device_state(
            {"lastSeen": entry.get("last_seen")}, now_dt),
        "address": entry.get("address"),
        "port": entry.get("port"),
        "name": entry.get("name"),
        "created": entry.get("created"),
        "resolved_at": entry.get("resolved_at"),
        "device_id": entry.get("device_id"),
        "cached": True,
    }


def _unknown():
    """The no-evidence resolution: no credential, a
    failed read, and nothing cached — never a verdict."""
    return {"state": "unknown", "address": None, "port": None,
            "name": None, "created": None, "resolved_at": None,
            "device_id": None, "cached": False}


def resolve(target_id, target, now_dt=None, fetch=None,
            repo=None, cache_dir=None, force=False):
    """One target's resolution from its device record,
    served from the discovery cache while fresh,
    re-resolved when stale or forced."""
    now = now_dt or datetime.now(timezone.utc)
    target = target if isinstance(target, dict) else {}
    node_name = target.get("node_name")
    entry = cache_read(target_id, repo=repo, cache_dir=cache_dir)
    if entry is not None and not force:
        age = cache_age_s(entry, now)
        if age is not None and age <= FRESH_S and (
                not node_name or entry.get("name") == node_name):
            return _from_entry(entry, now)
    try:
        devices = device_list(fetch=fetch)
    except Exception:
        return _from_entry(entry, now) if entry is not None else _unknown()
    device = None
    if node_name:
        device = match_device(devices, node_name, target.get("tag"))
    if device is None:
        bridge = configured_dest(target)
        if bridge is not None:
            device = _match_by_address(devices, bridge[0])
    if device is None:
        return {"state": "absent", "address": None, "port": None,
                "name": node_name, "created": None,
                "resolved_at": now.isoformat(), "device_id": None,
                "cached": False}
    address = _node_address(device, target)
    entry = {
        "target": target_id,
        "name": node_name or (device.get("name") or "").split(".")[0],
        "address": address,
        "port": _dest_port(target),
        "device_id": device.get("id"),
        "created": device.get("created"),
        "last_seen": device.get("lastSeen"),
        "resolved_at": now.isoformat(),
    }
    cache_write(target_id, entry, repo=repo, cache_dir=cache_dir)
    return _from_entry(entry, now)


def dest_for(target, target_id=None, repo=None, cache_dir=None,
             fetch=None, now_dt=None):
    """The CONNECT destination for one target: a migrated
    target resolves or returns None (no silent fallback);
    an unmigrated target keeps its configured destination."""
    if not isinstance(target, dict):
        return None
    if not target.get("node_name"):
        return configured_dest(target)
    res = resolve(target_id or target.get("session") or "local",
                  target, now_dt=now_dt, fetch=fetch,
                  repo=repo, cache_dir=cache_dir)
    if res["state"] in ("fresh", "stale") and res["address"]:
        return res["address"], int(res["port"] or 22)
    return None
