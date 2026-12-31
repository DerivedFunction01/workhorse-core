#!/usr/bin/env python3
"""The daemonize pre-claim's placement composition: the
fire's placement face (placement.fire_face — the verdict
dispatch's placement leg composes at its claim section)
settled before the claim is written. Homed apart from
"""

import os
import sys
import time
from pathlib import Path
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
def _flag_in_parse(args, flag):
    """The value a bare value flag carries in dispatch's
    parse of the invocation: the token after its bare
    form, the last one standing, with the job's own argv
    """
    value = None
    i = 0
    while i < len(args):
        if args[i] == "--":
            break
        if args[i] == flag and i + 1 < len(args):
            value = args[i + 1]
            i += 2
        else:
            i += 1
    return value


def _server_listing(repo):
    """The server-side sessions listing as a set of names,
    read through the lease seam (lease.live_sessions over
    the funnel's colab binding) — the reconciliation face
    """
    try:
        from .foundation import colab, lease
    except ImportError:
        return None
    if lease is None or not hasattr(lease, "live_sessions"):
        return None
    try:
        sessions = lease.live_sessions(colab, repo)
    except Exception:
        return None
    if sessions is None:
        return None
    names = set()
    for entry in sessions:
        if isinstance(entry, dict):
            name = entry.get("session") or entry.get("name")
            if name:
                names.add(name)
        elif isinstance(entry, str) and entry:
            names.add(entry)
    return names


def _caller(args, repo):
    """The caller the refusal store face carries,
    resolved as dispatch resolves it for its own refusal
    face (lease.resolve_caller over the invocation's
    """
    try:
        from .foundation import lease
    except ImportError:
        return None
    if lease is None:
        return None
    return lease.resolve_caller(
        repo, flag=_flag_in_parse(args, "--caller"),
        env=env.get("VENUE_CALLER"))


def _chosen_preclaim_refusal(placement, job_name, args, *, repo, var_dir, runs_dir, venue):
    """The machinery-chosen half of the pre-claim: an
    unnamed Colab fire's placement, priced at the
    parent before the mint. The choice is composed by
    """
    if venue != "colab":
        return None
    listing = _server_listing(repo)
    try:
        choice_block = placement.choose_face(
            var_dir=var_dir, runs_dir=runs_dir,
            now_epoch=time.time(), tree=job_name, listing=listing)
    except Exception:
        return None
    chosen = choice_block.get("resolved") if isinstance(choice_block, dict) else None
    if not chosen:
        return None
    block, refusal = placement.fire_face(
        chosen, var_dir=var_dir, runs_dir=runs_dir, now_epoch=time.time(),
        listing=listing)
    if refusal is None:
        return None
    placement.record_refusal(
        block, refusal, job=job_name,
        caller=_caller(args, repo), runs_dir=runs_dir)
    return refusal


def placement_preclaim_refusal(job_name, args, *, repo, runs_dir, venue=None):
    """The pre-claim's placement refusal for one
    daemonize fire: the refusal line dispatch's
    placement leg would print, or None when the fire
    """
    try:
        from . import placement
    except ImportError:
        return None
    pin = _flag_in_parse(args, "--session")
    if pin is None:
        pin = env.get("VENUE_RUN_SESSION")
    var_dir = Path(env.get("VENUE_RUNNER_VAR", repo / "var"))
    if pin is None:
        return _chosen_preclaim_refusal(
            placement, job_name, args, repo=repo, var_dir=var_dir,
            runs_dir=runs_dir, venue=venue)
    listing = _server_listing(repo)
    block, refusal = placement.fire_face(
        pin, var_dir=var_dir, runs_dir=runs_dir, now_epoch=time.time(),
        listing=listing)
    if refusal is None:
        # The channel verdict rides the same pre-claim
        # (consolidation C7): a convicted channel on the
        # named target refuses here, by the channel's
        return placement.routecheck.channel_refusal(
            pin, var_dir=var_dir, runs_dir=runs_dir, now=time.time(),
            listing=listing)
    placement.record_refusal(
        block, refusal, job=job_name,
        caller=_caller(args, repo), runs_dir=runs_dir)
    return refusal


def channel_preclaim_refusal(venue, act="daemonize"):
    """The daemonize pre-claim's channel composition: the
    funnel's binary resolution, settled before the claim
    is written, on this module's standing form.
    """
    if venue == "local":
        return None
    from .foundation import colab_bin
    try:
        colab_bin()
    except (FileNotFoundError, ImportError) as exc:
        return (
            f"{act} refused: the Colab channel binary is "
            "unresolvable in the caller's context, so the fire "
            "would die at its first funnel call with its record "
            f"already written: {exc}"
        )
    return None


def preclaim_refusal(job_name, args, *, repo, runs_dir, venue):
    """The daemonize pre-claim's composed refusal: the
    placement face first, then the channel face — the
    first refusal standing, or None when both compose
    """
    refusal = placement_preclaim_refusal(
        job_name, args, repo=repo, runs_dir=runs_dir, venue=venue)
    if refusal is not None:
        return refusal
    return channel_preclaim_refusal(venue)
