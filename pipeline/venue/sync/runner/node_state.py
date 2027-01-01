"""Fire-time evidence for a node-owned local target (the
offload form, docs/offload-form.md): the node's own
standing passes keep the cadence on the node, and a
fresh route-check mirrors the node's evidence - its
newest samples and its liveness face - into this tree's
var before pricing, so the verdict reads the node's
ground truth at fire time instead of a pulse leg this
host's classes cannot dial.

The target declares its node's state home in its venue
config entry ("node_var"); a target without the
declaration is not node-owned and this read is a no-op.
Every failure is a no-op: the verdict then prices
whatever evidence already stands.
"""

import json
import subprocess
from pathlib import Path


def _fetch_text(var_dir: Path, target: dict, remote_path: str, run) -> str | None:
    from ..lease.lifecycle import local_venue

    try:
        proc = run(local_venue.ssh_args(Path(var_dir).parent.parent, target) + [f"cat {remote_path}"],
                   capture_output=True, text=True, timeout=60)
    except Exception:  # noqa: BLE001 - a failed read prices standing evidence
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _node_samples(var_dir: Path, name: str, target: dict, run) -> list:
    text = _fetch_text(var_dir, target, f"{target['node_var']}/venue-samples-{name}.jsonl", run)
    if not text:
        return []
    out = []
    for line in text.splitlines()[-8:]:
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            out.append(parsed)
    return out


def _writer():
    """The mirror's write: a reader-side cache of evidence
    the node authored, written through the platform
    writer directly - never through the lease binding,
    whose performed-by form needs a server this read
    does not stand in."""
    from ..lease.core import foundation

    if foundation.WRITER is not None:
        return foundation.WRITER.staged_write
    return foundation.staged_write


def _mirror_face(var_dir: Path, name: str, target: dict, run, remote_name: str, local_name: str) -> bool:
    text = _fetch_text(var_dir, target, f"{target['node_var']}/{remote_name}", run)
    if not text:
        return False
    try:
        json.loads(text)
    except ValueError:
        return False
    dest = Path(var_dir) / local_name
    current = dest.read_bytes() if dest.exists() else None
    if current == text.encode():
        return False
    _writer()(str(dest), text.encode())
    return True


def refresh_from_node(var_dir, name: str, *, run=None) -> str | None:
    """Mirror the node's evidence for one target into this
    tree's var: its newest samples appended to the local
    store and its liveness face replacing the local copy.
    The newest mirrored sample's stamp, or None."""
    run = run or subprocess.run
    from ..lease.core import foundation
    from .venue_sample import SampleStore

    cfg = foundation.load_config(foundation.venue_dir())
    targets = ((cfg.get("venue_targets") or {}).get("local") or {})
    target = targets.get(name)
    if not isinstance(target, dict) or not target.get("node_var"):
        return None
    _mirror_face(Path(var_dir), name, target, run,
                 f"liveness-{name}.json", f"liveness-{name}.json")
    _mirror_face(Path(var_dir), name, target, run,
                 "duty-heartbeat.json", f"duty-heartbeat-{name}.json")
    _mirror_face(Path(var_dir), name, target, run,
                 "duty-stopping.json", f"duty-stopping-{name}.json")
    _mirror_face(Path(var_dir), name, target, run,
                 f"catalog-drift-{name}.json", f"catalog-drift-{name}.json")
    _mirror_face(Path(var_dir), name, target, run,
                 f"identity-{name}.json", f"identity-{name}.json")
    samples = _node_samples(Path(var_dir), name, target, run)
    if not samples:
        return None
    store = SampleStore(root=Path(var_dir), writer=_writer())
    history = store.history(name)
    last_at = history[-1].get("at") if history else None
    mirrored = None
    for sample in samples:
        if last_at is not None and str(sample.get("at")) <= str(last_at):
            continue
        store.append(sample)
        mirrored = sample.get("at")
    return mirrored


def mirror_fresh(var_dir, name: str) -> None:
    """The fresh-check act for one name: when the name is
    a node-owned local target - its config declaration
    carries node_var, the same declaration refresh reads -
    this mirrors its node evidence; anything else, and
    every failure, is a no-op: the mirror never blinds a
    verdict."""
    try:
        refresh_from_node(var_dir, name)
    except Exception:  # noqa: BLE001 - pricing proceeds on standing evidence
        pass