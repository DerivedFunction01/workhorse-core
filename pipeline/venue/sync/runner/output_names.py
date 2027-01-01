#!/usr/bin/env python3
"""The declared-output name contract: a manifest's outputs
reduced to plain local names. Moved out of pull.py along
the seam the pull consumers share (the launch advisory,
the records machinery, the finalize accounting all read
"""

import json

from .foundation import JOBS


def _output_names(entries) -> list:
    """Declared-output entries reduced to the local names the
    outputs land under. Manifests declare two shapes: plain
    names, and mapped objects ({"local": name, "remote":
    """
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
    """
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


# The payload log's name is the dispatch form's own: the
# envelope and local forms write output.log beside the
# declared set; the shell channel's payload output lands in
# its heartbeat.log (framed by the channel's start/complete
# lines). The collected set carries both names; each form
# collects the one it writes, the other stats absent.
MACHINERY_OUTPUTS = ("output.log", "heartbeat.log")


def collected_outputs(job) -> list:
    """The collected set: the declared outputs plus the
    machinery's standing outputs (the payload log the
    dispatch forms write beside the declared set)."""
    names = declared_outputs(job)
    for name in MACHINERY_OUTPUTS:
        if name not in names:
            names.append(name)
    return names


def normalize_manifest_outputs(job) -> None:
    """Reduce a loaded manifest's declared outputs to plain
    local names, in place, once at load — so every downstream
    consumer (finalize, pull, the launch advisory) sees the
    """
    if isinstance(job.get("outputs"), list):
        job["outputs"] = _output_names(job["outputs"])
