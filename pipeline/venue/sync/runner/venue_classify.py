#!/usr/bin/env python3
"""Venue-state classification: two samples in, one verdict out.

The classifier half of the venue-state mechanism (plan:
venue-state classification + state surface). A venue's truth
is its process table, never a run record's face: the sampler
(sync/runner/venue_sample.py) reads, per venue, the pid
table's occupancy, the cgroup memory reading, and every live
job tree's summed CPU ticks and resident memory; this leaf
turns two consecutive samples into the venue's state and one
verdict per job, and writes the state file the measures read
(var/venue-state-<venue>.json). The memory readings ride
the faces as diagnosis only — each job's rss_bytes, the
venue's memory_current_bytes / memory_max_bytes — and are
never verdict inputs; a sample carrying no memory reading
(an old-shape sample, the record-projection leg's sample)
classifies with both faces None, the honest absence.

Pure over its inputs: the previous sample, the current
sample, and the run records by run id (caller, timeout,
and the launch facts the pre-launch verdict reads —
presence and progress come from the samples).
A classification issues on two samples; a first sample ever
carries no deltas and verdicts no job wedged.

Per-job verdicts:

- advancing: the tree's CPU time grew between the samples.
- stalled: the tree is alive, its CPU time is frozen (or it
  was not in the previous sample, so no delta exists), and
  it is within its progression grace and its record's
  timeout.
- wedged: the tree is alive with frozen CPU time and its
  age — now minus its age anchor (the incarnation birth:
  the record's resume stamp when it was resumed, else
  the record enrichment's first_seen_at, falling back
  through the record's own launch stamps) — exceeds the
  grace, or exceeds the record's timeout_s. A tree still advancing past its
  timeout verdicts advancing here; the timeout reap keys
  off the record, not this verdict.
- pre-launch: the job's record says it never launched —
  a pre-launch state (starting / claiming) and no
  launch_at / launch_confirmed_at — so there is no job
  tree for the samples to read at all: the sampler's
  tree_alive for such a run is its run directory's
  existence on the venue, not a process, and a frozen
  or absent process table under that directory is the
  directory's stillness, not a wedged job. The verdict
  holds whatever the tree reads, and a pre-launch job
  contributes no live tree to the venue state below —
  the state never inherits "wedged" (nor a false
  "advancing") from a run that never started. The
  specimen (the bake-off fire): a launcher
  killed inside its upload window, after its warm
  session was assigned, left its run directory standing
  on a healthy session; two samples read the directory
  as a frozen tree and the session verdicted wedged
  while other work ran on it healthily.
- gone: the tree is not alive in the current sample.

A job present in the previous sample and absent now is
omitted: it left the table between samples and its record
settles elsewhere.

The record-projection leg — the Colab samples the lease
lifecycle composes from run records, marked
"signal": "evidence" on the sample — has no process
table to read, and its jobs classify in the evidence
vocabulary, never the process vocabulary above:

- evidence-advancing: the job's evidence clock — the
  span from its start anchor to its latest evidence
  stamp — grew between the samples.
- evidence-frozen: the evidence clock is unchanged
  between the samples, at any age. A frozen evidence
  clock is a statement about the record's attendance,
  not about the payload: it composes no wedged verdict,
  at no age and past no timeout, and licenses nothing.
- stalled: no delta exists to measure (a first sample,
  the job absent from the previous sample, or a counter
  that moved backwards) — the standing neutral verdict,
  as on the process leg.
- pre-launch and gone read as on the process leg: the
  record's launch fact, and the session snapshot's
  liveness.

An evidence job's face carries the signal under its own
names — session_live (the snapshot's liveness, the only
liveness this leg has), record_standing (the job stands
in the projection because its record stands
non-terminal), evidence_s and evidence_delta_s — and
never tree_alive / cpu_s / cpu_delta_s: those names are
a process read, and this leg makes none. The venue
state on this leg is "advancing" when a live job's
evidence advanced (or, when nothing has been measured
yet, when live jobs stand — occupancy, as the process
leg reads live trees), "evidence-frozen" when live jobs
stand and a measured freeze stands among them with no
advance, and "idle" when none stand; saturation never
verdicts here, as the leg declares no capacity.

Where the Colab process read stands (colab_sample: one
kernel exec per session per pass, candidates past their
grace only), a projection sample carries process faces
on the jobs the read reached — tree_alive, cpu_ticks at
the job's own hz, rss_bytes — beside evidence faces on
the jobs it did not. Such a sample classifies per job,
in the mixed composition (_classify_mixed): a process
job verdicts in the process vocabulary on real ticks,
an evidence job in the evidence vocabulary, and each
face keeps its own names in the state file. A job whose
face changed kind between the two samples — evidence
last pass, process this, or the reverse — has no honest
delta: the mixed composition reads no delta across the
change (the previous job of the other kind is no
previous sample of this quantity), so the job verdicts
stalled on its new face, never advanced or frozen on a
fabricated difference. The state signal names the mix:
"mixed" when both kinds stand, "process" when every
job carries a process face, "evidence" (the pure
composition) when none does — the decision seam reads
the signal and the per-job names together, so a genuine
wedged verdict on a process face in a mixed state is
the seam's to corroborate, and an evidence face in the
same state still licenses nothing.

The read also carries each reached job's
payload_progress_at: the latest stamp on the run's own
output tree — the payload's progress channel, its
heartbeat.log among the products. The face rides the
state beside either vocabulary, and it decides nothing
here: no verdict composes from it, no state derivation
reads it, and it is neither death evidence nor
corroboration. A tree frozen on real ticks whose
payload stamps advance verdicts on its ticks; the pair
of faces is a diagnosis a reader prices, not a verdict
this leaf softens.

A wedged verdict is a classification, not a reap licence:
it composes only from a genuine process read (the
sampler's samples, and the projection leg's process-read
faces where the read stands); the projection leg's
frozen evidence face is evidence-frozen and never
reaches this paragraph. A
wedged verdict rests on two stored samples — the
projection — and a projection can freeze while the venue
lives (the
reaps on record: wall-riding payloads asleep in
jittered backoff read cpu 0.0 with frozen outputs while
alive and working, and were killed on the frozen face).
A reap on a wedged verdict therefore requires
corroborating death evidence from a fresh face — a
reading of the venue itself taken after the samples the
verdict rests on (death_evidence / face_reading below,
consumed by venue_actuate.reap_decisions, the one
decision seam both actuator legs share). The timeout
reap is not the verdict's: it keys off the record's own
bound and carries no such requirement.

Venue states, in precedence order:

- saturated: pids_current is at or above the saturation
  threshold of capacity — the saturation ratio's line,
  floored by the system reserve, whichever comes first
  (the sample's declared pids when it carries one, else
  its pids_max). Saturation outranks the job-derived
  states: a table at its ceiling refuses new work
  whatever the tracked jobs are doing — including when
  no tracked job is live and the table is held by
  untracked processes.
- wedged: at least one live job is wedged and none is
  advancing.
- advancing: at least one job tree is live (and the venue
  is neither saturated nor wedged by the rule above).
- idle: no live job trees. A pre-launch job is not a live
  job tree for this derivation (see its verdict above):
  a venue whose only sampled jobs never launched reads
  idle, not advancing on a directory's existence.

The unreachable state is NOT computed here: it is a
transport verdict the bin entry writes when a venue cannot
be sampled at all.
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
    free remainder is inside the reserve
    (envelope.SYSTEM_RESERVE_THREADS), whatever ratio a
    configuration carries. At today's scales the ratio
    binds first; the floor is the invariant that keeps
    the reserve true at any capacity or ratio."""
    return min(saturation_ratio * capacity, capacity - SYSTEM_RESERVE_THREADS)


def _capacity(sample: dict):
    """The venue's declared pid capacity: a declared value
    the sample carries (pids_declared / pids_capacity, from
    the shape's budget) wins; else the sample's own read of
    the table's ceiling (pids_max)."""
    for key in ("pids_declared", "pids_capacity"):
        value = sample.get(key)
        if value:
            return value
    return sample.get("pids_max")


def _first_seen_epoch(rec: dict):
    """A job's age anchor: the birth of the run's current
    incarnation. A resumed run's anchor is its resume
    stamp — the incarnation the samples are looking at
    was born there, and judging it on the original run's
    cumulative age verdicts a minutes-old relaunch as
    hours old. An unresumed run anchors on the first-seen
    stamp the bin entry enriches the record with (the
    earliest sample that saw the run), falling back
    through the record's own launch stamps. None is an
    honest unknown — an unanchored job is within grace
    by construction."""
    for key in ("resumed_at", "first_seen_at", "started_at", "launch_at", "launch_confirmed_at"):
        value = epoch(rec.get(key))
        if value is not None:
            return value
    return None


def _never_launched(rec: dict) -> bool:
    """The record says the run never launched: a
    pre-launch state and neither launch stamp. Both
    stamps are required absent — a record carrying
    either has a launch in its history whatever its
    state says (the resume specimen that froze at
    "starting" carrying both) — and the state is
    required present: a caller that cannot supply the
    record's state and launch stamps (an enrichment
    without them, a record that does not stand) proves
    nothing about the launch, and the tree's own reading
    governs, as before."""
    return (
        rec.get("state") in ("starting", "claiming")
        and not rec.get("launch_at")
        and not rec.get("launch_confirmed_at")
    )


def _job_verdict(job, prev_job, rec, *, now_epoch, first_sample, hz, grace_s):
    """(verdict, cpu_delta_s) for one job in the current
    sample. cpu_delta_s is None whenever no honest delta
    exists: no previous sample, the job absent from it, the
    tree gone, or a tick counter that moved backwards (a
    re-rooted tree — progression unknowable, never read as
    frozen)."""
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
    absent from it, the session not live, or a counter
    that moved backwards (progression unknowable, never
    read as frozen). A measured zero is evidence-frozen
    at any age: this leg composes no wedged verdict."""
    if not job.get("session_live"):
        return "gone", None
    delta_s = None
    if not first_sample and prev_job is not None:
        # A previous sample written before the split named
        # the same span cpu_ticks; the quantity is the
        # evidence span under either name, so the delta
        # across the transition pass is exact.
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
    on the state as the sample was marked."""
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
    a process job through _job_verdict on real ticks at
    the job's own hz, an evidence job through
    _evidence_job_verdict at the evidence clock's hz of
    1 — each face keeping its own names. A previous job
    of the other kind is no previous sample of this
    quantity: the delta across a face change is a break,
    read as no delta (stalled), never as a difference.
    The venue state derives over both live sets in the
    module docstring's order, and the state signal names
    the mix."""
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
    maps run id -> run record (or an enrichment of it). The
    sample's own hz, when it carries one, overrides the
    caller's. A sample marked "signal": "evidence" is the
    record-projection leg's and classifies in the evidence
    vocabulary (_classify_evidence) — or, when the Colab
    process read stood for at least one of its jobs, per
    job in the mixed composition (_classify_mixed); every
    other sample is the sampler's process read. Returns
    the state dict in the state file's exact schema."""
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
    # make it read advancing (its verdict above).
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
# the job's liveness probe — its declared heartbeat, read
# fresh — showing no advance. Any one of them licenses a
# reap on a wedged verdict; no other reading does.
DEATH_EVIDENCES = ("root-pid-dead", "run-dir-gone", "heartbeat-not-advancing")


def death_evidence(face):
    """The corroborating death evidence one job's fresh
    face carries, or None.

    The face is a fresh reading of the venue itself, taken
    after the two samples the verdict rests on, normalized
    by the reading leg into {"root_pid_alive": bool|None,
    "run_dir_present": bool|None, "heartbeat_advanced":
    bool|None}. A leg's None is that leg unread (the face
    could not take it), never a reading — and an unread
    leg is never death evidence: only a leg that
    positively reads death corroborates. A face carrying
    no reading at all (None, or every leg unread) returns
    None, exactly as a face whose legs read life does."""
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
    reads life and none reads death, "unread" when the
    face carries no leg's reading — no face was taken, or
    every leg was unread."""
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
    standing file byte-identical, so a measure never reads
    a torn state. Returns the file's path."""
    var_dir = Path(var_dir)
    var_dir.mkdir(parents=True, exist_ok=True)
    target = var_dir / f"venue-state-{state['venue']}.json"
    staged_write(target, (json.dumps(state, indent=2) + "\n").encode())
    return target
