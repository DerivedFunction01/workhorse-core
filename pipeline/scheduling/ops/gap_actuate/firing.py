"""The gap actuate's firing family: replacement and
admission fires and the admission planner.
"""

import json
import os
import subprocess
import importlib.util as _importlib_util

from .core import (BIN_DIR, HERE, SCHED_ROOT, VENUE_RUN_TIMEOUT_S, _frozen_bound_s, _routecheck, parse_iso)


def _fire_replacement(venue_run, job, caller):
    """One re-placement fire through the runner's verb,
    unpinned and daemonized. Returns (run_id, None) on a
    claimed fire, (None, detail) on a refusal — a
    refusal mints nothing and is the caller's to record."""
    argv = [str(venue_run), job, "--caller", caller, "--daemonize"]
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True,
            timeout=VENUE_RUN_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"venue-run did not complete: {exc}"
    out = (proc.stdout or "").strip()
    payload = None
    if out:
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            for line in reversed(out.splitlines()):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
    if proc.returncode == 0 and isinstance(payload, dict) \
            and payload.get("run_id"):
        return payload["run_id"], None
    detail = out or (proc.stderr or "").strip()
    return None, detail[-500:] or f"venue-run exit {proc.returncode}"


def _fire_admission(venue_run, job, caller, run_id, directive):
    """One admission fire through the runner's
    daemonize-resume combination (held-state plan,
    Decision 3): venue-run <job> --caller <caller>
    --resume <run_id> --daemonize, the directive
    riding VENUE_RUN_HELD_EXIT (unset for admit).
    The parent verifies the record stands held and
    prints the fire's face naming the same run id —
    no run is minted, so the echo is the issued face.
    (True, None) issued; (False, detail) refused."""
    argv = [str(venue_run), job, "--caller", caller,
            "--resume", run_id, "--daemonize"]
    env = dict(os.environ)
    if directive == "admit":
        env.pop("VENUE_RUN_HELD_EXIT", None)
    else:
        env["VENUE_RUN_HELD_EXIT"] = directive
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True,
            timeout=VENUE_RUN_TIMEOUT_S, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"venue-run did not complete: {exc}"
    out = (proc.stdout or "").strip()
    payload = None
    if out:
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            payload = None
    if proc.returncode == 0 and isinstance(payload, dict) \
            and payload.get("run_id") == run_id:
        return True, None
    detail = out or (proc.stderr or "").strip()
    return False, detail[-500:] or f"venue-run exit {proc.returncode}"


# The replacement candidacy — which candidates may
# fire, and on what corroborated basis — is the
# candidacy leaf's (bin/gap_replace.py), loaded by
# path in the cluster's leaf form and re-exported
# under its standing names.
_replace_spec = _importlib_util.spec_from_file_location(
    "gap_replace", str(BIN_DIR / "gap_replace.py"))
_replace = _importlib_util.module_from_spec(_replace_spec)
_replace_spec.loader.exec_module(_replace)

plan_replacements = _replace.plan_replacements


def plan_admissions(overview, state, now, var_dir, runs_dir):
    """The held runs of this overview, each with the
    exit the driver plans for it (held-state plan,
    Decision 3), priced in the bound's own order:

    - terminal: the hold's age is at or past the
      record's own timeout_s, read from held_at — a
      hold that outlives its job's declared window
      has no window left to run in, whatever admits;
    - replace, on the target's route verdict:
      refusal-grade (STALE or UNKNOWN,
      routecheck.verdict_face over the fleet's faces)
      — it cannot be bound even drained, so an
      admission fire's pin would refuse; no wait;
    - admit: the overview's admission_open reading
      stands — the target's face admits;
    - replace, on age: the hold aged at or past the
      overview's one-cadence bound (FROZEN_EVIDENCE_S,
      loaded from its home) while the target still
      reads saturated and another session's face
      admits (routecheck.best_alternative).

    A held run meeting no condition plans nothing —
    it stands held for the next pass. Each entry
    carries its dedup reading against the leg's
    admissions state: a fire already standing for the
    same directive on the same hold instance (held_at
    and held_count unmoved since it fired) is not
    re-planned — its child is the hold's driver until
    the hold moves. The plan fires nothing itself:
    main issues the planned fires in live mode and
    writes the admissions state they stand on."""
    routecheck = _routecheck()
    frozen_bound = _frozen_bound_s()
    planned = []
    for run in overview.get("runs") or []:
        if run.get("state") != "held":
            continue
        hold = run.get("hold")
        if not isinstance(hold, dict):
            continue
        held_at = parse_iso(hold.get("held_at"))
        age = (
            int((now - held_at).total_seconds())
            if held_at is not None
            else None
        )
        try:
            timeout_s = float(run.get("timeout_s") or 18000)
        except (TypeError, ValueError):
            timeout_s = 18000.0
        target = hold.get("target")
        directive = None
        basis = None
        verdict = None
        alternative = None
        if age is not None and age >= timeout_s:
            directive, basis = "terminal", "bound-crossed"
        elif target and routecheck is not None:
            face = routecheck.verdict_face(
                target, var_dir=str(var_dir),
                runs_dir=str(runs_dir), now=now.timestamp())
            verdict = face["verdict"]
            if verdict in ("STALE", "UNKNOWN"):
                directive, basis = "replace", "target-verdict"
        if directive is None and run.get("admission_open") is True:
            directive, basis = "admit", "admission-open"
        if (
            directive is None
            and age is not None
            and frozen_bound is not None
            and age >= frozen_bound
            and run.get("admission_open") is False
            and routecheck is not None
        ):
            alternative = routecheck.best_alternative(
                var_dir=str(var_dir), runs_dir=str(runs_dir),
                skip=target, now=now.timestamp())
            if alternative is not None:
                directive, basis = "replace", "aged-saturated"
        if directive is None:
            continue
        prior = (state.get("admissions") or {}).get(run.get("run_id"))
        fire_standing = bool(
            prior
            and prior.get("directive") == directive
            and prior.get("held_at") == hold.get("held_at")
            and prior.get("held_count") == hold.get("held_count")
        )
        planned.append(
            {
                "run": run,
                "directive": directive,
                "basis": basis,
                "target": target,
                "verdict": verdict,
                "alternative": alternative,
                "held_age_s": age,
                "timeout_s": int(timeout_s),
                "fire_standing": fire_standing,
                "prior": prior,
            }
        )
    return planned


