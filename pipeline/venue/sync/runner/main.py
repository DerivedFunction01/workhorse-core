#!/usr/bin/env python3
"""Verb routing: --sweep / --poll / --wait, --stop,
--reclaim-content and plant-git-identity never pay the
launch path's costs and dispatch here; everything else
is a launch and hands off to dispatch.launch, whose
window is execute.execute.

The router's own surface parses through the unified argv
contract (pipeline/platform/argv.py): an invocation
carrying a router verb validates in full against the
declaration below — an unrecognised token is a usage
refusal (exit 2), never a fall-through to a full launch,
and two verb forms in one invocation refuse rather than
one silently winning. An invocation with no router verb
is a launch and reaches dispatch.launch untouched.
"""

import importlib.util
import json
import os
import sys
from pathlib import Path

from .claims import ManifestUnreadable, load_manifest
from .content_reclaim import reclaim_content
from .dispatch import launch
from .local_attach import WAIT_DEFAULT_MAX_S
from .foundation import JOBS, VENUE, now
from .records import TERMINAL_STATES, claim_first_save, is_shard_parent, load_run_record, mark_terminal, save_record, stamp_parent, store_failure_history, venue_fragility
from .shard_dispatch import dispatch as shard_set_dispatch
from .sweep import collect_stale_detached, orphan_sweep
from .verbs import plant_git_identity, poll_run, stop_run, wait_run
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
# The unified argv contract home, loaded by location under
# a private name (the stdlib owns the bare name `platform`),
# through the venue paths spine — the form foundation.py
# loads the same spine by.
_paths_spec = importlib.util.spec_from_file_location(
    "venue_paths", Path(__file__).parent.parent.parent / "paths.py")
_paths = importlib.util.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)
_argv_spec = importlib.util.spec_from_file_location(
    "pipeline_platform_argv", _paths.PLATFORM_ARGV)
platform_argv = importlib.util.module_from_spec(_argv_spec)
_argv_spec.loader.exec_module(platform_argv)

DECLARATION = {
    "name": "venue-run",
    "summary": "run a named job on Colab, or work a router verb",
    "flags": {
        "sweep": {"help": "reconcile run records against "
                          "live sessions"},
        "collect-stale": {"help": "collect stale detached runs"},
        "poll": {"takes_value": True,
                 "help": "reconcile one launched run"},
        "stop": {"takes_value": True,
                 "help": "stop one launched run: end its session runtime and settle its record"},
        "reason": {"takes_value": True,
                   "help": "--stop: the operator reason stamped on the stopped record"},
        "wait": {"takes_value": True,
                 "help": "read one run's local record only"},
        "max": {"takes_value": True,
                "help": "--wait bound, in seconds (default 3600)"},
        "session": {"takes_value": True,
                    "help": "plant-git-identity: the session name"},
        "repo": {"takes_value": True,
                 "help": "plant-git-identity: the repo id or path"},
        "tree": {"takes_value": True,
                 "help": "plant-git-identity: the session tree"},
        "caller": {"takes_value": True,
                   "help": "caller attribution tag"},
        "shards": {"takes_value": True,
                   "help": "shard-set dispatch: submit this job as a set of N solo runs under one parent record (fragile-venue work only; the count is the caller's pricing against the venue's failure horizon)"},
        "refire": {"takes_value": True,
                   "help": "shard-set re-fire: re-fire only the named parent record's incomplete shards"},
        "failure-history": {"help": "serve the failure-history reading for the named job's family on this venue: the record store's drops, failures, and orphanings in the recent window, with the derived history class the granularity price stands on"},
        "reclaim-content": {"takes_value": True,
                            "help": "reclaim terminal runs' content trees on the named session: census the session's runs/ trees and its top-level detached output trees, remove exactly those whose record stands terminal and names this session, and journal each outcome on its record"},
        "dry-run": {"help": "--reclaim-content: report the reclaimable set and its bytes without removing or journaling"},
    },
    "positionals": [{"name": "command"}],
}

# The tokens that make an invocation a router invocation.
# --session / --caller are also launch flags, so they never
# trigger the router parse on their own.
_ROUTER_TOKENS = ("--sweep", "--collect-stale", "--poll",
                  "--wait", "--stop", "--shards", "--refire",
                  "--failure-history", "--reclaim-content",
                  "plant-git-identity")

_VERB_FLAGS = ("sweep", "collect-stale", "poll", "wait",
               "stop", "reclaim-content")


def _shard_fail(message, code=2):
    print(f"venue-run: {message}", file=sys.stderr)
    return code


def _shard_seams() -> dict:
    """The seams the shard-set dispatch consumes on this
    (fragile) twin: the Colab jobs dir, the manifest
    loader, the record machinery, this entry's own path
    for the per-shard solo fires, and the venue kind this
    twin serves — the leaf prices the form by its
    fragility class and refuses persistent-class work."""
    return {
        "fail": _shard_fail,
        "jobs_dir": JOBS,
        "repo": VENUE,
        "bin_path": VENUE / "bin" / "venue-run",
        "load_manifest": load_manifest,
        "manifest_unreadable": ManifestUnreadable,
        "save_record": save_record,
        "claim_first_save": claim_first_save,
        "mark_terminal": mark_terminal,
        "load_run_record": load_run_record,
        "stamp_parent": stamp_parent,
        "is_shard_parent": is_shard_parent,
        "terminal_states": TERMINAL_STATES,
        "venue_kind": "colab",
        "venue_fragility": venue_fragility,
        "failure_history": lambda job, venue: store_failure_history(job=job, venue=venue),
        "now": now,
        "caller_env": env.get("VENUE_CALLER"),
    }


def _usage_refusal(message):
    print(f"venue-run: {message}", file=sys.stderr)
    print(platform_argv.help_text(DECLARATION),
          file=sys.stderr, end="")
    return platform_argv.USAGE_EXIT


def main() -> int:
    args = sys.argv[1:]
    # Verbs that never launch dispatch first: --sweep reconciles
    # records, --poll reconciles one launched run, --wait reads
    # the local record only. None of them may pay the launch
    # path's costs (mirror restore, catalog, acquire).
    core_args = list(args)
    for i, token in enumerate(args):
        if token == "--":
            core_args = args[:i]
            break
    if not set(_ROUTER_TOKENS) & set(core_args):
        return launch(args)
    try:
        parsed = platform_argv.parse(DECLARATION, core_args)
    except platform_argv.UsageError as exc:
        return _usage_refusal(str(exc))
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    flags = parsed["flags"]
    present = set(parsed["present"])
    command = parsed["positionals"]["command"]
    if "failure-history" in present:
        # A reading, served from the record store alone:
        # the job is the positional, the venue is this
        # twin's. No launch, no channel.
        if command is None:
            return _usage_refusal(
                "--failure-history names the job whose family history it serves")
        print(json.dumps(
            store_failure_history(job=command, venue="colab"),
            indent=2))
        return 0
    if "shards" in present or "refire" in present:
        # The shard-set form rides a job dispatch on this
        # twin: the job is the positional, the set size or
        # the parent is the flag's value.
        if command is None:
            return _usage_refusal(
                "--shards/--refire ride a job dispatch: name the job")
        if present & set(_VERB_FLAGS):
            return _usage_refusal(
                "--shards/--refire do not combine with a router verb")
        return shard_set_dispatch(command, flags, _shard_seams())
    verb_forms = [name for name in _VERB_FLAGS if name in present]
    if command is not None:
        verb_forms.append(command)
    if len(verb_forms) != 1 or verb_forms[0] not in (
            *_VERB_FLAGS, "plant-git-identity"):
        return _usage_refusal(
            "one router verb per invocation "
            f"({'|'.join([*_VERB_FLAGS, 'plant-git-identity'])}); "
            f"got {verb_forms}")
    if "sweep" in present:
        findings, live_ok = orphan_sweep()
        print(json.dumps({"findings": findings, "live_list_unreadable": not live_ok}, indent=2))
        return 0
    if "collect-stale" in present:
        # The reap command's collector ride passes its remaining
        # command budget through the env; a direct call keeps the
        # pass's own default budget.
        raw_budget = env.get("VENUE_COLLECT_BUDGET_S")
        budget_s = None
        if raw_budget:
            try:
                budget_s = float(raw_budget)
            except ValueError:
                budget_s = None
        summary = collect_stale_detached(budget_s=budget_s) if budget_s is not None else collect_stale_detached()
        print(json.dumps(summary, indent=2))
        return 0
    if "reclaim-content" in present:
        # The governed mid-session /content reclamation
        # leg (content_reclaim): the session is the flag's
        # value, --dry-run its report-only face. No launch,
        # no acquire — the leg works a standing session.
        return reclaim_content(
            flags["reclaim-content"], dry_run="dry-run" in present)
    if "poll" in present:
        return poll_run(flags["poll"])
    if "stop" in present:
        return stop_run(flags["stop"], reason=flags.get("reason"))
    if "wait" in present:
        # The one --wait default bound, both venue kinds
        # (local_attach.WAIT_DEFAULT_MAX_S).
        max_seconds = WAIT_DEFAULT_MAX_S
        if "max" in present:
            try:
                max_seconds = int(flags["max"])
            except ValueError:
                print("venue-run --wait: --max must be an integer number of seconds", file=sys.stderr)
                return 2
        return wait_run(flags["wait"], max_seconds)
    # plant-git-identity
    session, repo, tree = flags["session"], flags["repo"], flags["tree"]
    if not (session and repo and tree):
        return _usage_refusal(
            "plant-git-identity needs --session NAME "
            "--repo ID_OR_PATH --tree SESSION_TREE [--caller TAG]")
    return plant_git_identity(session, repo, tree, flags["caller"] or env.get("VENUE_CALLER"))
