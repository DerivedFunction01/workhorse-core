#!/usr/bin/env python3
"""The declared-output name contract: a manifest's outputs
reduced to plain local names. Moved out of pull.py along
the seam the pull consumers share (the launch advisory,
the records machinery, the finalize accounting all read
names through these reductions, not through the pull
itself); pull re-exports the names so every consumer's
import stands. The reductions' bodies are the pull
module's own, moved verbatim.
"""

import json

from .foundation import JOBS


def _output_names(entries) -> list:
    """Declared-output entries reduced to the local names the
    outputs land under. Manifests declare two shapes: plain
    names, and mapped objects ({"local": name, "remote":
    path, ...}) — the local name is the basename a payload
    writes and the pull lands, so it is the name that can
    collide at a shared root. Any other shape is skipped: an
    advisory accounting must degrade, never crash (first
    version hashed the raw entries and a mapped neighbour
    manifest crashed a consumer's launch client-side)."""
    names = []
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, str):
                names.append(entry)
            elif isinstance(entry, dict) and isinstance(entry.get("local"), str):
                names.append(entry["local"])
    return names


def declared_outputs(job) -> list:
    """The manifest's declared output names, reduced to
    plain local names through the one reduction above
    (plain names, and mapped entries by their local
    name). The launch stamp's form: the record carries
    the names so a later reader — the reap driver's
    declared-output stat among them — reads them without
    the manifest."""
    if not isinstance(job, dict):
        return []
    return _output_names(job.get("outputs"))


def _manifest_outputs(job_name) -> list:
    """A job's declared output names from its manifest, []
    when the manifest cannot be read — an unreadable neighbour
    job must never break this run's finalize or launch."""
    try:
        manifest = json.loads((JOBS / str(job_name) / "job.json").read_text())
    except Exception:  # noqa: BLE001
        return []
    return _output_names(manifest.get("outputs"))


def normalize_manifest_outputs(job) -> None:
    """Reduce a loaded manifest's declared outputs to plain
    local names, in place, once at load — so every downstream
    consumer (finalize, pull, the launch advisory) sees the
    string contract whether the manifest declared plain names
    or mapped entries. Mapped outputs carry no pull semantics
    of their own (no consumer ever implemented the remote /
    archive fields); the local name is the whole contract."""
    if isinstance(job.get("outputs"), list):
        job["outputs"] = _output_names(job["outputs"])
