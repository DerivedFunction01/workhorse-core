#!/usr/bin/env python3
"""The daemonize pre-claim's placement composition: the
fire's placement face (placement.fire_face — the verdict
dispatch's placement leg composes at its claim section)
settled before the claim is written. Homed apart from
claims so the claims module stays inside its line
budget, on results_preclaim's form: the composition's
seams are read at call time, and where a seam does not
stand the verdict does not bind.

The defect this cures: the daemonize parent's pre-claim
composed the manifest, shape, form, pin-resolution, and
repeat verdicts, but not the placement verdict — so a
fire whose named target verdicts refusal-grade met the
refusal in its child, standing over the record the
parent had already written, and the record stranded in
"claiming" past its deadline, unadopted and unsettled,
the refusal living only in the child's daemon log and
the refusal store (the stranded sqlproof claims: six
daemonize fires on one STALE target, each born claiming
and never adopted). Composing the face at the parent
refuses the fire named, with no record written and no
child spawned; the child's own leg remains the
fire-time read for a fire that passes, exactly as the
form verdict's pre-claim composition left the child's
own shape pass standing.

The machinery-chosen half (the run-acquire-failover
line's remaining build): a Colab fire naming no target
carries no pin for the composition above — its child
machinery-chooses (placement.choose_face) and stamps
the chosen session's face at birth with no refusal
priced, so a chosen session standing refusal-grade at
fire time (its lease window ending between the
sampler's face and the bind, its lineage rolling in
the same act — lane 02's T050621Z) was discovered over
the born record, on this same seam. The composition
extends to that form: the parent composes the choice
by the machinery's own form and prices the chosen
session through the same fire-face refusal, before
the mint.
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
    (after --) never read as runner flags. None when the
    flag is absent or stands valueless at the end. The
    pin read rides this parse verbatim, not a looser
    scan: a pin read where the child reads none would
    refuse an unnamed fire at the parent — the one error
    this gate may not make."""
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
    placement composition prices against (consolidation
    C6: a listing-absent generation composes no capacity,
    whatever the lease record or sampler face says). None
    where the seam does not stand or the listing is
    unreadable: an unread listing binds nothing, on the
    lease core's own rule, and the composition proceeds on
    the standing faces as it did before the reconciliation
    — the child's own leg remains the fire-time read."""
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
    --caller flag and $VENUE_CALLER). None where the
    lease seam does not stand — the entry then carries
    no caller, and the verdict face it exists for stands
    entire."""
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
    the machinery's own form (placement.choose_face
    over the same faces, the job's tree the child's own
    argument) — never a second, divergent choice — and
    the chosen session is priced through the same
    fire-face refusal the named form meets
    (placement.fire_face): refusal-grade refuses here,
    in the standing form (the refusal store face the
    leg writes, the leg's own line returned), with no
    record written and no child spawned. The child's
    own leg remains the fire-time read for a fire that
    passes.

    The fallback, named: where the choice cannot be
    composed at the parent — the composition itself
    fails, or it stands but chooses nothing (no
    eligible session on the load face; candidate faces
    unreadable read the same way, as no evidence) —
    the pre-claim composes no refusal and the fire
    proceeds to the child as it stood before this
    half: the pre-claim never invents a refusal. A
    fire whose kind does not stand as the Colab form
    composes no choice here either — a local fire's
    unnamed face runs no leg in its child, and an
    unstated kind decides nothing — so the parent
    never prices a choice its child would not bind."""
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
    proceeds. The pin (the invocation's --session flag,
    in dispatch's own parse, else $VENUE_RUN_SESSION —
    dispatch's precedence) is priced through
    placement.fire_face over the fleet's ground truth at
    fire time: the same face, the same var dir the leg
    reads ($VENUE_RUNNER_VAR over the repo's var), the
    same runs dir. A refusal-grade verdict (STALE or
    UNKNOWN, the leg's own set, carried on the face's
    refusal line) writes the refusal store face the leg
    writes — a refusal is not a run record, and the
    store face is the refusal's readable standing beside
    the records — and returns the line; no run record is
    written and no child is spawned on it. An OK
    verdict and a busy target (live job trees compose
    OK at the leg's read, never a refusal) return None
    and the fire proceeds untouched. The unnamed form
    prices through _chosen_preclaim_refusal on the
    Colab kind; every other unnamed fire (no leg ran in
    its child, its honest evidence, a refusal of None
    by construction) returns None untouched. Where the
    placement seam does not stand (a stub foundation
    carrying no fleet faces), the verdict does not bind
    and None returns — the child's leg remains the
    standing read."""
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
        # name, before any record is written — the
        # daemonize form does not fire past dispatch's own
        # channel read by claiming first.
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

    A Colab child's first act is a funnel call, and the
    funnel's binary resolution is the caller's own plant
    face — when the CLI plant stands absent (a wiped
    per-user tool tree is the standing specimen), the
    child dies
    at that first call with the claim already written,
    and the record freezes at its birth until an orphan
    pass settles it (the T201202Z specimen: claimed
    20:12:02Z, its daemon log a colab_bin
    FileNotFoundError at dispatch's usage read, frozen
    26 minutes). The parent resolves the binary in its
    own context before any claim: an unresolvable
    channel refuses named, with no record written — the
    same honest fire-time form as the manifest and
    placement refusals. A local fire carries no Colab
    channel and the verdict does not bind it."""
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
    clean. The single call claims.py makes, so its own
    line budget carries one composition site."""
    refusal = placement_preclaim_refusal(
        job_name, args, repo=repo, runs_dir=runs_dir, venue=venue)
    if refusal is not None:
        return refusal
    return channel_preclaim_refusal(venue)
