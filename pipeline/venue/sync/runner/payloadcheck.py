"""Payload-leg partition validation: the payload-check
semantics, tracked.

The venue contract's measured channel limits: single-file
transfers over the Colab exec channel are reliable to
~50 MB (pull.py's SINGLE_FILE_CEILING_BYTES, the same
ceiling) and unreliable above; anything above moves as
32 MB chunks via sync/transfer.py, reassembled and
SHA-256-verified, resuming per part. A payload leg
authored as one singular file over the cap is a form
defect — priced at authoring, never discovered at launch
as a stalled leg that kills the fire with nothing banked
(the 15.66 GB singular bodies.jsonl behind four monolith
conversion attempts; the conversion fires staging 12 GB
as one launch).

The dispatch path measures every declared upload leg of
a Colab fire in its preflight family. A leg over the cap
refuses unless the job's face carries its routing:

  "payload": {"route": "transfer"}       the leg rides
      transfer.py's chunking (the launch window's form
      for plain uploads, declared so the pricing stands
      on the face, not in a reader's memory);
  "payload": {"route": "data-manifest"}  the leg is a
      data-manifest move (sync/data_manifest.py, the
      routing home for priced artifact routes);
  "payload": {"partition": {"parts": N, "part_bytes": M,
      "resume": "..."}}  the job stages its own
      partitioned data, part_bytes at or under the cap —
      and a directory leg's parts measure at or under
      the cap on disk.

The payload object is shared: its remaining keys are
payload_clone's per-leg clone declarations, which this
leg never reads — and payload_clone reserves the two
routing keys above, so a face carrying either family
(or both) validates under both modules.

The local channel is exempt by venue kind: SSH carries
singular files, and the refusal lives only in the Colab
dispatch. Missing upload paths are the standing
preflight's refusal, not this leg's.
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
            # staging contract (its wrap partitions at
            # stage time), taken on the face.
            return True
    return False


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
