"""The catalog keeper: the sampler keeps the one file
true. config/lease.json's venue_shapes is the single
source for target and shape names; this module's checks
compare the catalog's entry for a node against what the
node itself reports - its own target name in its own
config, its hostname, its distro - and price the two
faces the keeper stamps: drift (the catalog's label for
the node disagrees with the node's reported name, or no
entry names the node at all) and identity change (the
node's reported name, host, or distro differs from the
last record). The keeper runs in the node's own pass,
beside the sampler leg that observes it; a restart-only
reconcile was considered and rejected - identity drift
between restarts would stand unobserved, and the
sampler's cadence is the standing observation.
"""

import json
import socket
from pathlib import Path


def self_report(repo) -> dict:
    """What this node reports about itself: its target
    name from its own config (the local targets' sole
    key, in the node's own tree), its hostname, and its
    distro id from /etc/os-release."""
    name = None
    try:
        cfg = json.loads((Path(repo) / "config" / "lease.json").read_text())
        local = (cfg.get("venue_targets") or {}).get("local") or {}
        name = next(iter(local)) if len(local) == 1 else None
    except (OSError, ValueError):
        pass
    distro = None
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("ID="):
                distro = line[3:].strip().strip('"')
                break
    except OSError:
        pass
    return {"name": name, "host": socket.gethostname(), "distro": distro}


def catalog_drift(cfg: dict, report: dict) -> dict | None:
    """The drift face for a node, or None when the one
    file and the node agree: every catalog entry naming
    this target must carry the node's reported name as
    its label, and at least one entry must name it."""
    name = report.get("name")
    if not name:
        return {"detail": "the node reports no target name of its own"}
    entries = [s for s in ((cfg.get("venue_shapes") or {}).get("local") or [])
               if isinstance(s, dict) and s.get("target") == name]
    if not entries:
        return {"detail": f"no catalog entry names this node ({name})",
                "node": name}
    for entry in entries:
        if entry.get("label") != name:
            return {"detail": f"catalog label {entry.get('label')!r} for shape "
                              f"{entry.get('id')!r} != the node's reported name {name!r}",
                    "node": name, "shape": entry.get("id"),
                    "label": entry.get("label")}
    return None


def identity_change(prev: dict | None, report: dict) -> dict | None:
    """The identity record to stamp, or None when the
    node's reported identity stands as last recorded.
    A first record is a record, not a change."""
    if prev is None:
        return {"node": report.get("name"), "host": report.get("host"),
                "distro": report.get("distro"), "changed": False}
    prev_view = {"name": prev.get("name") or prev.get("node"),
                 "host": prev.get("host"), "distro": prev.get("distro")}
    if any(prev_view[k] != report.get(k) for k in ("name", "host", "distro")):
        return {"node": report.get("name"), "host": report.get("host"),
                "distro": report.get("distro"), "changed": True,
                "previous": prev_view}
    return None
