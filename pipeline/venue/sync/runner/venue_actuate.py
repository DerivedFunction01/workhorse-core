"""Venue-state actuators: the decisions and payloads that act
on the classification (venue-state mechanism, step 4).

The classifier (sync/runner/venue_classify.py) verdicts; this
leaf turns verdicts into the mechanism's three acts:

- Reap: a wedged job — and any live tree past its record's
  timeout, the classifier's advancing-past-timeout case
  included, since the timeout reap keys off the record —
  is killed venue-side by the reap payload and its record
  settles failed with the two CPU samples as evidence. The
  payload sweeps by run-dir match across the whole process
  table, not only the root's process group: a tree can
  outlive its root (descendants reparented to init keep the
  run dir in their command line or cwd while the root-pid
  read sees nothing), so the kill set is the union of the
  root's descendants, the root's process-group members, and
  every process naming the run dir — and the settle is
  licensed only by a verified-empty table: a reap that
  leaves a survivor never writes the exit file and never
  settles the record.
- Reap suspension: a program named in the reap-
  suspension declaration (config/reap-suspensions.json,
  seeded from the tracked example beside it) is never
  reaped, on either leg — the decision seam withholds
  the decision and names the run suspended instead, so
  no consumer of reap_decisions can bypass it, and the
  passes report the suspension rather than skipping in
  silence. Classification, sampling, and reporting for
  the population are untouched; only the kill is held.
  The standing suspension is one program
  population's, commissioned after the
  actuator reaped a run of that population
  on a frozen-evidence
  "wedged" verdict (cpu_delta_s 0.0) while the sampler
  read the same tree alive 54 s earlier — nine of that
  night's local-target kills carry the actuator's own
  reap stamp on the same evidence class. The suspension
  lifts only when the classifier cure lands and is
  proven against that night's reap set — the lift is a
  later act on the same declaration, never a date.
- Corroboration for a wedged reap: a decision on the
  classifier's wedged verdict — and only that leg; the
  timeout reap keys off the record and is unbound —
  requires corroborating death evidence from a fresh
  face (venue_classify.death_evidence): the tree's root
  pid dead or absent from a fresh sample, the run
  directory gone, or the job's liveness probe showing
  no advance. The decision seam withholds a wedged
  candidate whose supplied face carries no death
  evidence and returns it named in the third element,
  so no consumer of reap_decisions can reap on the
  frozen projection alone, and the passes report the
  hold rather than skipping in silence. The requirement
  is general, not population-scoped: the frozen face is
  an evidence-class defect, and the specimens that
  convict it are one population's only because that is
  where the shape occurred. The evidence is supplied
  per leg — the local pass takes one fresh sampler
  probe of the target; the Colab pass reads the run's
  reader state in-session — and a face that was never
  taken corroborates nothing. On the record-projection
  leg the classifier issues no wedged verdict at all
  (its frozen face is evidence-frozen, a statement about
  the record's attendance), so no Colab candidate
  reaches this requirement from the projection, and the
  decision seam refuses the wedged leg on an evidence
  face outright: the corroboration route stands for
  genuine process faces, whose kills it already governs.
- Hold on a fresh heartbeat: a run whose record declares
  a heartbeat (the manifest's declaration, stamped on the
  record at launch) is checked before any signal — the
  payload stats the file in the run's own directories,
  and a heartbeat inside its freshness window holds the
  reap: the payload is alive by its own proof, the entry
  stamps the record's heartbeat_at / last_evidence_at
  from the reading, and nothing settles. The Colab leg's
  form (colab_actuate), ported here verbatim in substance.
- Saturation refusal: a fresh state file reading
  "saturated" refuses a new dispatch to that venue, naming
  the state; a stale or absent file refuses nothing — a
  measure's silence is not a verdict.
- Share sizing: a dispatch stamps the job's parallelism
  share — the shape's declared cores scaled by the venue's
  free pid fraction from the state file — into the run
  environment and onto the record. A gate-class job on
  missing or stale evidence floors to one worker instead
  of stamping full declared cores (share_for's gate
  floor), and a timeout reap settles with the reaper's
  own TIMEOUT_KILLED verdict and the run's last progress
  counter attached (timeout_killed_fields).

The decision functions are pure over their inputs (state
dicts, record dicts, process-table dicts, and the reap-
suspension set); the one shared helper they need is the
foundation's epoch, bound at import like the classifier's.
reap_decisions reads the standing suspension declaration
when its caller supplies no set — the read is deployment
data, refreshed per call, so a lift lands with the
declaration's edit and no restart. The venue-side reap script is an
embedded payload whose matching logic mirrors the pure
functions here — the venue cannot import this module, so
the walk is spelled out there and pinned here by fixtures.
"""

import json

from .foundation import epoch
from .venue_classify import death_evidence, face_reading
from .reap_payload import (
    HEARTBEAT_DEFAULT_MAX_AGE_S,
    REAP_EXIT_CODE,
    TERM_GRACE_S,
    build_reap_command,
    parse_reap_output,
)

# A state file older than this is not evidence: the sampler
# writes every 120 s, so three missed cycles mean the
# surface is dark, and a dark surface refuses nothing and
# sizes no share.
STATE_FRESH_S = 360


def load_state(var_dir, venue):
    """One venue's state dict from its state file, or None
    when the file is absent, unreadable, or not a state
    dict. A measure never fails on the surface's absence."""
    from pathlib import Path

    try:
        data = json.loads((Path(var_dir) / f"venue-state-{venue}.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _fresh(state, now_epoch, max_age_s):
    """Whether a state dict is fresh enough to act on: it
    carries a parseable sampled_at no older than the bound
    (and not ahead of the reader's clock beyond slack)."""
    if not isinstance(state, dict) or now_epoch is None:
        return False
    sampled = epoch(state.get("sampled_at"))
    if sampled is None:
        return False
    return -60 <= now_epoch - sampled <= max_age_s


def saturation_refusal(state, *, now_epoch, max_age_s=STATE_FRESH_S):
    """The preflight refusal for a dispatch to a saturated
    venue, or None. Only a fresh "saturated" verdict
    refuses, and the refusal names the state and the table
    that produced it."""
    if not _fresh(state, now_epoch, max_age_s):
        return None
    if state.get("state") != "saturated":
        return None
    return (
        f"venue {state.get('venue')} is saturated "
        f"(venue-state: pids {state.get('pids_current')}/{state.get('pids_capacity')} "
        f"at {state.get('sampled_at')}) — new fires refuse until the table drains "
        "below the watermark"
    )


SHARE_CHUNKS = (2, 4, 6, 8)

# The contention floor (owner direction, 2026-12-28): the
# minimum parallel width a contended birth is granted
# when the counted concurrent demand can carry it — the
# co-tenancy division's floor of one made a contended
# job serial for its whole life while cores stood free.
# The runner's config surface is its environment, as with
# its other bounds: VENUE_SHARE_MIN_FLOOR overrides.
MIN_SHARE_FLOOR = 4


def _min_share_floor() -> int:
    import os

    try:
        return max(1, int(os.environ.get("VENUE_SHARE_MIN_FLOOR", "")))
    except ValueError:
        return MIN_SHARE_FLOOR


def _chunk_for(workers: int) -> int:
    """The conservative chunk a not-exactly-known share
    falls to: the largest ladder chunk (SHARE_CHUNKS) at
    or below the computed share, capped at the ladder's
    top; a computed share of one stays one — the floor is
    never inflated by quantization."""
    for chunk in reversed(SHARE_CHUNKS):
        if workers >= chunk:
            return chunk
    return workers


def share_for(state, cores, *, now_epoch, max_age_s=STATE_FRESH_S, gate_class=False, live_workers=0, known_exact=False, venue_cores=None, demand=None, min_floor=None):
    """The parallelism share a dispatch stamps for one job.

    With a fresh state file carrying the table's occupancy,
    the share is the declared cores scaled by the free pid
    fraction, floored at one worker: a contended venue
    divides its cores, an empty one lends them all. Without
    a fresh reading the share is the declared cores
    unscaled and the basis names why — the dispatch still
    records the share it used, never a silent default.

    A gate-class job (gate_class=True — the caller names
    the class; this leaf does not guess it from a name) is
    the exception (stall-cure step 5, audited defect V5):
    on no state, stale state, or a state with no occupancy
    reading it does NOT stamp the full declared cores on
    missing evidence — it floors to one worker, with the
    basis suffixed "-gate-floor" so the record shows the
    share was a floor on missing evidence, not a sizing.
    A gate is the job class whose burst starves a venue,
    so it is the class that may not size itself blind.

    Co-tenancy division (live_workers — the workers the
    record store shows already committed on this birth's
    venue binding, records.live_share_workers): whatever
    the state-based sizing above computes, the share is
    capped at the cores the live tenants have not taken
    (declared cores minus live_workers, floored at one),
    and the basis gains "-divided" when the cap binds.
    The pid fraction cannot see this commitment — two
    gate jobs at a handful of pids apiece read as an
    empty host while their workers oversubscribe every
    core (specimen: three local gates stamped 16, 16,
    and 15 workers onto one 16-core host inside eight
    minutes, two of them on stale state at full cores).
    The store reading is the runner's own, so the
    division prices even on stale sampler state; with
    no live workers it changes nothing.

    Quantization (owner direction, priced from the
    store's own history): unless the caller certifies
    the active set is known exactly (known_exact — the
    birth's census found every live tenant stamped and
    the set stable across its pricing window), the
    granted share falls to the ladder's chunk at or
    below the computed share (SHARE_CHUNKS 2/4/6/8),
    basis suffixed "-chunked" when it binds. The store's
    repeated-job history prices the conservatism: across
    ten thousand stamped local runs no repeated job
    class shows a wall-time gain from shares above the
    ladder's top, while summed live workers exceeded
    the host's cores at over half of local births — an
    uncertain set is worth a chunk, never a near-full
    share. A known-exact set keeps the exact division.
    The contention floor (venue_cores + demand given):
    when the division binds, the grant floors at
    min(MIN_SHARE_FLOOR, declared cores, venue cores //
    demand) whenever that grant times the demand stays
    within the venue's cores — a contended job keeps a
    working parallel width instead of running serial at
    the cap's floor of one while cores stand free. The
    floored grant is not chunked below the floor. With
    no venue core count or no demand count the floor
    cannot be certified and the division governs, and
    the gate-class floor on missing evidence is
    untouched: it prices a different absence.

    Returns {"workers", "free_fraction", "basis"}; workers
    is None when no core count is declared (nothing to
    stamp — the job form's own default stands).
    """
    if not cores:
        return {"workers": None, "free_fraction": None, "basis": "no-cores-declared"}
    cores = int(cores)
    if state is None:
        if gate_class:
            result = {"workers": 1, "free_fraction": None, "basis": "no-state-gate-floor"}
        else:
            result = {"workers": cores, "free_fraction": None, "basis": "no-state"}
    elif not _fresh(state, now_epoch, max_age_s):
        if gate_class:
            result = {"workers": 1, "free_fraction": None, "basis": "stale-state-gate-floor"}
        else:
            result = {"workers": cores, "free_fraction": None, "basis": "stale-state"}
    else:
        current = state.get("pids_current")
        capacity = state.get("pids_capacity")
        if current is None or not capacity:
            if gate_class:
                result = {"workers": 1, "free_fraction": None, "basis": "no-occupancy-gate-floor"}
            else:
                result = {"workers": cores, "free_fraction": None, "basis": "no-occupancy"}
        else:
            free = max(0.0, min(1.0, 1.0 - current / capacity))
            workers = max(1, int(cores * free)) if free > 0 else 1
            result = {"workers": workers, "free_fraction": round(free, 4), "basis": "state"}
    divided = False
    if live_workers and result["workers"] is not None:
        cap = max(1, cores - int(live_workers))
        if result["workers"] > cap:
            result = {**result, "workers": cap, "basis": result["basis"] + "-divided"}
            divided = True
    floored = False
    if divided and venue_cores and demand:
        # The contention floor: a divided birth floors at
        # a working parallel width instead of the cap's
        # floor of one, when the counted concurrent demand
        # (live tenants plus claiming births plus this
        # one, the caller's count) can carry it — the
        # grant times the demand stays within the venue's
        # cores, else the division governs. The floor
        # never exceeds the job's declared cores. Missing
        # evidence (no venue core count, no demand count)
        # earns no floor: the gate-class floor on missing
        # evidence is a separate protection and stands.
        floor = _min_share_floor() if min_floor is None else int(min_floor)
        grant = min(floor, cores, int(venue_cores) // max(1, int(demand)))
        if grant > result["workers"] and grant * int(demand) <= int(venue_cores):
            result = {**result, "workers": grant, "basis": result["basis"] + "-floored"}
            floored = True
    if not floored and not known_exact and result["workers"] is not None and result["workers"] > 1:
        chunk = _chunk_for(result["workers"])
        if chunk != result["workers"]:
            result = {**result, "workers": chunk, "basis": result["basis"] + "-chunked"}
    return result


def divided_share(state, cores, *, now_epoch, gate_class=False, runs_dir, session=None, exclude_run_id=None):
    """share_for with the co-tenancy division priced from
    the record store: the live workers on the fire's
    session binding (records_share.live_share_workers)
    feed the division directly. The caller naming no
    session prices no division — an unbound fire's
    substrate probe prices its session at gate time
    instead. The division here is certified exact
    (known_exact): the Colab dispatch claims its record
    before it prices, and a session's tenancy is admitted
    by the lease, not by open birth — the chunk fallback
    is the local hosts' rule, where admission is open
    and the birth race lives. The gate class is the
    caller's to name, exactly as share_for's is: this
    leaf guesses neither."""
    from .records_share import live_share_census

    census = live_share_census(runs_dir, session=session, exclude_run_id=exclude_run_id) if session else {"workers": 0, "tenants": 0}
    return share_for(state, cores, now_epoch=now_epoch, gate_class=gate_class, live_workers=census["workers"], known_exact=True,
                     venue_cores=cores, demand=census.get("tenants", census.get("stamped", 0) + census.get("unstamped", 0)) + 1)


# --- the process-table match (mirrored in the reap payload) ---


def _names_run_dir(proc, run_dir):
    """Whether a process names the run dir: its command line
    carries the dir, or its cwd is the dir or under it. This
    leg is what catches a descendant reparented to init —
    invisible to both the root's tree walk and its process
    group, still holding the run's files and ports."""
    cmdline = proc.get("cmdline") or ""
    if run_dir in cmdline:
        return True
    cwd = proc.get("cwd") or ""
    return cwd == run_dir or cwd.startswith(run_dir + "/")


def matching_pids(procs, root_pid, run_dir, *, pgid=None, exclude=frozenset()):
    """The pids a reap acts on, from a process table of
    pid -> {"ppid", "pgid", "cmdline", "cwd"}.

    The union of three legs: the root's descendant tree
    (the root included), the root's process-group members,
    and every process naming the run dir. The exclusions
    are absolute: pid 1 and below are never subjects, the
    caller's own chain (the payload's pid and its
    ancestors, passed as exclude) never is, and a process
    naming a DIFFERENT run dir is another job's — it enters
    only through this tree's own structural legs, never
    through the name match.
    """
    excluded = set(exclude) | {0, 1}
    matched = set()
    if root_pid is not None and root_pid in procs:
        children = {}
        for pid, proc in procs.items():
            children.setdefault(proc.get("ppid"), []).append(pid)
        stack = [root_pid]
        while stack:
            pid = stack.pop()
            if pid in matched:
                continue
            matched.add(pid)
            stack.extend(children.get(pid, []))
        group = procs[root_pid].get("pgid") if pgid is None else pgid
        if group is not None:
            for pid, proc in procs.items():
                if proc.get("pgid") == group:
                    matched.add(pid)
    elif pgid is not None:
        for pid, proc in procs.items():
            if proc.get("pgid") == pgid:
                matched.add(pid)
    for pid, proc in procs.items():
        if _names_run_dir(proc, run_dir):
            matched.add(pid)
    return sorted(matched - excluded)


def survivors(procs, root_pid, run_dir, *, pgid=None, exclude=frozenset()):
    """The pids still matching after a reap: the same match
    over the post-kill table. The root's pgid is passed from
    the pre-kill read — once the root is gone its group can
    still hold survivors, and they are found by the group
    leg or the name leg, never by a root that no longer
    exists. An empty list is the only licence to settle."""
    return matching_pids(procs, root_pid, run_dir, pgid=pgid, exclude=exclude)


# --- reap decisions ---


def _age_anchor(rec):
    # The incarnation birth, as the classifier's anchor
    # (venue_classify._first_seen_epoch): a resumed run
    # is judged — for the timeout leg here and for the
    # age stamped as evidence — from its resume stamp,
    # never the original run's cumulative start.
    for key in ("resumed_at", "first_seen_at", "started_at", "launch_at", "launch_confirmed_at"):
        value = epoch(rec.get(key))
        if value is not None:
            return value
    return None


def programme_of(caller):
    """A caller's program segment: the text before the
    first ":" (program:lane-02 -> program).
    A caller with no colon is its own program; no caller
    at all resolves to the empty segment, which no
    declaration names."""
    if not caller:
        return ""
    return str(caller).split(":", 1)[0]


def load_suspended_callers(path=None):
    """The reap-suspension declaration's program set:
    the suspended_callers rows of the untracked config
    (paths.REAP_SUSPENSIONS, seeded from the tracked
    example beside it). A missing or malformed declaration
    is no suspensions — the standing behaviour — never a
    crash of the pass that reads it: the declaration is
    deployment data, and its absence is the unsuspended
    state, not an error."""
    from pathlib import Path

    if path is None:
        try:
            import importlib.util as _ilu

            spec = _ilu.spec_from_file_location(
                "venue_paths", Path(__file__).parent.parent.parent / "paths.py"
            )
            spine = _ilu.module_from_spec(spec)
            spec.loader.exec_module(spine)
            path = spine.REAP_SUSPENSIONS
        except Exception:  # noqa: BLE001 — no spine, no suspensions
            return frozenset()
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return frozenset()
    rows = data.get("suspended_callers") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return frozenset()
    return frozenset(row for row in rows if isinstance(row, str) and row)


def reap_decisions(
    state,
    records_by_run_id,
    *,
    now_epoch,
    pidless=False,
    suspended_callers=None,
    corroboration=None,
    ungated=None,
):
    """The reap decisions one venue's state file licenses,
    and the runs it withholds, suspended and uncorroborated.

    A decision per live tree the actuator must kill: every
    job the classifier verdicts wedged, and every live tree
    past its record's timeout (the classifier verdicts a
    still-advancing tree past its timeout "advancing" by
    design — the timeout reap keys off the record, here).
    Terminal records and gone trees decide nothing. A job
    held at "unreachable" decides nothing either, on either
    leg: the actuator cannot verify a tree on a venue it
    cannot see, and no timeout accrues across a dark window.
    Each decision carries its evidence: the verdict and the
    two CPU samples the record settles with.

    A job whose caller's program stands in the reap-
    suspension set decides nothing either — on either leg —
    and is returned in the second element, named with the
    reason it would have decided, so the passes report the
    hold (a silent skip would be a reporting defect).
    suspended_callers omitted reads the standing declaration
    (load_suspended_callers); a caller passes a set only to
    decide against a declaration of its own (the suite).

    A wedged decision — and only a wedged decision; the
    timeout leg keys off the record and is unbound —
    additionally requires corroborating death evidence
    from a fresh face (venue_classify.death_evidence),
    supplied by the caller per run in `corroboration`
    ({run_id: face}). A wedged candidate whose face
    carries no death evidence — a face that reads the
    tree alive, and equally a face that was never taken
    (corroboration omitted, or the run absent from it) —
    decides nothing and is returned in the third element,
    named with how its face read, so the passes report
    the hold. A licensed wedged decision stamps the
    death evidence's name in its evidence as
    "corroboration", and the settled record's `reaped`
    block carries it.

    An evidence-face job — the record-projection leg's
    face, known by the state's or the job's evidence
    signal and its quantities named evidence_s /
    evidence_delta_s — never selects the wedged leg at
    all: the classifier no longer issues that verdict on
    the leg, and this seam does not key on the word where
    an evidence face carries it anyway (a pre-cure state
    file, a foreign writer) — a frozen evidence clock
    licenses nothing. Such a job decides only on the
    timeout leg, which keys off the record; its liveness
    for that leg is its projection standing (the session
    live and the record standing), and its decision
    evidence carries the evidence quantities under their
    own names.

    A run named in `ungated` is exempt from the gate:
    the caller settles it on evidence of its own that
    this seam cannot read (a run born on an instance the
    lease no longer stands on — its tree died with its
    birth instance, and the caller's leg verifies the
    close itself). An ungated wedged candidate decides
    with no corroboration stamp; the caller's leg owns
    its settle-or-hold verdict.

    A job with no root pid decides nothing on the local
    form — the SSH reap payload keys its match on the root.
    The Colab form's state files carry no process table, so
    their jobs stand pidless by construction; with
    pidless=True they decide on the same verdicts, and the
    in-session reap payload scopes its kill by the run's
    own directories instead of a root pid.

    Returns (decisions, suspended, uncorroborated).
    """
    decisions = []
    suspended = []
    uncorroborated = []
    if not isinstance(state, dict):
        return decisions, suspended, uncorroborated
    if suspended_callers is None:
        suspended_callers = load_suspended_callers()
    records = records_by_run_id or {}
    faces = corroboration or {}
    for job in state.get("jobs", []):
        run_id = job.get("run_id")
        if run_id is None:
            continue
        # Liveness under the names the job's own leg
        # carries: a process face's tree_alive, or a
        # projection face's standing (the session live
        # and the record standing). A job carrying
        # neither face reads not alive, as a falsy
        # tree_alive read before.
        if "tree_alive" in job:
            if not job.get("tree_alive"):
                continue
        elif not (job.get("session_live") and job.get("record_standing", True)):
            continue
        if job.get("verdict") == "unreachable":
            continue
        root_pid = job.get("root_pid")
        if root_pid is None and not pidless:
            continue
        rec = records.get(run_id) or {}
        if rec.get("state") in ("complete", "failed", "orphaned"):
            continue
        anchor = _age_anchor(rec)
        age = None if anchor is None or now_epoch is None else now_epoch - anchor
        timeout_s = rec.get("timeout_s")
        evidence_face = (
            state.get("signal") == "evidence"
            or "evidence_s" in job
            or "evidence_ticks" in job
        )
        reason = None
        if job.get("verdict") == "wedged" and not evidence_face:
            reason = "wedged"
        elif age is not None and timeout_s is not None and age > timeout_s:
            reason = "timeout"
        if reason is None:
            continue
        caller = rec.get("caller") or job.get("caller")
        if programme_of(caller) in suspended_callers:
            suspended.append(
                {"run_id": run_id, "caller": caller, "reason": reason}
            )
            continue
        death = None
        if reason == "wedged" and run_id not in (ungated or ()):
            face = faces.get(run_id)
            death = death_evidence(face)
            if death is None:
                uncorroborated.append(
                    {
                        "run_id": run_id,
                        "caller": caller,
                        "reason": reason,
                        "face": face_reading(face),
                    }
                )
                continue
        if evidence_face:
            evidence = {
                "verdict": job.get("verdict"),
                "evidence_s": job.get("evidence_s"),
                "evidence_delta_s": job.get("evidence_delta_s"),
                "age_s": None if age is None else round(age, 1),
                "timeout_s": timeout_s,
            }
        else:
            evidence = {
                "verdict": job.get("verdict"),
                "cpu_s": job.get("cpu_s"),
                "cpu_delta_s": job.get("cpu_delta_s"),
                "age_s": None if age is None else round(age, 1),
                "timeout_s": timeout_s,
            }
        if death is not None:
            evidence["corroboration"] = death
        decisions.append(
            {
                "run_id": run_id,
                "root_pid": root_pid,
                "caller": caller,
                "reason": reason,
                "evidence": evidence,
            }
        )
    return decisions, suspended, uncorroborated


def settle_action(parsed):
    """What a reap outcome licenses: ("settle", exit_code)
    only when the payload verified the table empty and an
    exit code stands (written by the reap, or already
    standing from the job's own finish); ("hold", survivors)
    otherwise — a reap that leaves a survivor, or whose
    reading never arrived, settles nothing."""
    if not parsed:
        return "hold", []
    left = parsed.get("survivors") or []
    if parsed.get("verified_gone") and not left and parsed.get("exit_code") is not None:
        return "settle", parsed["exit_code"]
    return "hold", left


def timeout_killed_fields(decision, rec, *, at):
    """The mark_terminal fields for a TIMEOUT reap settle
    (stall-cure step 5): the verdict is the reaper's, not
    the job's — a job killed past its timeout produced no
    verdict of its own, so the record carries
    verdict="TIMEOUT_KILLED" issued by the reaper, with
    the run's last progress counter attached
    (last_progress_units: the record's monotonic progress
    counter, the legacy checkpoint-units stamp its
    fallback — records.progress_units' reading, inlined
    here because this leaf loads without the records
    module in the suites' stub packages). The decision's
    evidence rides in the `reaped` block beside the
    verdict, so a reader prices the kill from the record
    alone: how long it ran, what bound it crossed, and
    how far its progress had reached when the reaper
    acted."""
    units = None
    for key in ("progress_units", "last_checkpoint_units"):
        value = (rec or {}).get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            units = value
            break
    evidence = dict(decision["evidence"])
    reaped = {
        **evidence,
        "reason": "timeout",
        "verdict": "TIMEOUT_KILLED",
        "issued_by": "reaper",
        "at": at,
        "exit_code": REAP_EXIT_CODE,
        "last_progress_units": units,
    }
    if "verdict" in evidence:
        # The classifier's verdict the timeout leg acted
        # on (an advancing tree past its bound, by design)
        # is preserved under its own name — the reaped
        # block's "verdict" is the settle's verdict.
        reaped["state_verdict"] = evidence["verdict"]
    return {
        "exit_code": REAP_EXIT_CODE,
        "verdict": "TIMEOUT_KILLED",
        "reaped": reaped,
    }
