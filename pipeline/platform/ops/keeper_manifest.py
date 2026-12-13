#!/usr/bin/env python3
"""The keeper routine manifest's shared read: the
declared routines for a harness live at
harness/<id>/keeper/routines.json with their prompts
beside them, and the behavior fingerprint is computed
from tracked data alone — the enabled descriptor set,
the manifest's declared keeper actuator, the routine
set with its prompt hashes, the escalation paths, and
the poller cadence. Account-specific values (routine
ids, URLs, secrets, zones, live repo paths) are setup
state under pipeline/platform/var/keeper/ and never
enter the fingerprint, so two correctly set-up accounts
report the same value.
"""

import hashlib
import json
import sys
from pathlib import Path

OPS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(OPS_DIR))
import unitreg  # noqa: E402


def keeper_dir(root, harness):
    return Path(root) / "harness" / harness / "keeper"


def load_manifest(root, harness):
    with open(keeper_dir(root, harness) / "routines.json",
              encoding="utf-8") as fh:
        return json.load(fh)


def prompt_text(root, harness, routine):
    path = keeper_dir(root, harness) / routine["prompt_file"]
    return path.read_text(encoding="utf-8")


def prompt_sha(root, harness, routine):
    return hashlib.sha256(
        prompt_text(root, harness, routine).encode("utf-8")
    ).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True,
                      separators=(",", ":"))


def behavior_fingerprint(root, harness):
    root = Path(root)
    manifest = load_manifest(root, harness)
    registry = unitreg.load(root / "pipeline" / "platform" / "ops")
    enabled = {id_: desc for id_, desc in registry.items()
               if desc.get("enabled")}
    poller = registry.get("wake-poller") or {}
    payload = {
        "descriptors": enabled,
        "actuator": manifest.get("keeper_actuator"),
        "routines": [
            {"key": routine["key"],
             "trigger": routine["trigger"],
             "prompt_sha256": prompt_sha(root, harness, routine),
             "deliverTo": routine["deliverTo"]}
            for routine in manifest.get("routines", [])],
        "escalation_paths": manifest.get("escalation_paths", {}),
        "poller_cadence_s": poller.get("poll_interval_s"),
    }
    return hashlib.sha256(
        _canonical(payload).encode("utf-8")).hexdigest()


def manifest_sha(root):
    """sha256 over every harness keeper manifest and its
    prompts (the bootstrap report's manifest half)."""
    root = Path(root)
    pieces = {}
    for manifest_path in sorted(
            (root / "harness").glob("*/keeper/routines.json")):
        harness = manifest_path.parents[1].name
        manifest = load_manifest(root, harness)
        pieces[harness] = {
            "manifest": manifest,
            "prompts": {
                routine["key"]: prompt_sha(root, harness, routine)
                for routine in manifest.get("routines", [])},
        }
    return hashlib.sha256(
        _canonical(pieces).encode("utf-8")).hexdigest()
