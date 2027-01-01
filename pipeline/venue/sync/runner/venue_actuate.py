"""Venue-state actuators: the decisions and payloads that act
on the classification (venue-state mechanism, step 4).
The classifier (sync/runner/venue_classify.py) verdicts; this
leaf turns verdicts into the mechanism's three acts:
"""

import importlib.util as _tunables_ilu
import json
import os
import sys

from .foundation import env, epoch

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
from .venue_classify import death_evidence, face_reading
from .reap_payload import (
    REAP_EXIT_CODE,
    build_reap_command,
    parse_reap_output,
)

# A state file older than this is not evidence: the sampler
# writes every 120 s, so three missed cycles mean the
# surface is dark, and a dark surface refuses nothing and
def state_fresh_s() -> int:
    return tunables.value("venue_actuate_state_fresh_s")


def load_state(var_dir, venue):
    """One venue's state dict, or None. The face is
    derived at read time from the sample store
    (venue_classify.derive_state) whenever the store"""
    try:
        from .venue_classify import derive_state

        derived = derive_state(var_dir, venue)
    except Exception:  # noqa: BLE001 — derivation never blinds a measure
        derived = None
    if derived is not None:
        return derived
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


def saturation_refusal(state, *, now_epoch, max_age_s=None):
    """The preflight refusal for a dispatch to a saturated
    venue, or None. Only a fresh "saturated" verdict
    refuses, and the refusal names the state and the table
    """
    if max_age_s is None:
        max_age_s = tunables.value("venue_actuate_state_fresh_s")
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

# The contention floor: the minimum parallel width a
# contended birth is granted when the counted demand
# can carry it (the division's floor of one made a
MIN_SHARE_FLOOR = 4


def _min_share_floor() -> int:
    try:
        return max(1, int(env.get("VENUE_SHARE_MIN_FLOOR", "")))
    except ValueError:
        return MIN_SHARE_FLOOR


def _chunk_for(workers: int) -> int:
    """The conservative chunk a not-exactly-known share
    falls to: the largest ladder chunk (SHARE_CHUNKS) at
    or below the computed share, capped at the ladder's
    """
    for chunk in reversed(SHARE_CHUNKS):
        if workers >= chunk:
            return chunk
    return workers


def share_for(state, cores, *, now_epoch, max_age_s=None, gate_class=False, live_workers=0, known_exact=False, venue_cores=None, demand=None, min_floor=None):
    """The parallelism share a dispatch stamps for one job.
    With a fresh state file carrying the table's occupancy,
    the share is the declared cores scaled by the free pid
    """
    if max_age_s is None:
        max_age_s = tunables.value("venue_actuate_state_fresh_s")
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
        # The contention floor (see MIN_SHARE_FLOOR):
        # the grant times the counted demand stays
        # within the venue's cores, else the division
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
    """
    from .records_share import live_share_census

    census = live_share_census(runs_dir, session=session, exclude_run_id=exclude_run_id) if session else {"workers": 0, "tenants": 0}
    return share_for(state, cores, now_epoch=now_epoch, gate_class=gate_class, live_workers=census["workers"], known_exact=True,
                     venue_cores=cores, demand=census.get("tenants", census.get("stamped", 0) + census.get("unstamped", 0)) + 1)


# --- the process-table match (mirrored in the reap payload) ---


def _names_run_dir(proc, run_dir):
    """Whether a process names the run dir: its command line
    carries the dir, or its cwd is the dir or under it. This
    leg is what catches a descendant reparented to init —
    """
    cmdline = proc.get("cmdline") or ""
    if run_dir in cmdline:
        return True
    cwd = proc.get("cwd") or ""
    return cwd == run_dir or cwd.startswith(run_dir + "/")


def matching_pids(procs, root_pid, run_dir, *, pgid=None, exclude=frozenset()):
    """The pids a reap acts on, from a process table of
    pid -> {"ppid", "pgid", "cmdline", "cwd"}.
    The union of three legs: the root's descendant tree
    """
    excluded = set(exclude) | {0, 1}
    matched = set()
    # One pass over the table collects all three legs:
    # the children map (walked below, over the map), the
    # group members, and the name matches.
    root_stands = root_pid is not None and root_pid in procs
    group = pgid if pgid is not None else (
        procs[root_pid].get("pgid") if root_stands else None)
    children = {}
    for pid, proc in procs.items():
        children.setdefault(proc.get("ppid"), []).append(pid)
        if group is not None and proc.get("pgid") == group:
            matched.add(pid)
        if _names_run_dir(proc, run_dir):
            matched.add(pid)
    if root_stands:
        walked = set()
        stack = [root_pid]
        while stack:
            pid = stack.pop()
            if pid in walked:
                continue
            walked.add(pid)
            matched.add(pid)
            stack.extend(children.get(pid, []))
    return sorted(matched - excluded)


def survivors(procs, root_pid, run_dir, *, pgid=None, exclude=frozenset()):
    """The pids still matching after a reap: the same match
    over the post-kill table. The root's pgid is passed from
    the pre-kill read — once the root is gone its group can
    """
    return matching_pids(procs, root_pid, run_dir, pgid=pgid, exclude=exclude)


# --- reap decisions ---


def _age_anchor(rec):
    # The incarnation birth, as the classifier's anchor
    # (venue_classify._first_seen_epoch): a resumed run
    # is judged — for the timeout leg here and for the
    for key in ("resumed_at", "first_seen_at", "started_at", "launch_at", "launch_confirmed_at"):
        value = epoch(rec.get(key))
        if value is not None:
            return value
    return None


def programme_of(caller):
    """A caller's program segment: the text before the
    first ":" (program:lane-02 -> program).
    A caller with no colon is its own program; no caller
    """
    if not caller:
        return ""
    return str(caller).split(":", 1)[0]


def load_suspended_callers(path=None):
    """The reap-suspension declaration's program set:
    the suspended_callers rows of the untracked config
    (paths.REAP_SUSPENSIONS, seeded from the tracked
    """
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
    """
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
    """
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
        reaped["state_verdict"] = evidence["verdict"]
    return {
        "exit_code": REAP_EXIT_CODE,
        "verdict": "TIMEOUT_KILLED",
        "reaped": reaped,
    }
