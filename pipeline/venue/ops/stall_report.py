#!/usr/bin/env python3
"""The stall measure (stall-cure plan, Step 10): the
stall and repeat-failure counts read from the run
records, so supervision reads a face instead of
reconstructing counts from prose. This report reads
records only; it launches nothing and writes nothing.

Counting, over the window (records whose started_at
falls inside it), grouped per job (the record's `job`
field; a record with no job reads "unknown"):

- executed failure: a run that actually executed and
  failed — terminal state "failed" (or outcome_class
  "ran-red") with a launch stamp, whose outcome_class
  is not one of the never-ran classes. The never-ran
  classes ("launch", "dispatch-blocked", "transport")
  died before execution, carry no verdict against the
  code, and are counted apart as never-ran failures.
- success: terminal state "complete" or outcome_class
  "ran-green".
- failure streaks: per job, records in started_at
  order; an executed failure extends the streak, any
  other record settles it. A job whose longest streak
  reaches 2 is a repeat-failure candidate — the
  population the repeat-failure refusal (Step 3) acts
  on, at job granularity (the census proxy; the
  refusal itself keys on fingerprint + signature,
  which is stricter).
- verdictless timeout: a record carrying a numeric
  timeout_s, no terminal stamp (finished_at /
  terminal_event_at), a non-terminal state, and a
  deadline (started_at + timeout_s) before the window
  end — it timed out and no verdict ever landed.
- reaped: a record the reaper settled — a truthy
  `reaped` field, or a terminal event / outcome naming
  the kill ("TIMEOUT_KILLED", "timeout-killed").
- stall signals and the false-positive rate: a record
  carries a stall signal when a defensive read finds
  one — a truthy `stall_flagged` / `false_stall`
  field, a "wedged" / "stalled" entry among
  poll_unresolved_classifications, or a
  last_classification of "wedged" / "stalled". A
  signalled record that completed is a false positive;
  one that ended in an executed failure or a reap is
  a true stall. The rate is false / (false + true),
  or null when no signalled record exists — never a
  fabricated zero over an empty denominator.
- refusals / overrides / half-open probes (Step 3's
  fields, read defensively — records written before
  the refusal landed carry none and count zero): a
  truthy `repeat_refusal` field or an outcome_class
  of "repeat-refused"; a truthy `repeat_override` or
  `override_used` field; a truthy `half_open_probe`
  or `repeat_probe` field.

Every other plan metric that needs a field the
records do not yet carry (time-to-reap spans, PID
shares, lane/work ratios) is absent from this face
by design: an unmeasurable metric is named in the
plan, never estimated here.

Windows: --day YYYY-MM-DD reads that UTC calendar
day; --end ISO with --hours N (default 24) reads the
rolling window ending at that instant; no arguments
read the last 24 hours. --runs-dir reads a records
directory other than the store's own. Output is one
JSON object on stdout. The argument surface parses
through the unified argv contract
(pipeline/platform/argv.py), as in transport_report.
"""

from __future__ import annotations

import importlib.util as _ilu
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
_env_spec = _ilu.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "env.py"))
env = _ilu.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

# The paths spine (paths.py at the package root) owns
# the root derivation; bound by path — the bootstrap
# form, as in transport_report. The VENUE_RUNNER_HOME
# override re-roots the whole store, mirror-side.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

_env_home = env.get("VENUE_RUNNER_HOME")
REPO = Path(_env_home) if _env_home else _paths.REPO_RESOLVED
RUNS = REPO / "results" / "runs"

_argv_spec = _ilu.spec_from_file_location(
    "pipeline_platform_argv", _paths.PLATFORM_ARGV)
platform_argv = _ilu.module_from_spec(_argv_spec)
_argv_spec.loader.exec_module(platform_argv)

DECLARATION = {
    "name": "stall_report",
    "summary": "stall and repeat-failure counts from "
               "the run records",
    "flags": {
        "day": {"takes_value": True,
                "help": "a UTC calendar day, YYYY-MM-DD"},
        "end": {"takes_value": True,
                "help": "rolling window end (ISO); default: now"},
        "hours": {"takes_value": True, "default": 24.0,
                  "help": "rolling window length in hours "
                          "(default 24)"},
        "runs-dir": {"takes_value": True,
                     "help": "records directory other than "
                             "the store's own"},
    },
}

# Timestamp parsing rides the venue subtree's shared
# date home (the lease core foundation), never a local
# copy.
_foundation_spec = _ilu.spec_from_file_location(
    "venue_lease_foundation",
    REPO / "sync" / "lease" / "core" / "foundation.py")
foundation = _ilu.module_from_spec(_foundation_spec)
_foundation_spec.loader.exec_module(foundation)

NEVER_RAN = {"launch", "dispatch-blocked", "transport"}
NON_TERMINAL = {"starting", "polling", "claiming", "running",
                "uploading", "launched", "claimed", "executing"}
STALL_WORDS = {"wedged", "stalled"}
REFUSAL_OUTCOMES = {"repeat-refused"}
REPEAT_THRESHOLD = 2


def _epoch(ts):
    if not isinstance(ts, str):
        return None
    return foundation.epoch(ts)


def _outcome(rec) -> str:
    oc = rec.get("outcome_class")
    return oc if isinstance(oc, str) else ""


def _state(rec) -> str:
    st = rec.get("state")
    return st.lower() if isinstance(st, str) else ""


def is_executed_failure(rec) -> bool:
    """A run that executed and failed: launched, in a
    failed terminal form, and not a never-ran class."""
    if _outcome(rec) in NEVER_RAN:
        return False
    if _outcome(rec) == "ran-red":
        return bool(rec.get("launch_at"))
    return _state(rec) == "failed" and bool(rec.get("launch_at"))


def is_success(rec) -> bool:
    return _state(rec) == "complete" or _outcome(rec) == "ran-green"


def is_never_ran(rec) -> bool:
    return _outcome(rec) in NEVER_RAN


def is_reaped(rec) -> bool:
    if rec.get("reaped"):
        return True
    for field in ("terminal_event_state", "outcome_class"):
        val = rec.get(field)
        if isinstance(val, str) and val in ("TIMEOUT_KILLED",
                                           "timeout-killed"):
            return True
    return False


def has_stall_signal(rec) -> bool:
    if rec.get("stall_flagged") or rec.get("false_stall"):
        return True
    unresolved = rec.get("poll_unresolved_classifications")
    if isinstance(unresolved, (list, tuple)):
        if any(isinstance(x, str) and x.lower() in STALL_WORDS
               for x in unresolved):
            return True
    last = rec.get("last_classification")
    return isinstance(last, str) and last.lower() in STALL_WORDS


def is_verdictless_timeout(rec, end_epoch: float) -> bool:
    timeout = rec.get("timeout_s")
    if not isinstance(timeout, (int, float)):
        return False
    if rec.get("finished_at") or rec.get("terminal_event_at"):
        return False
    if _state(rec) not in NON_TERMINAL:
        return False
    started = _epoch(rec.get("started_at"))
    return started is not None and started + timeout < end_epoch


def summarize(records, start_epoch: float, end_epoch: float) -> dict:
    """The pure count: an iterable of record dicts and
    the window [start_epoch, end_epoch) over
    started_at. Per-job streaks read the job's records
    in started_at order."""
    seen = skipped_no_start = 0
    totals = {
        "runs": 0, "executed_failures": 0, "successes": 0,
        "never_ran_failures": 0, "orphaned": 0,
        "verdictless_timeouts": 0, "reaped": 0,
        "refusals": 0, "overrides": 0, "half_open_probes": 0,
        "false_positive_stalls": 0, "true_stalls": 0,
    }
    by_job: dict[str, list] = {}
    for rec in records:
        seen += 1
        started = _epoch(rec.get("started_at"))
        if started is None:
            skipped_no_start += 1
            continue
        if not (start_epoch <= started < end_epoch):
            continue
        totals["runs"] += 1
        job = rec.get("job")
        job = job if isinstance(job, str) and job else "unknown"
        by_job.setdefault(job, []).append((started, rec))
        if is_executed_failure(rec):
            totals["executed_failures"] += 1
        if is_success(rec):
            totals["successes"] += 1
        if is_never_ran(rec):
            totals["never_ran_failures"] += 1
        if _state(rec) == "orphaned":
            totals["orphaned"] += 1
        if is_verdictless_timeout(rec, end_epoch):
            totals["verdictless_timeouts"] += 1
        if is_reaped(rec):
            totals["reaped"] += 1
        if rec.get("repeat_refusal") or _outcome(rec) in REFUSAL_OUTCOMES:
            totals["refusals"] += 1
        if rec.get("repeat_override") or rec.get("override_used"):
            totals["overrides"] += 1
        if rec.get("half_open_probe") or rec.get("repeat_probe"):
            totals["half_open_probes"] += 1
        if has_stall_signal(rec):
            if is_success(rec):
                totals["false_positive_stalls"] += 1
            elif is_executed_failure(rec) or is_reaped(rec):
                totals["true_stalls"] += 1

    jobs_out: dict[str, dict] = {}
    candidates = []
    for job, entries in by_job.items():
        entries.sort(key=lambda e: e[0])
        streak = longest = failures = successes = 0
        for _, rec in entries:
            if is_executed_failure(rec):
                streak += 1
                failures += 1
                longest = max(longest, streak)
            else:
                if is_success(rec):
                    successes += 1
                streak = 0
        row = {
            "runs": len(entries),
            "executed_failures": failures,
            "successes": successes,
            "max_consecutive_failures": longest,
            "open_streak": streak,
        }
        jobs_out[job] = row
        if longest >= REPEAT_THRESHOLD:
            candidates.append({
                "job": job,
                "max_consecutive_failures": longest,
                "executed_failures": failures,
                "runs": len(entries),
            })
    candidates.sort(key=lambda c: (-c["max_consecutive_failures"],
                                   c["job"]))
    denom = totals["false_positive_stalls"] + totals["true_stalls"]
    return {
        "jobs": dict(sorted(jobs_out.items())),
        "repeat_candidates": candidates,
        "totals": totals,
        "stall_false_positive_rate": (
            round(totals["false_positive_stalls"] / denom, 4)
            if denom else None),
        "records_seen": seen,
        "records_skipped_no_start": skipped_no_start,
    }


def load_records(runs_dir: Path):
    """Every parseable record in the directory;
    unparseable files are counted, never silently
    read as runs."""
    records, unparseable = [], 0
    for path in sorted(runs_dir.glob("*.json")):
        try:
            rec = json.loads(path.read_text())
        except (OSError, ValueError):
            unparseable += 1
            continue
        if isinstance(rec, dict):
            records.append(rec)
        else:
            unparseable += 1
    return records, unparseable


def _iso(epoch_s: float) -> str:
    return foundation.iso_utc(datetime.fromtimestamp(epoch_s,
                                                     timezone.utc))


def main() -> int:
    try:
        parsed = platform_argv.parse(DECLARATION, sys.argv[1:])
    except platform_argv.UsageError as exc:
        print(str(exc), file=sys.stderr)
        print(platform_argv.help_text(DECLARATION),
              file=sys.stderr, end="")
        return platform_argv.USAGE_EXIT
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    flags = parsed["flags"]
    try:
        hours = float(flags["hours"])
    except ValueError:
        print("stall_report: --hours takes a number",
              file=sys.stderr)
        return platform_argv.USAGE_EXIT

    if flags["day"]:
        start = _epoch(f"{flags['day']}T00:00:00+00:00")
        if start is None:
            print(f"stall_report: unparseable --day {flags['day']!r}",
                  file=sys.stderr)
            return 2
        end = start + 24 * 3600
        window = {"kind": "day", "day": flags["day"]}
    else:
        end = _epoch(flags["end"]) if flags["end"] else time.time()
        if end is None:
            print(f"stall_report: unparseable --end {flags['end']!r}",
                  file=sys.stderr)
            return 2
        start = end - hours * 3600
        window = {"kind": "rolling", "hours": hours}
    window["start"] = _iso(start)
    window["end"] = _iso(end)

    runs_dir = Path(flags["runs-dir"]) if flags["runs-dir"] else RUNS
    records, unparseable = load_records(runs_dir)
    report = summarize(records, start, end)
    report["window"] = window
    report["runs_dir"] = str(runs_dir)
    report["records_unparseable"] = unparseable
    report["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
