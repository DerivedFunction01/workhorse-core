"""Colab venue-state parity (venue-state mechanism, step 6).

The local venues' classification comes from the sampler's
/proc reads; Colab has no process table to read, so the
reap pass computes a classification from the reads it
already makes — the shared session snapshot and each
record's live-jobs projection — into the same state-file
shape, through the same classifier, so every measure
reads one surface. The parity is of shape, not of
quantity: the classifier verdicts this leg's jobs in the
evidence vocabulary its signal supports (below), never
in the process vocabulary the sampler's reads support.

The progression signal a Colab run offers is its evidence
clock: the run record's last_evidence_at, which the
collector and the sweep advance while the run is attended,
and the record's heartbeat_at, which the venue-state
actuator stamps when its pre-kill check reads the run's
declared heartbeat fresh in-session — the counter is the
later of the two.
A sample's per-job evidence_ticks is that clock's span:
the seconds from the run's start anchor (the birth of
its current incarnation — its resume stamp when it was
resumed, else its first-seen stamp, falling back
through its launch stamps) to its latest evidence
stamp (the sample carries hz 1, so the state file's
evidence_s is the evidence span), and the sample is
marked "signal": "evidence" so the classifier routes it
to the evidence vocabulary. The anchor is constant
across a run's samples, so evidence_delta_s is the
seconds of evidence advance between samples, unchanged
to the digit: evidence advancing is the
evidence-advancing verdict; evidence frozen across two
reap passes is the evidence-frozen verdict, at any age —
a frozen evidence clock is a statement about the
record's attendance, not about the payload, and it
composes no wedged verdict and licenses no reap. A
job's liveness on this leg is carried under its own
names: session_live (the snapshot's liveness, the only
liveness this leg has) and record_standing (the job
stands in the projection because its record stands
non-terminal) — never tree_alive, which names a process
read this leg does not make. A session the snapshot
reads absent has no live jobs. Pid occupancy is
the session's live-job count against no declared capacity:
saturation never verdicts for a Colab session until a
capacity is declared for it, which is the classifier's own
rule, not a special case here.

The process read (cure (2), colab_sample): when the
pass hands this leg its channel, a session whose standing
jobs include a candidate — a live job past its
progression grace, the classifier's own GRACE_S, measured
from its start anchor — takes ONE kernel exec for the
whole candidate set: the sampler's /proc walk on the
session, rooted at /content/runs, reporting each
candidate's tree (root pid, liveness, summed ticks and
resident bytes at the session's clock rate) and its
payload-progress face (the latest stamp on the run's own
output tree — the payload's heartbeat.log among its
products). A candidate the read reports with a tree
carries the process names in the sample, and the
classifier composes the process verdicts over it exactly
as for a local venue; a candidate it cannot report (no
root.pid stands, or the read itself failed) keeps the
evidence face entire — the fallback is the interim,
never a fabricated process face. The bound is the parity
design's own kept: at most one exec per session per
pass, candidates only, and none at all when no candidate
stands or no channel is handed in — the fleet aggregate
takes no exec of its own and is composed from the
per-session samples the pass already built.

One state file per session (var/venue-state-<session>.json)
plus the fleet aggregate (var/venue-state-colab.json) the
Colab dispatch entry's saturation leg reads. Apart from
the bounded process read above, every input is a local
file or the pass's shared snapshot.

A session whose lease record has left the store is gone,
whatever its last classification said: the pass terminalizes
its state file in place — state "gone", every carried job
verdicted gone with its liveness face dead, sampled at
the pass —
instead of leaving a wedged or advancing verdict standing
against a session the source of truth no longer lists. A
file already gone is left as it stands; its stamp is when
it terminalized.
"""

import importlib.util as _ilu
import json
from pathlib import Path

from ..core import foundation, records

# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form, as
# the lease core binds it.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent.parent.parent / "paths.py"
)
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

_LEAVES = None


def _leaves():
    """The runner's sampler/classifier leaves, loaded by
    path behind a synthetic package whose foundation is a
    shim over this package's own foundation (the leaves'
    epoch and staged_write, single-sourced here). Loaded
    once; the reap pass calls this under its own guard, so
    a load failure disables the parity phase, never the
    reap."""
    global _LEAVES
    if _LEAVES is not None:
        return _LEAVES
    import sys
    import types

    runner_dir = _paths.RUNNER_DIR

    package = types.ModuleType("venue_state_runner")
    package.__path__ = [str(runner_dir)]
    shim = types.ModuleType("venue_state_runner.foundation")
    shim.epoch = foundation.epoch
    shim.staged_write = foundation.staged_write
    sys.modules["venue_state_runner"] = package
    sys.modules["venue_state_runner.foundation"] = shim
    leaves = {}
    for name in ("venue_sample", "venue_classify", "colab_sample"):
        spec = _ilu.spec_from_file_location(
            f"venue_state_runner.{name}", runner_dir / f"{name}.py"
        )
        module = _ilu.module_from_spec(spec)
        sys.modules[f"venue_state_runner.{name}"] = module
        spec.loader.exec_module(module)
        leaves[name] = module
    _LEAVES = leaves
    return leaves


def run_record_for(repo: Path, run_id: str):
    """One runner run record by id, read plainly from the
    runs store, or None."""
    try:
        data = json.loads((repo / "results" / "runs" / f"{run_id}.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _stamp_epoch(source, keys):
    """The first parseable stamp among keys on one source,
    as epoch seconds, or None."""
    if not isinstance(source, dict):
        return None
    for key in keys:
        value = source.get(key)
        if value is None:
            continue
        try:
            return int(foundation.parse_dt(str(value)).timestamp())
        except (TypeError, ValueError):
            continue
    return None


def _start_ticks(run_rec, entry):
    """A run's start anchor: the birth of its current
    incarnation — the resume stamp when it was resumed,
    else the first-seen stamp, falling back through its
    launch stamps — the classifier's own anchor chain
    (_first_seen_epoch), read over the run record and
    its live-jobs entry. None is an honest unknown."""
    for source in (run_rec, entry):
        ticks = _stamp_epoch(
            source,
            ("resumed_at", "first_seen_at", "started_at", "launch_at",
             "launch_confirmed_at"),
        )
        if ticks is not None:
            return ticks
    return None


def _evidence_ticks(run_rec, entry):
    """A run's progression counter: the span from its
    start anchor to the latest of its evidence stamps —
    the evidence clock itself and the heartbeat stamp the
    actuator writes when a reap reads a fresh heartbeat
    in-session (a heartbeat is evidence of exactly the
    same standing: the payload proved life at that
    moment). The anchor is constant across a run's
    samples, so the counter's deltas are the evidence
    advance exactly; its absolute reading is a true
    duration. Zero is the honest floor — a run with no
    readable clock reads frozen, and the grace decides
    what that means."""
    latest = None
    for source in (run_rec, entry):
        if not isinstance(source, dict):
            continue
        for key in ("last_evidence_at", "heartbeat_at"):
            value = source.get(key)
            if value is None:
                continue
            try:
                ticks = int(foundation.parse_dt(str(value)).timestamp())
            except (TypeError, ValueError):
                continue
            if latest is None or ticks > latest:
                latest = ticks
    start = _start_ticks(run_rec, entry)
    if latest is None:
        return 0
    return max(0, latest - (start if start is not None else 0))


def _projection(repo: Path, rec: dict, *, session_live: bool):
    """The projection leg's per-job faces plus the read
    metadata the process read prices from: each standing
    run's start anchor (its candidacy age) and the output
    tree its record names (remote_out). The metadata is
    the pass's own working data; it never rides the
    sample."""
    jobs = []
    meta = {}
    for entry in records.live_jobs(repo, rec):
        if entry.get("kind") != "run":
            continue
        run_rec = run_record_for(repo, entry["id"]) or {}
        jobs.append(
            {
                "run_id": entry["id"],
                "root_pid": None,
                "session_live": bool(session_live),
                "record_standing": True,
                "evidence_ticks": _evidence_ticks(run_rec, entry),
            }
        )
        meta[entry["id"]] = {
            "anchor": _start_ticks(run_rec, entry),
            "remote_out": run_rec.get("remote_out"),
        }
    return jobs, meta


def session_sample(repo: Path, rec: dict, *, session_live: bool, at: str) -> dict:
    """One session's sample in the projection leg's own
    shape — marked "signal": "evidence", its per-job
    quantities the evidence clock's — from the record's
    live-jobs projection and the run records behind it."""
    jobs, _meta = _projection(repo, rec, session_live=session_live)
    return {
        "venue": rec["session"],
        "at": at,
        "hz": 1,
        "signal": "evidence",
        "pids_current": len(jobs),
        "pids_max": None,
        "jobs": jobs,
        "errors": [],
    }


# The process read's bounds: the kernel exec's remote
# timeout rides inside the client bound, both in the
# lease furniture's own ranges (the pulse's 60/90, the
# keepalive launch's 120/90) — one exec per session per
# pass is the traffic bound; these are its wall bounds.
PROBE_REMOTE_TIMEOUT_S = "120"
PROBE_CLIENT_TIMEOUT_S = 150


def colab_process_read(colab, repo: Path, session: str, candidates: list):
    """One kernel exec against the session: the Colab
    process read (colab_sample) over the candidate set.
    Returns the parsed read, or None when the exec itself
    failed — a stall, a refusal, a nonzero return: the
    read's absence, on which every candidate keeps its
    evidence face. A read that answers is a read, however
    few candidates it reports."""
    leaves = _leaves()
    script = foundation.var_dir(repo) / "colab-process-probe.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    foundation.staged_write(
        script,
        leaves["colab_sample"]
        .build_colab_probe_script(candidates)
        .encode(),
    )
    try:
        r = colab(
            "exec",
            "-s",
            session,
            "--timeout",
            PROBE_REMOTE_TIMEOUT_S,
            "-f",
            str(script),
            timeout=PROBE_CLIENT_TIMEOUT_S,
        )
    except Exception:  # noqa: BLE001 — the channel's failure is the read's absence
        return None
    if r is None or r.returncode != 0:
        return None
    return leaves["colab_sample"].parse_colab_probe(r.stdout or "")


def session_sample_read(
    repo: Path, rec: dict, *, session_live: bool, at: str, colab
) -> dict:
    """One session's sample with the process read merged
    over the projection: the candidates — live jobs past
    their progression grace — take one exec between them;
    a candidate the read reports with a tree carries the
    process face entire (the evidence names dropped, the
    read's hz stamped on the job), a candidate it reports
    without one keeps its evidence face and gains the
    payload-progress stamp when the read took it, and on
    the read's failure every job keeps the evidence face
    entire with the failure named in the sample's errors.
    No candidate, or a session the snapshot reads not
    live, takes no exec at all."""
    jobs, meta = _projection(repo, rec, session_live=session_live)
    sample = {
        "venue": rec["session"],
        "at": at,
        "hz": 1,
        "signal": "evidence",
        "pids_current": len(jobs),
        "pids_max": None,
        "jobs": jobs,
        "errors": [],
    }
    if colab is None or not session_live:
        return sample
    parsed_at = foundation.parse_dt(at)
    at_epoch = int(parsed_at.timestamp()) if parsed_at is not None else None
    grace_s = _leaves()["venue_classify"].GRACE_S
    candidates = []
    for job in jobs:
        anchor = meta[job["run_id"]]["anchor"]
        if anchor is None or at_epoch is None:
            continue
        if at_epoch - anchor > grace_s:
            candidates.append(
                {
                    "run_id": job["run_id"],
                    "remote_out": meta[job["run_id"]]["remote_out"],
                }
            )
    if not candidates:
        return sample
    read = colab_process_read(colab, repo, rec["session"], candidates)
    if read is None:
        sample["errors"].append(
            f"process read failed for session {rec['session']}"
        )
        return sample
    sample["errors"].extend(read["errors"])
    by_id = {job["run_id"]: job for job in jobs}
    for cand in candidates:
        entry = read["jobs"].get(cand["run_id"])
        if entry is None:
            continue
        job = by_id[cand["run_id"]]
        if "tree_alive" in entry:
            face = {
                "run_id": job["run_id"],
                "root_pid": entry["root_pid"],
                "tree_alive": entry["tree_alive"],
                "cpu_ticks": entry["cpu_ticks"],
                "rss_bytes": entry["rss_bytes"],
            }
            if read.get("hz"):
                face["hz"] = read["hz"]
            if entry.get("payload_progress_at") is not None:
                face["payload_progress_at"] = entry["payload_progress_at"]
            job.clear()
            job.update(face)
        elif entry.get("payload_progress_at") is not None:
            job["payload_progress_at"] = entry["payload_progress_at"]
    return sample


def fleet_sample(repo: Path, recs: list, live_by_session: dict, at: str) -> dict:
    """The fleet aggregate sample (venue "colab"): every
    home record's live runs under one venue key — the file
    the Colab dispatch entry's saturation leg reads. The
    projection form, composed from fresh projections;
    pass_colab composes its aggregate from the per-session
    samples it built instead, so process faces the read
    took ride the aggregate unchanged."""
    jobs = []
    for rec in recs:
        sample = session_sample(
            repo, rec, session_live=bool(live_by_session.get(rec["session"])), at=at
        )
        jobs.extend(sample["jobs"])
    return {
        "venue": "colab",
        "at": at,
        "hz": 1,
        "signal": "evidence",
        "pids_current": len(jobs),
        "pids_max": None,
        "jobs": jobs,
        "errors": [],
    }


def _first_seen(store, sample) -> dict:
    """run id -> the earliest sample stamp that saw it,
    over the venue's whole store plus this sample (the
    sampler entry's enrichment, mirrored): the age anchor
    the classifier's grace and timeout verdicts measure
    from."""
    seen = {}
    path = store.path_for(str(sample["venue"]))
    lines = []
    if path.exists():
        lines = path.read_text().splitlines()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        for job in entry.get("jobs", []):
            run_id = job.get("run_id")
            if run_id is not None and run_id not in seen:
                seen[run_id] = entry.get("at")
    for job in sample.get("jobs", []):
        run_id = job.get("run_id")
        if run_id is not None and run_id not in seen:
            seen[run_id] = sample.get("at")
    return seen


def classify_and_write(repo: Path, sample: dict) -> dict:
    """Append one sample to the venue's store, classify it
    against the previous sample through the shared
    classifier, and write the state file. Returns the
    state dict written."""
    leaves = _leaves()
    var_dir = foundation.var_dir(repo)
    store = leaves["venue_sample"].SampleStore(
        root=var_dir, writer=foundation.staged_write
    )
    history = store.last_two(str(sample["venue"]))
    prev_sample = history[-1] if history else None
    first_seen = _first_seen(store, sample)
    store.append(sample)
    records_by_run_id = {}
    for job in sample.get("jobs", []):
        run_id = job.get("run_id")
        run_rec = run_record_for(repo, run_id) or {}
        enriched = {
            "caller": run_rec.get("caller"),
            "timeout_s": run_rec.get("timeout_s"),
            "started_at": run_rec.get("started_at"),
            "resumed_at": run_rec.get("resumed_at"),
            # The launch facts ride the enrichment: the
            # classifier's pre-launch verdict reads the
            # record's state and launch stamps, and an
            # enrichment without them would leave every
            # job on this leg unprovable either way.
            "state": run_rec.get("state"),
            "launch_at": run_rec.get("launch_at"),
            "launch_confirmed_at": run_rec.get("launch_confirmed_at"),
        }
        if first_seen.get(run_id) is not None:
            enriched["first_seen_at"] = first_seen[run_id]
        records_by_run_id[run_id] = enriched
    state = leaves["venue_classify"].classify(prev_sample, sample, records_by_run_id)
    leaves["venue_classify"].write_state(state, var_dir)
    return state


def state_file_sessions(repo: Path) -> list:
    """Every session carrying a venue-state file, the
    aggregate excluded."""
    var_dir = foundation.var_dir(repo)
    sessions = []
    for path in sorted(var_dir.glob("venue-state-*.json")):
        name = path.name[len("venue-state-"):-len(".json")]
        if name and name != "colab":
            sessions.append(name)
    return sessions


def terminalize_gone(repo: Path, session: str, at: str) -> dict:
    """Write the terminal state for a session whose lease
    record has left the store: state "gone" in the state
    file's exact schema, the previous file's jobs carried
    with their liveness faces dead and their verdicts
    gone. Not a
    sample — nothing is appended to the sample store, so a
    session that ever returns classifies from its own fresh
    samples. A file already gone is returned unwritten."""
    leaves = _leaves()
    var_dir = foundation.var_dir(repo)
    prev = foundation.load_json(
        var_dir / f"venue-state-{session}.json", None) or {}
    if prev.get("state") == "gone":
        return prev
    jobs = []
    for job in prev.get("jobs", []):
        # The carried job's liveness is set dead under the
        # names the job itself carries — a process face's
        # tree_alive, a projection face's session_live /
        # record_standing — and its measured delta zeroed
        # under its own name; no face gains a name it
        # never had.
        dead = {**job, "verdict": "gone"}
        for key in ("tree_alive", "session_live", "record_standing"):
            if key in dead:
                dead[key] = False
        for key in ("cpu_delta_s", "evidence_delta_s"):
            if key in dead:
                dead[key] = 0.0
        jobs.append(dead)
    state = {
        "venue": session,
        "state": "gone",
        "sampled_at": at,
        "pids_current": 0,
        "pids_capacity": prev.get("pids_capacity"),
        "memory_current_bytes": prev.get("memory_current_bytes"),
        "memory_max_bytes": prev.get("memory_max_bytes"),
        "jobs": jobs,
    }
    leaves["venue_classify"].write_state(state, var_dir)
    return state


def pass_colab(
    repo: Path, recs: list, live_by_session: dict, at: str, colab=None
) -> dict:
    """The reap pass's parity phase: classify every home-
    venue record's session and the fleet aggregate, from
    the pass's own reads; terminalize the sessions whose
    records have left the store. Returns {venue: state
    name} for the pass's report. The caller guards the
    phase — a parity failure never breaks the reap.

    colab is the pass's channel callable, handed in for
    the process read (session_sample_read): with it, a
    session standing past-grace candidates takes its one
    bounded exec; without it the phase is the projection
    entire, exactly the pre-cure form. The fleet aggregate
    is composed from the per-session samples this pass
    built — the same jobs, process faces included — and
    takes no exec of its own."""
    written = {}
    home = [
        rec
        for rec in recs
        if (rec.get("venue") or foundation.VENUE) == foundation.VENUE
    ]
    session_samples = []
    for rec in home:
        if colab is not None:
            sample = session_sample_read(
                repo,
                rec,
                session_live=bool(live_by_session.get(rec["session"])),
                at=at,
                colab=colab,
            )
        else:
            sample = session_sample(
                repo,
                rec,
                session_live=bool(live_by_session.get(rec["session"])),
                at=at,
            )
        session_samples.append(sample)
        state = classify_and_write(repo, sample)
        written[rec["session"]] = state["state"]
    recorded = {rec["session"] for rec in recs}
    recorded |= {rec["session"] for rec in records.all_records(repo)}
    for session in state_file_sessions(repo):
        if session in recorded or live_by_session.get(session):
            continue
        state = terminalize_gone(repo, session, at)
        written[session] = state["state"]
    if home:
        jobs = []
        for sample in session_samples:
            jobs.extend(sample["jobs"])
        fleet = {
            "venue": "colab",
            "at": at,
            "hz": 1,
            "signal": "evidence",
            "pids_current": len(jobs),
            "pids_max": None,
            "jobs": jobs,
            "errors": [],
        }
        state = classify_and_write(repo, fleet)
        written["colab"] = state["state"]
    return written
