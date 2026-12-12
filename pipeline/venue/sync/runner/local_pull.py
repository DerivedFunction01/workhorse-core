#!/usr/bin/env python3
"""The local leg's declared-output pull (venue-parity
census 3.5 / 3.6): the manifest's declared `outputs`,
pulled from the run's venue dir into results/<run_id>/ —
at the run's finalize, as the authoritative pull, and at
the checkpoint cadence while it runs, as interim pulls.

The Colab leg's pull (pull.py) has always done this over
its file channel; local results moved only by out-of-band
manual collection (a collecting seat SCP-ing run dirs by
hand). The record accounting here is pull.py's own, in
its field shapes exactly: one entry per path in
rec["pulled"] ({path, bytes, sha256, route} — the local
route is "ssh"), latest pull winning; rec["missing_
outputs"] naming the declared names no pull landed;
rec["last_pull_error"] and the per-name rec["pull_
failures"] map naming a failed attempt; rec["last_
checkpoint_pull_at"] stamping a pull that moved bytes;
the shrink rotation guarding a held file against a
smaller replacement. A missing declared output is named
on the record, never fatal to the settle it rides; an
unreadable channel degrades to no pull with the attempt
recorded, never a verdict change.

The landing itself is the pull discipline, not the
writer seam: pulled artifacts are payload bytes, binary
as often as not (a captures.tar.gz is the standing
form), and foundation.staged_write — the state writer,
riding the /ops service — carries text only and refuses
non-UTF-8 content by design (the platform ops client's
own refusal). Artifact bytes routed through it died
inside the hosting finalize's best-effort swallow: the
record terminalized complete with no pulled entry, no
missing_outputs, and no error — a pull that never
happened reading as a clean settle. So the bytes land
the way pull.py's downloads land: a staging sibling,
written whole, replaced over the destination, and
verified against the entry's own size and SHA-256
before the entry is recorded. And a landing that fails
— the route's or the verify's — is stamped on the
record's face in the same vocabulary (last_pull_error,
the per-name pull_failures map, and the finalize's
missing_outputs accounting), per name, so one bad
output neither aborts the pull's other names nor
vanishes into a caller's swallow.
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
    break the settle or poll it rides."""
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
    whose /ops route carries text state only."""
    with open(staging, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def _land_output(dest: Path, data: bytes, entry: dict) -> None:
    """Land one pulled output on its destination, in
    pull.py's staging discipline: the bytes stage on a
    ".pulling" sibling, replace the destination whole,
    and verify against the entry's own size and SHA-256
    — a landing that disagrees with the bytes read is
    not a landing: the destination is removed and the
    failure raised for the caller to stamp on the
    record. Raises on any failure; the caller records
    it per name."""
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
    staging sibling lands first and replaces the held
    file only whole; a replacement smaller than a
    non-empty held file rotates the held copy aside under
    a stamped sibling name instead of erasing it. An
    absent file pulls nothing (the finalize's missing
    accounting names it); an unreadable channel records
    the attempt and pulls nothing. Returns the record's
    accumulated pulled list."""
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
    naming what no pull landed — pull.finalize_run's
    shapes). Runs inside records.finalize_local_record,
    after the terminal transition: the pull never changes
    the verdict it rides. A failure inside the leg lands
    on the record's face here — last_pull_error, and the
    missing accounting below — before the save, so the
    hosting finalize's best-effort swallow is a backstop,
    never the only account of a pull that did not happen.
    Returns True when the run declared outputs and the
    leg ran."""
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
    pull, pull the declared outputs interim into
    results/<run_id>/ and stamp the checkpoint fields the
    Colab form stamps — last_checkpoint_pull_at, and
    last_checkpoint_units from the run's heartbeat where
    the heartbeat's form carries a completed_units count.
    The cadence stamp lands on every due attempt, pulled
    bytes or not, so the cadence is the manifest's, not
    the output's. No declaration — no behavior: the poll
    it rides is byte-identical for an undeclared job.
    Returns True when a due checkpoint pull ran."""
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
