#!/usr/bin/env python3
"""The host-mesh separation read for a local target: when
a target's container does not answer, whether its HOST
stands on the tailnet at all. The two faces route
differently — host off-mesh is the machine's power or
network, host on-mesh with a silent container is the
stack's own recovery ladder — and an undifferentiated
unreachable handed both to the owner as one errand.
The read never verdicts: every failure is unknown."""

import json
import urllib.request
from datetime import timezone

_API_BASE = "https://api.tailscale.com/api/v2"
_ON_MESH_WITHIN_S = 600


def _parse_ts(value):
    from datetime import datetime

    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def classify(devices, tailnet_ip, now_dt):
    """The mesh face for one tailnet address over a device
    list of the control plane's shape: on-mesh when the
    matching device was seen within the bound, off-mesh
    when it stands older, unknown when no device matches
    or its stamp is unreadable."""
    for device in devices or []:
        if tailnet_ip not in (device.get("addresses") or []):
            continue
        seen = _parse_ts(device.get("lastSeen"))
        if seen is None:
            return {"state": "unknown", "last_seen": None}
        age = (now_dt - seen).total_seconds()
        state = "on-mesh" if age <= _ON_MESH_WITHIN_S else "off-mesh"
        return {"state": state, "last_seen": seen.isoformat()}
    return {"state": "unknown", "last_seen": None}


def fetch_devices(api_key, timeout=20):
    """The tailnet's device list from the control plane.
    Raises on any failure; the caller degrades to unknown."""
    request = urllib.request.Request(
        f"{_API_BASE}/tailnet/-/devices",
        headers={"Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode())
    return payload.get("devices") or []


def host_mesh(tailnet_ip, now_dt, *, api_key, fetch=fetch_devices):
    """The classified mesh face for one address. An absent
    key or a failed read is unknown, never a verdict."""
    if not tailnet_ip or not api_key:
        return {"state": "unknown", "last_seen": None}
    try:
        devices = fetch(api_key)
    except Exception:
        return {"state": "unknown", "last_seen": None}
    return classify(devices, tailnet_ip, now_dt)
