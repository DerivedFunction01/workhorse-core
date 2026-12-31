"""Payload-leg partition validation: the payload-check
semantics, tracked.
The venue contract's measured channel limits: single-file
transfers over the Colab exec channel are reliable to
"""

import os
from pathlib import Path

CAP = 50 * 1024 * 1024  # pull.SINGLE_FILE_CEILING_BYTES: the measured ceiling


def _fmt(n):
    return f"{n / float(1024 ** 3):.2f} GiB" if n >= 1024 ** 3 else f"{n / float(1024 ** 2):.1f} MiB"


def leg_verdict(path):
    """(verdict, why) for one payload leg: a file, or a
    directory whose files are the leg's parts."""
    p = Path(path)
    if p.is_file():
        size = p.stat().st_size
        if size <= CAP:
            return ("PARTITIONED", f"single file {_fmt(size)}, under the {_fmt(CAP)} cap")
        return ("SINGULAR", f"single file {_fmt(size)}, over the {_fmt(CAP)} cap")
    if p.is_dir():
        parts = [f.stat().st_size for f in p.rglob("*") if f.is_file()]
        if not parts:
            return ("SINGULAR", "empty directory leg")
        over = [s for s in parts if s > CAP]
        if over:
            return ("SINGULAR", f"{len(parts)} parts, {len(over)} over the {_fmt(CAP)} cap (largest {_fmt(max(parts))})")
        return ("PARTITIONED", f"{len(parts)} parts, largest {_fmt(max(parts))}, total {_fmt(sum(parts))}")
    return ("MISSING", f"path not found: {path}")


def _face_exemption(job, verdict):
    """True when the job's face carries a routing that
    covers an over-cap leg, per the module docstring."""
    payload = job.get("payload")
    if not isinstance(payload, dict):
        return False
    route = payload.get("route")
    if route in ("transfer", "data-manifest"):
        return True
    partition = payload.get("partition")
    if isinstance(partition, dict):
        part_bytes = partition.get("part_bytes")
        if isinstance(part_bytes, (int, float)) and 0 < part_bytes <= CAP:
            # A directory leg's on-disk parts are the
            # partition's proof; a file leg under a
            # partition declaration is the job's own
            return True
    return False


def channel_form_refusal(job):
    """The channel-form exception refusal (venue-refresh
    Step 1): a bundle payload-in declaration or a pull
    results-out declaration stands only with a stated
    reason on its face; an unstated one refuses here, at
    preflight. Branch is the default on both legs."""
    transport = job.get("transport")
    if isinstance(transport, dict) and transport.get("kind") == "bundle":
        reason = transport.get("reason")
        if not isinstance(reason, str) or not reason:
            return (
                "transport kind \"bundle\" is a declared channel exception and "
                "carries no stated reason — state the reason on the transport "
                "declaration, or take the branch default for a committed tree"
            )
    results = job.get("results")
    if isinstance(results, dict) and results.get("route") == "pull":
        reason = results.get("reason")
        if not isinstance(reason, str) or not reason:
            return (
                "results route \"pull\" is a declared channel exception and "
                "carries no stated reason — state the reason on the results "
                "declaration, or take the branch default"
            )
    return None


def refusal_for_uploads(job, base):
    """The dispatch refusal line for a job's declared
    upload legs, or None. base resolves the manifest's
    upload paths (dispatch's manifest_base)."""
    for upload in job.get("uploads") or []:
        if not isinstance(upload, str):
            continue
        path = Path(base) / upload if not os.path.isabs(upload) else Path(upload)
        verdict, why = leg_verdict(path)
        if verdict == "MISSING":
            continue  # the standing preflight owns a missing path
        if verdict == "PARTITIONED":
            continue
        if _face_exemption(job, verdict):
            continue
        return (
            f"payload leg {upload} is singular over the channel cap ({why}) "
            f"with no partition form or transfer routing on the job's face — "
            f"partition it (part count, per-part size, resume form), declare "
            f"\"payload\": {{\"route\": \"transfer\"}} for a transfer.py leg, "
            f"or route it as a data-manifest move"
        )
    return None
