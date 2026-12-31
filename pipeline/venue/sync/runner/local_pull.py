#!/usr/bin/env python3
"""The local leg's declared-output pull (venue-parity
census 3.5 / 3.6): the manifest's declared `outputs`,
pulled from the run's venue dir into results/<run_id>/ —
at the run's finalize, as the authoritative pull, and at
"""

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import LOCAL_JOBS, REPO, epoch, now
from .pull import declared_outputs
from .records import save_collector_evidence, save_record


def local_job(job_name, repo=None) -> "dict | None":
    """A local job's manifest, or None when it cannot be
    read — an unreadable manifest declares no outputs and
    no cadence, and a pull leg must degrade on it, never
    """
    base = Path(repo) / "adapters" / "local" / "jobs" if repo is not None else LOCAL_JOBS
    try:
        job = json.loads((base / str(job_name) / "job.json").read_text())
    except Exception:  # noqa: BLE001 — degrade, never break the host pass
        return None
    return job if isinstance(job, dict) else None


def _stamp_pull_error(rec: dict, name: str, msg: str) -> None:
    """pull.py's failure stamp, in its two shapes: the
    human-readable last_pull_error and the per-name
    pull_failures map."""
    rec["last_pull_error"] = msg
    rec.setdefault("pull_failures", {})[name] = msg


def _stage_output(staging: Path, data: bytes) -> None:
    """Write the pulled bytes whole to the staging
    sibling: plain binary I/O with a flush + fsync, the
    pull channel's own write — never the writer seam,
    """
    with open(staging, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def _land_output(dest: Path, data: bytes, entry: dict) -> None:
    """Land one pulled output on its destination, in
    pull.py's staging discipline: the bytes stage on a
    ".pulling" sibling, replace the destination whole,
    """
    staging = dest.with_name(dest.name + ".pulling")
    try:
        _stage_output(staging, data)
        staging.replace(dest)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise
    landed = dest.stat().st_size
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    if landed != entry["bytes"] or digest != entry["sha256"]:
        dest.unlink(missing_ok=True)
        raise OSError(
            f"landed output disagrees with the read: {landed} bytes / sha256 {digest} "
            f"against {entry['bytes']} bytes / sha256 {entry['sha256']}"
        )


def pull_local_outputs(rec: dict, job: dict, adapter, target) -> list:
    """Pull the declared outputs from the run's venue dir
    into results/<run_id>/, through the adapter's file
    read. Mirrors pull.pull_outputs' accounting: a
    """
    pulled_now = []
    for name in declared_outputs(job):
        read = adapter.read_file(rec, target, name)
        status = read.get("status")
        if status == "absent":
            continue
        if status != "ok":
            _stamp_pull_error(rec, name, f"pull of {name} failed at {now()}: {read.get('error') or status}")
            continue
        data = read["data"]
        dest = REPO / "results" / rec["run_id"] / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        entry = {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "route": "ssh"}
        if dest.exists() and 0 < dest.stat().st_size > entry["bytes"]:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            rotated = dest.with_name(f"{name}.rotated-{stamp}")
            suffix = 2
            while rotated.exists():
                rotated = dest.with_name(f"{name}.rotated-{stamp}-{suffix}")
                suffix += 1
            dest.rename(rotated)
            entry["rotated"] = {"to": rotated.name, "bytes": rotated.stat().st_size}
            rec["last_pull_rotation"] = f"{name} rotated to {rotated.name} at {now()}"
        try:
            _land_output(dest, data, entry)
        except Exception as exc:  # noqa: BLE001 — a failed landing is a named pull failure, per name
            _stamp_pull_error(rec, name, f"pull of {name} failed at {now()}: {exc}")
            continue
        pulled_now.append(entry)
    if pulled_now:
        rec["last_checkpoint_pull_at"] = now()
        by_path = {entry["path"]: entry for entry in rec.get("pulled", [])}
        for entry in pulled_now:
            by_path[entry["path"]] = entry
        rec["pulled"] = list(by_path.values())
    return rec.get("pulled", [])


def finalize_pull(rec: dict) -> bool:
    """The finalize leg: pull a settled local run's
    declared outputs and stamp the declared-vs-pulled
    accounting on its record (pulled, and missing_outputs
    """
    if rec.get("venue") != "local":
        return False
    job = local_job(rec.get("job"))
    declared = declared_outputs(job)
    if not declared:
        return False
    from .local_adapter import LocalAdapter

    try:
        adapter = LocalAdapter()
        target = adapter.resolve_target(rec)
        if target is None:
            rec["last_pull_error"] = f"declared-output pull attempted at {now()}: no local target resolves for the record"
            save_collector_evidence(rec, rec.get("caller"))
            return True
        pull_local_outputs(rec, job, adapter, target)
    except Exception as exc:  # noqa: BLE001 — the leg's failure is stamped below, never swallowed silently
        rec["last_pull_error"] = f"declared-output pull failed at {now()}: {exc}"
    pulled_paths = {entry["path"] for entry in rec.get("pulled", [])}
    missing = [name for name in declared if name not in pulled_paths]
    if missing:
        rec["missing_outputs"] = missing
    else:
        rec.pop("missing_outputs", None)
    save_collector_evidence(rec, rec.get("caller"))
    return True


def checkpoint_pull(rec: dict, target, seams: dict) -> bool:
    """The attach poll's checkpoint leg (census 3.6): when
    the run's job declares checkpoint_pull_seconds and
    that interval has elapsed since the last checkpoint
    """
    job = local_job(rec.get("job"), repo=seams["repo"])
    if job is None:
        return False
    cadence = job.get("checkpoint_pull_seconds")
    if isinstance(cadence, bool) or not isinstance(cadence, (int, float)) or cadence <= 0:
        return False
    last = epoch(rec.get("last_checkpoint_pull_at"))
    if last is not None and time.time() - last < cadence:
        return False
    from .local_adapter import LocalAdapter

    adapter = LocalAdapter(repo=seams["repo"], venue=seams["venue"])
    if declared_outputs(job):
        try:
            pull_local_outputs(rec, job, adapter, target)
        except Exception as exc:  # noqa: BLE001 — stamped on the record; the cadence save below carries it
            rec["last_pull_error"] = f"checkpoint pull failed at {now()}: {exc}"
    heartbeat = rec.get("heartbeat")
    if isinstance(heartbeat, str) and heartbeat:
        read = adapter.read_file(rec, target, heartbeat)
        if read.get("status") == "ok":
            try:
                form = json.loads(read["data"])
            except (ValueError, UnicodeDecodeError):
                form = None
            if isinstance(form, dict):
                units = form.get("completed_units")
                if isinstance(units, (int, float)) and not isinstance(units, bool):
                    rec["last_checkpoint_units"] = units
    rec["last_checkpoint_pull_at"] = now()
    save_collector_evidence(rec, rec.get("caller"))
    return True
