#!/usr/bin/env python3
"""The local entry's operator-surface declaration:
the DECL the unified argument parser generates help
from and refuses outside of, leafed out of
bin/venue-run and bound by the entry at load."""


# The operator surface, declared once for the unified
# argument parser (pipeline/platform/argv.py): help is
# generated from this declaration, and anything outside it
# — an unknown flag, a surplus positional, a value flag
# with no value — is a usage refusal at exit 2, never
# silently ignored or forwarded (BT5). The five modes are
# one mutually exclusive mode group; --detach and --caller
# ride the dispatch mode, --max bounds the --wait mode,
# and --union/--check-path ride it as repeatable value
# flags whose occurrences the parse collects in order for
# the union validator. Declared verdict code: 3 is the
# still-running exit the two run twins share (a --poll, or
# a bounded --wait, that finds the run still running).
DECL = {
    "name": "venue-run",
    "summary": "The local form of the unified venue-run entry: job dispatch to the local venue, over SSH. A bare job name dispatches; --poll/--wait/--stop attach to an existing run and never dispatch.",
    "flags": {
        "poll": {"help": "attach: one poll of an existing run (run id, or a job name's newest run)"},
        "wait": {"help": "attach: wait for an existing run to settle"},
        "stop": {"help": "attach: stop an existing run's venue-side execution and settle its record (run id, or a job name's newest run)"},
        "seal": {"help": "seal a job's script files in place"},
        "verify-sealed": {"help": "verify a sealed job's blobs against the register"},
        "detach": {"help": "dispatch and return at once (dispatch is detached on the venue either way)"},
        "caller": {"takes_value": True, "help": "caller tag"},
        "seed": {"help": "dispatch with a bundle seed: the job's target repo reaches the venue as a snapshot bundle built from the local registry checkout, applied in the run dir before launch (the seed's --repo/--variant ride after --)"},
        "resume": {"takes_value": True, "help": "re-drive an existing run of this job under its run id: attach to a live execution, take over a decidable-lost claim, relaunch the rest into the same run dir"},
        "target": {"takes_value": True, "help": "pin the launch to the named local target (config/lease.json venue_targets.local): an unknown or unanswering pin refuses before any record birth, never a silent substitution"},
        "union": {"takes_value": True, "repeatable": True, "help": "union dispatch constituent as BRANCH=SHA (repeatable; at least two, with at least one --check-path)"},
        "envelope": {"takes_value": True, "help": "grouped envelope dispatch: the envelope declaration's name under adapters/local/jobs"},
        "shards": {"takes_value": True, "help": "shard-set dispatch: submit this job as a set of N solo runs under one parent record — admitted on the venue's fragility class or on a fragile failure history for the job's family; a persistent venue with no such history refuses by name and fires whole"},
        "refire": {"takes_value": True, "help": "shard-set re-fire: re-fire only the named parent record's incomplete shards (missing, failed, or orphaned); complete and running shards are untouched"},
        "failure-history": {"help": "serve the failure-history reading for the named job's family on this venue: the record store's drops, failures, and orphanings in the recent window, with the derived history class the granularity price stands on"},
        "check-path": {"takes_value": True, "repeatable": True, "help": "scoped check path for a union dispatch (repeatable)"},
        "max": {"takes_value": True, "help": "--wait bound in seconds (default 3600)"},
        "reason": {"takes_value": True, "help": "--stop: the operator reason stamped on the stopped record"},
        "evidence": {"takes_value": True, "help": "the flag class and count that class a job for --seal (function only)"},
    },
    "positionals": [{"name": "target"}],
    "mode_groups": [{"name": "mode", "flags": ["poll", "wait", "seal", "verify-sealed", "stop"]}],
    "verdict_codes": {"3": "still running (--poll, or --wait at its bound); stop unconfirmed (--stop)"},
}
