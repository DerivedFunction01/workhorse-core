#!/usr/bin/env python3
"""Venue-state classification: two samples in, one verdict out.
The classifier half of the venue-state mechanism (plan:
venue-state classification + state surface). A venue's truth
is its process table, never a run record's face: the sampler
"""

import json
from pathlib import Path

from .envelope import SYSTEM_RESERVE_THREADS
from .foundation import epoch, staged_write

SATURATION_RATIO = 0.85
GRACE_S = 600


def _saturation_threshold(capacity, saturation_ratio):
    """The pids_current at or above which a venue reads
    saturated: the ratio's line, floored by the system
    reserve — program work is refused while the table's
    """
    return min(saturation_ratio * capacity, capacity - SYSTEM_RESERVE_THREADS)


def _capacity(sample: dict):
    """The venue's declared pid capacity: a declared value
    the sample carries (pids_declared / pids_capacity, from
    the shape's budget) wins; else the sample's own read of
    """
    for key in ("pids_declared", "pids_capacity"):
        value = sample.get(key)
        if value:
            return value
    return sample.get("pids_max")


def _first_seen_epoch(rec: dict):
    """A job's age anchor: the birth of the run's current
    incarnation. A resumed run's anchor is its resume
    stamp — the incarnation the samples are looking at
    """
    for key in ("resumed_at", "first_seen_at", "started_at", "launch_at", "launch_confirmed_at"):
        value = epoch(rec.get(key))
        if value is not None:
            return value
    return None


def _never_launched(rec: dict) -> bool:
    """The record says the run never launched: a
    pre-launch state and neither launch stamp. Both
    stamps are required absent — a record carrying
    """
    return (
        rec.get("state") in ("starting", "claiming")
        and not rec.get("launch_at")
        and not rec.get("launch_confirmed_at")
    )


def _job_verdict(job, prev_job, rec, *, now_epoch, first_sample, hz, grace_s):
    """(verdict, cpu_delta_s) for one job in the current
    sample. cpu_delta_s is None whenever no honest delta
    exists: no previous sample, the job absent from it, the
    """
    if not job.get("tree_alive"):
        return "gone", None
    delta_s = None
    if not first_sample and prev_job is not None:
        delta_ticks = job.get("cpu_ticks", 0) - prev_job.get("cpu_ticks", 0)
        if delta_ticks >= 0:
            delta_s = delta_ticks / hz
    if _never_launched(rec):
        # No job tree exists to read: the delta above is
        # the directory's own accounting, reported as
        # measured, but the verdict is the record's fact.
        return "pre-launch", delta_s
    if first_sample or prev_job is None:
        return "stalled", None
    delta_ticks = job.get("cpu_ticks", 0) - prev_job.get("cpu_ticks", 0)
    if delta_ticks < 0:
        return "stalled", None
    delta_s = delta_ticks / hz
    if delta_ticks > 0:
        return "advancing", delta_s
    # Frozen across the two samples: wedged past the grace
    # or past the record's own timeout, stalled inside both.
    seen = _first_seen_epoch(rec)
    age = None if seen is None or now_epoch is None else now_epoch - seen
    if age is not None and age > grace_s:
        return "wedged", delta_s
    timeout_s = rec.get("timeout_s")
    if age is not None and timeout_s is not None and age > timeout_s:
        return "wedged", delta_s
    return "stalled", delta_s


def _evidence_job_verdict(job, prev_job, rec, *, first_sample, hz):
    """(verdict, evidence_delta_s) for one job on the
    record-projection leg. The delta is None whenever no
    honest delta exists: no previous sample, the job
    """
    if not job.get("session_live"):
        return "gone", None
    delta_s = None
    if not first_sample and prev_job is not None:
        # A previous sample written before the split named
        # the same span cpu_ticks; the quantity is the
        # evidence span under either name, so the delta
        prev_ticks = prev_job.get("evidence_ticks", prev_job.get("cpu_ticks", 0))
        delta_ticks = job.get("evidence_ticks", 0) - prev_ticks
        if delta_ticks >= 0:
            delta_s = delta_ticks / hz
    if _never_launched(rec):
        # No job tree exists on either leg for such a run;
        # the verdict is the record's fact, the delta the
        # clock's own reading, reported as measured.
        return "pre-launch", delta_s
    if delta_s is None:
        return "stalled", None
    if delta_s > 0:
        return "evidence-advancing", delta_s
    return "evidence-frozen", delta_s


def _classify_evidence(prev_sample, sample, records, *, hz):
    """Classify one record-projection sample (the Colab
    leg): the evidence vocabulary, in the state file's
    schema with the leg's own face names, the leg marked
    """
    prev_jobs = {}
    if prev_sample:
        prev_jobs = {j.get("run_id"): j for j in prev_sample.get("jobs", [])}
    jobs = []
    for job in sample.get("jobs", []):
        run_id = job.get("run_id")
        rec = records.get(run_id) or {}
        verdict, delta_s = _evidence_job_verdict(
            job,
            prev_jobs.get(run_id),
            rec,
            first_sample=prev_sample is None,
            hz=hz,
        )
        face = {
            "run_id": run_id,
            "caller": rec.get("caller"),
            "root_pid": job.get("root_pid"),
            "session_live": bool(job.get("session_live")),
            "record_standing": bool(job.get("record_standing", True)),
            "evidence_s": job.get("evidence_ticks", 0) / hz,
            "evidence_delta_s": delta_s,
            "rss_bytes": job.get("rss_bytes"),
            "verdict": verdict,
        }
        if job.get("payload_progress_at") is not None:
            # The payload's own progress stamp, carried as
            # read: it decides nothing here (the module
            # docstring names what it may not do).
            face["payload_progress_at"] = job["payload_progress_at"]
        jobs.append(face)
    # Standing jobs for the state derivation: a pre-launch
    # job stands in the projection on its record alone and
    # contributes no live standing, as on the process leg.
    live = [j for j in jobs if j["session_live"] and j["verdict"] != "pre-launch"]
    if any(j["verdict"] == "evidence-advancing" for j in live):
        state = "advancing"
    elif any(j["verdict"] == "evidence-frozen" for j in live):
        state = "evidence-frozen"
    elif live:
        state = "advancing"
    else:
        state = "idle"
    return {
        "venue": sample.get("venue"),
        "state": state,
        "sampled_at": sample.get("at"),
        "pids_current": sample.get("pids_current"),
        "pids_capacity": _capacity(sample),
        "cores": sample.get("cores"),
        "memory_current_bytes": sample.get("memory_current_bytes"),
        "memory_max_bytes": sample.get("memory_max_bytes"),
        "jobs": jobs,
        "signal": "evidence",
    }


def _classify_mixed(prev_sample, sample, records, *, hz):
    """Classify one record-projection sample that carries
    process faces (the Colab process read stood for at
    least one job): per job, in the job's own vocabulary —
    """
    prev_jobs = {}
    if prev_sample:
        prev_jobs = {j.get("run_id"): j for j in prev_sample.get("jobs", [])}
    now_epoch = epoch(sample.get("at"))
    jobs = []
    for job in sample.get("jobs", []):
        run_id = job.get("run_id")
        rec = records.get(run_id) or {}
        prev_job = prev_jobs.get(run_id)
        if "tree_alive" in job:
            job_hz = job.get("hz") or hz
            prev_same = (
                prev_job if prev_job is not None and "tree_alive" in prev_job else None
            )
            verdict, delta_s = _job_verdict(
                job,
                prev_same,
                rec,
                now_epoch=now_epoch,
                first_sample=prev_sample is None,
                hz=job_hz,
                grace_s=GRACE_S,
            )
            face = {
                "run_id": run_id,
                "caller": rec.get("caller"),
                "root_pid": job.get("root_pid"),
                "tree_alive": bool(job.get("tree_alive")),
                "cpu_s": job.get("cpu_ticks", 0) / job_hz,
                "cpu_delta_s": delta_s,
                "rss_bytes": job.get("rss_bytes"),
                "verdict": verdict,
            }
        else:
            prev_same = (
                prev_job
                if prev_job is not None and "tree_alive" not in prev_job
                else None
            )
            verdict, delta_s = _evidence_job_verdict(
                job,
                prev_same,
                rec,
                first_sample=prev_sample is None,
                hz=1,
            )
            face = {
                "run_id": run_id,
                "caller": rec.get("caller"),
                "root_pid": job.get("root_pid"),
                "session_live": bool(job.get("session_live")),
                "record_standing": bool(job.get("record_standing", True)),
                "evidence_s": job.get("evidence_ticks", 0),
                "evidence_delta_s": delta_s,
                "rss_bytes": job.get("rss_bytes"),
                "verdict": verdict,
            }
        if job.get("payload_progress_at") is not None:
            face["payload_progress_at"] = job["payload_progress_at"]
        jobs.append(face)
    process_jobs = [j for j in jobs if "tree_alive" in j]
    live_process = [
        j for j in process_jobs if j["tree_alive"] and j["verdict"] != "pre-launch"
    ]
    live_evidence = [
        j
        for j in jobs
        if "tree_alive" not in j
        and j["session_live"]
        and j["verdict"] != "pre-launch"
    ]
    advancing = any(
        j["verdict"] in ("advancing", "evidence-advancing")
        for j in live_process + live_evidence
    )
    if live_process and any(j["verdict"] == "wedged" for j in live_process) and not advancing:
        state = "wedged"
    elif live_process:
        state = "advancing"
    elif any(j["verdict"] == "evidence-advancing" for j in live_evidence):
        state = "advancing"
    elif any(j["verdict"] == "evidence-frozen" for j in live_evidence):
        state = "evidence-frozen"
    elif live_evidence:
        state = "advancing"
    else:
        state = "idle"
    return {
        "venue": sample.get("venue"),
        "state": state,
        "sampled_at": sample.get("at"),
        "pids_current": sample.get("pids_current"),
        "pids_capacity": _capacity(sample),
        "cores": sample.get("cores"),
        "memory_current_bytes": sample.get("memory_current_bytes"),
        "memory_max_bytes": sample.get("memory_max_bytes"),
        "jobs": jobs,
        "signal": (
            "mixed" if any("tree_alive" not in j for j in jobs) else "process"
        ),
    }


def classify(
    prev_sample,
    sample,
    records_by_run_id,
    *,
    hz=100,
    saturation_ratio=SATURATION_RATIO,
    grace_s=GRACE_S,
):
    """Classify one venue from two consecutive samples.
    prev_sample is the prior SAMPLE dict (None on the first
    pass ever); sample is the current one; records_by_run_id
    """
    eff_hz = sample.get("hz") or hz
    records = records_by_run_id or {}
    if sample.get("signal") == "evidence":
        if any("tree_alive" in job for job in sample.get("jobs", [])):
            return _classify_mixed(prev_sample, sample, records, hz=eff_hz)
        return _classify_evidence(prev_sample, sample, records, hz=eff_hz)
    prev_jobs = {}
    if prev_sample:
        prev_jobs = {j.get("run_id"): j for j in prev_sample.get("jobs", [])}
    now_epoch = epoch(sample.get("at"))
    jobs = []
    for job in sample.get("jobs", []):
        run_id = job.get("run_id")
        rec = records.get(run_id) or {}
        verdict, delta_s = _job_verdict(
            job,
            prev_jobs.get(run_id),
            rec,
            now_epoch=now_epoch,
            first_sample=prev_sample is None,
            hz=eff_hz,
            grace_s=grace_s,
        )
        jobs.append(
            {
                "run_id": run_id,
                "caller": rec.get("caller"),
                "root_pid": job.get("root_pid"),
                "tree_alive": bool(job.get("tree_alive")),
                "cpu_s": job.get("cpu_ticks", 0) / eff_hz,
                "cpu_delta_s": delta_s,
                "rss_bytes": job.get("rss_bytes"),
                "verdict": verdict,
            }
        )
    capacity = _capacity(sample)
    pids_current = sample.get("pids_current")
    # Live trees for the state derivation: a pre-launch
    # job's sampled tree is its standing run directory,
    # not a job tree — it can neither wedge the venue nor
    live = [j for j in jobs if j["tree_alive"] and j["verdict"] != "pre-launch"]
    if (
        capacity
        and pids_current is not None
        and pids_current >= _saturation_threshold(capacity, saturation_ratio)
    ):
        state = "saturated"
    elif (
        live
        and any(j["verdict"] == "wedged" for j in live)
        and not any(j["verdict"] == "advancing" for j in live)
    ):
        state = "wedged"
    elif live:
        state = "advancing"
    else:
        state = "idle"
    return {
        "venue": sample.get("venue"),
        "state": state,
        "sampled_at": sample.get("at"),
        "pids_current": pids_current,
        "pids_capacity": capacity,
        "cores": sample.get("cores"),
        "memory_current_bytes": sample.get("memory_current_bytes"),
        "memory_max_bytes": sample.get("memory_max_bytes"),
        "jobs": jobs,
    }


# --- corroboration: the fresh face a wedged verdict needs ---

# The death evidences a fresh face can carry for one job,
# in the order they are read: the tree's root pid dead or
# absent from the fresh table, the run directory gone, or
DEATH_EVIDENCES = ("root-pid-dead", "run-dir-gone", "heartbeat-not-advancing")


def death_evidence(face):
    """The corroborating death evidence one job's fresh
    face carries, or None.
    The face is a fresh reading of the venue itself, taken
    """
    if not isinstance(face, dict):
        return None
    if face.get("root_pid_alive") is False:
        return "root-pid-dead"
    if face.get("run_dir_present") is False:
        return "run-dir-gone"
    if face.get("heartbeat_advanced") is False:
        return "heartbeat-not-advancing"
    return None


def face_reading(face):
    """How one job's fresh face reads, for a withheld
    reap's report: "dead" when a death evidence stands
    (the reap was licensed), "alive" when a leg positively
    """
    if death_evidence(face) is not None:
        return "dead"
    if isinstance(face, dict):
        for key in ("root_pid_alive", "run_dir_present", "heartbeat_advanced"):
            if face.get(key) is True:
                return "alive"
    return "unread"


def write_state(state: dict, var_dir) -> Path:
    """Write one venue's state file through the unified
    writer (the foundation's staged_write — the venue's one
    write seam): a denied or failed write leaves the
    """
    var_dir = Path(var_dir)
    var_dir.mkdir(parents=True, exist_ok=True)
    target = var_dir / f"venue-state-{state['venue']}.json"
    staged_write(target, (json.dumps(state, indent=2) + "\n").encode())
    return target


def stamp_actuate_decisions(state, sample, records_by_run_id, *, now_epoch):
    """The actuate-tier collapse (register V-6): the reap
    decisions are taken at the sampler's own read, in the
    same pass that took the samples — the corroborating
    fresh face is this read itself (a wedged candidate's
    root standing in the fresh table, or absent from it).
    The decisions are stamped on the state face as
    actuate_decisions; the actuate pass executes the stamp
    and computes no decisions of its own. Returns the
    stamp dict."""
    from .venue_actuate import reap_decisions

    faces = {}
    for job in sample.get("jobs", []):
        run_id = job.get("run_id")
        if run_id is None:
            continue
        faces[run_id] = {
            "root_pid_alive": bool(job.get("tree_alive")),
            "run_dir_present": True,
        }
    for job in state.get("jobs", []):
        run_id = job.get("run_id")
        if run_id is not None and run_id not in faces:
            faces[run_id] = {"root_pid_alive": None, "run_dir_present": False}
    decisions, suspended, uncorroborated = reap_decisions(
        state,
        records_by_run_id,
        now_epoch=now_epoch,
        corroboration=faces,
    )
    stamp = {
        "decisions": decisions,
        "suspended": suspended,
        "uncorroborated": uncorroborated,
        "decided_at": sample.get("at"),
    }
    state["actuate_decisions"] = stamp
    return stamp


def derive_state(var_dir, venue, records_by_run_id=None):
    """The venue's state face, derived at read time
    (register V-3): the classifier run over the sample
    store's last two samples for the venue, with the disk
    block and the backoff stamp composed in — the same
    face write_state used to maintain as a file, computed
    by the reader instead. Returns None when the store
    holds no sample for the venue (a Colab session's face
    is the lease lifecycle's own projection and never
    stands in this store). Records default to the records
    store's read per sampled run id; a record that cannot
    be read prices as an empty record, never a failure."""
    from . import venue_sample as sample_mod

    store = sample_mod.SampleStore(root=var_dir)
    history = store.history(str(venue))
    if not history:
        return None
    sample = history[-1]
    prev_sample = history[-2] if len(history) > 1 else None
    if records_by_run_id is None:
        records_by_run_id = {}
        first_seen = {}
        for entry in history:
            for job in entry.get("jobs", []):
                run_id = job.get("run_id")
                if run_id is not None and run_id not in first_seen:
                    first_seen[run_id] = entry.get("at")
        for job in sample.get("jobs", []):
            run_id = job.get("run_id")
            if run_id is None:
                continue
            rec = {}
            try:
                from .records import load_run_record

                rec = dict(load_run_record(run_id) or {})
            except Exception:  # noqa: BLE001 — a record read never blinds the face
                rec = {}
            if first_seen.get(run_id) is not None:
                rec.setdefault("first_seen_at", first_seen[run_id])
            records_by_run_id[run_id] = rec
    state = classify(prev_sample, sample, records_by_run_id)
    thresholds = sample_mod.load_disk_thresholds(var_dir).get(str(venue))
    block = sample_mod.disk_block(sample, thresholds)
    if block is not None:
        state["disk"] = block
    stamp = store.load_backoff(str(venue))
    if stamp is not None:
        state["read_interval_s"] = stamp.get("interval_s")
        state["next_read_at"] = stamp.get("next_read_at")
    # The actuate decisions are taken here, at the read
    # that produced the face — no later pass re-reads the
    # samples to re-decide them.
    from .foundation import epoch as _epoch

    stamp_actuate_decisions(
        state, sample, records_by_run_id, now_epoch=_epoch(sample.get("at"))
    )
    return state
