#!/usr/bin/env python3
"""The repeatcheck CLI: the full verb surface over
the run-record store (verdict, history, grant,
revoke, expire, list), on the runner's unified argv
contract. Split from repeatcheck along the CLI seam;
repeatcheck.main delegates here.
"""

import json
import sys

from .foundation import RUNS
from .repeatcheck import (
    convictions_for,
    fingerprint_of,
    history_for,
    verdict_for,
)
from .repeatcheck_store import (
    expire_overrides,
    grant_override,
    list_overrides,
    revoke_override,
)


# --- CLI: the full verb surface over the store ---
#
# The declaration is the unified argv contract's data
# form (pipeline/platform/argv.py), loaded by location
# at main() so importing this leaf for dispatch pays
# nothing. Verbs: verdict, history, grant, revoke,
# expire, list. Every verb prints one JSON object and
# exits 0 on success, 1 on an operational refusal (no
# outstanding grant to revoke), 2 on usage.

_CLI_FLAGS = {
    "runs-dir": {"takes_value": True, "help": "the run-record store (default: the runner's own)"},
    "venue": {"takes_value": True, "help": "verdict: the candidate fire's venue"},
    "session": {"takes_value": True, "help": "verdict: the candidate fire's session"},
    "sha": {"takes_value": True, "help": "the candidate payload/tree hash the fingerprint reads"},
    "args": {"takes_value": True, "help": "the candidate's normalized argv string"},
    "reason": {"takes_value": True, "help": "grant: the override's reason (required)"},
    "fingerprint": {"takes_value": True, "help": "grant/revoke: the fingerprint the override admits"},
    "ttl-s": {"takes_value": True, "help": "grant: the override's lifetime in seconds (default: the config's override_ttl_s)"},
    "run-id": {"takes_value": True, "help": "revoke: the override record's id"},
}

CLI_DECLARATION = {
    "name": "venue-repeatcheck",
    "summary": "work the repeat-failure store: verdicts, histories, override grants",
    "flags": {},
    "verbs": {
        "verdict": {
            "flags": _CLI_FLAGS,
            "positionals": [{"name": "job", "required": True, "help": "the candidate job's name"}],
        },
        "history": {
            "flags": _CLI_FLAGS,
            "positionals": [{"name": "job", "required": True, "help": "the job whose history it serves"}],
        },
        "grant": {
            "flags": _CLI_FLAGS,
            "positionals": [{"name": "job", "required": True, "help": "the job the override admits"}],
        },
        "revoke": {
            "flags": _CLI_FLAGS,
            "positionals": [{"name": "job", "required": False, "help": "the job whose outstanding override is revoked"}],
        },
        "expire": {"flags": _CLI_FLAGS, "positionals": []},
        "list": {"flags": _CLI_FLAGS, "positionals": []},
    },
}


def _load_platform_argv():
    import importlib.util

    from .foundation import PLATFORM_ARGV

    spec = importlib.util.spec_from_file_location("pipeline_platform_argv", PLATFORM_ARGV)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _candidate_from(flags) -> dict:
    job: dict = {}
    if flags.get("sha"):
        job["payload_hash"] = flags["sha"]
    if flags.get("args"):
        job["extra_args"] = flags["args"]
    return job


def _fingerprint_from(flags, job_name, job) -> "str | None":
    if flags.get("fingerprint"):
        return flags["fingerprint"]
    if flags.get("sha") or flags.get("args"):
        return fingerprint_of(job_name, job)
    return None


def main(argv=None) -> int:
    platform_argv = _load_platform_argv()
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        parsed = platform_argv.parse(CLI_DECLARATION, args)
    except platform_argv.UsageError as exc:
        print(f"venue-repeatcheck: {exc}", file=sys.stderr)
        print(platform_argv.help_text(CLI_DECLARATION), file=sys.stderr, end="")
        return platform_argv.USAGE_EXIT
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    verb = parsed["verb"]
    flags = parsed["flags"]
    job_name = parsed["positionals"].get("job")
    runs_dir = flags.get("runs-dir") or RUNS
    if verb == "verdict":
        verdict = verdict_for(
            job_name,
            _candidate_from(flags),
            runs_dir=runs_dir,
            target_venue=flags.get("venue"),
            target_session=flags.get("session"),
        )
        print(json.dumps(verdict, indent=2))
        return 0
    if verb == "history":
        print(json.dumps(history_for(job_name, runs_dir=runs_dir), indent=2, default=str))
        return 0
    if verb == "grant":
        if not flags.get("reason"):
            print("venue-repeatcheck: grant requires --reason", file=sys.stderr)
            return platform_argv.USAGE_EXIT
        fingerprint = _fingerprint_from(flags, job_name, _candidate_from(flags))
        if fingerprint is None:
            print(
                "venue-repeatcheck: grant requires --fingerprint (or --sha/--args to derive it)",
                file=sys.stderr,
            )
            return platform_argv.USAGE_EXIT
        ttl = flags.get("ttl-s")
        rec = grant_override(
            runs_dir,
            job_name=job_name,
            fingerprint=fingerprint,
            reason=flags["reason"],
            ttl_s=float(ttl) if ttl else None,
        )
        print(json.dumps(rec, indent=2, default=str))
        return 0
    if verb == "revoke":
        rec = revoke_override(
            runs_dir,
            job_name=job_name,
            fingerprint=flags.get("fingerprint"),
            run_id=flags.get("run-id"),
        )
        if rec is None:
            print("venue-repeatcheck: no outstanding override matches", file=sys.stderr)
            return 1
        print(json.dumps(rec, indent=2, default=str))
        return 0
    if verb == "expire":
        expired = expire_overrides(runs_dir)
        print(json.dumps({"expired": [r["run_id"] for r in expired]}, indent=2))
        return 0
    if verb == "list":
        print(
            json.dumps(
                {
                    "overrides": list_overrides(runs_dir),
                    "convictions": convictions_for(runs_dir),
                },
                indent=2,
                default=str,
            )
        )
        return 0
    return platform_argv.USAGE_EXIT


if __name__ == "__main__":
    sys.exit(main())
