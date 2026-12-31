#!/usr/bin/env python3
"""Job-side bucket rendezvous staging (venue-refresh
Step 5): run on the session at the job's end. Stages
the declared outputs and the catalog under the run's
prefix under the write discipline — outputs committed
first, each verified landed by a direct read-back of
size and hash, the completion marker committed last,
create-only, and verified before this exits; the
job's exit is gated on that verified read-back.

Environment: BUCKET_ID (the bucket the adapter
serves), BUCKET_PREFIX (the run's prefix), and the
credential in the environment (planted per session —
the standing plant-channel exception). Outputs are
the files named by BUCKET_OUTPUTS (comma-separated)
under BUCKET_OUT_DIR; an output whose home is not
the bucket is catalogued by reference only, never
copied (BUCKET_REFERENCED as name=ref pairs).
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _addr(bucket_id, prefix, name=None):
    addr = f"hf://buckets/{bucket_id}/{prefix}"
    return f"{addr}/{name}" if name else addr


def _run(args, input_bytes=None):
    result = subprocess.run(["hf", *args], input=input_bytes, capture_output=True, timeout=600)
    if result.returncode != 0:
        raise SystemExit(f"bucket rendezvous: hf {' '.join(args[:3])} failed: {(result.stderr or b'').decode(errors='replace')[-200:]}")
    return result


def _landed(bucket_id, prefix, name, data) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / name
        result = subprocess.run(
            ["hf", "buckets", "cp", _addr(bucket_id, prefix, name), str(dest)],
            capture_output=True, timeout=600)
        if result.returncode != 0 or not dest.is_file():
            return False
        landed = dest.read_bytes()
    return len(landed) == len(data) and hashlib.sha256(landed).hexdigest() == hashlib.sha256(data).hexdigest()


def main() -> int:
    bucket_id = os.environ["BUCKET_ID"]
    prefix = os.environ["BUCKET_PREFIX"]
    out_dir = Path(os.environ.get("BUCKET_OUT_DIR", "."))
    exit_code = int(os.environ.get("BUCKET_EXIT_CODE", "0"))
    names = [n for n in os.environ.get("BUCKET_OUTPUTS", "").split(",") if n]
    referenced = {}
    for pair in os.environ.get("BUCKET_REFERENCED", "").split(","):
        if "=" in pair:
            key, ref = pair.split("=", 1)
            referenced[key] = ref
    entries = []
    staged = {}
    for name in names:
        path = out_dir / name
        data = path.read_bytes()
        if name in referenced:
            entries.append({"name": name, "size": len(data),
                            "sha256": hashlib.sha256(data).hexdigest(),
                            "home": "origin", "ref": referenced[name]})
        else:
            staged[name] = data
            entries.append({"name": name, "size": len(data),
                            "sha256": hashlib.sha256(data).hexdigest(),
                            "home": "bucket", "ref": None})
    catalog = {
        "run_id": os.environ.get("BUCKET_RUN_ID", ""),
        "attempt": int(os.environ.get("BUCKET_ATTEMPT", "1")),
        "caller": os.environ.get("BUCKET_CALLER", ""),
        "venue": "colab",
        "state": "complete" if exit_code == 0 else "failed",
        "stamps": {"staged_at": datetime.now(timezone.utc).isoformat()},
        "outputs": entries,
    }
    # Batch-first: outputs + catalog in one sync call.
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for name, data in staged.items():
            (stage / name).write_bytes(data)
        (stage / "catalog.json").write_text(json.dumps(catalog, sort_keys=True))
        _run(["buckets", "sync", str(stage), _addr(bucket_id, prefix)])
    for name, data in staged.items():
        if not _landed(bucket_id, prefix, name, data):
            raise SystemExit(f"bucket rendezvous: output {name} did not verify landed at {prefix}")
    catalog_bytes = json.dumps(catalog, sort_keys=True).encode()
    if not _landed(bucket_id, prefix, "catalog.json", catalog_bytes):
        raise SystemExit(f"bucket rendezvous: catalog did not verify landed at {prefix}")
    # The marker goes last, create-only, verified: a
    # standing marker is never overwritten.
    existing = subprocess.run(
        ["hf", "buckets", "cp", _addr(bucket_id, prefix, "marker.json"),
         str(Path(tempfile.gettempdir()) / "bucket-marker-check.json")],
        capture_output=True, timeout=600)
    if existing.returncode == 0:
        raise SystemExit(f"bucket rendezvous: marker already stands at {prefix} — create-only")
    marker = {"state": catalog["state"], "exit_code": exit_code,
              "finished_at": datetime.now(timezone.utc).isoformat()}
    marker_bytes = json.dumps(marker, sort_keys=True).encode()
    _run(["buckets", "cp", "-", _addr(bucket_id, prefix, "marker.json")], input_bytes=marker_bytes)
    if not _landed(bucket_id, prefix, "marker.json", marker_bytes):
        raise SystemExit(f"bucket rendezvous: marker did not verify landed at {prefix}")
    print(json.dumps({"ok": True, "prefix": prefix, "outputs": len(entries)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
