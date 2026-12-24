#!/usr/bin/env python3
"""The local entry's mode router: the invocations that
are not a job dispatch, routed before the dispatch tail
in bin/venue-run's local main — the seal pair, the
attach pair, the envelope dispatch, the failure-history
reading, and the shard-set dispatch — plus the refusal
that keeps --target on the dispatch alone.

Each mode names its whole invocation; the router
returns the mode's exit code, or None when the
invocation is a job dispatch and the tail owns it. The
modes' compositions live in their own leaves; this leaf
holds only the routing and its refusals, over the
entry's seams (each mode's seams builder rides as a
seam, resolved from the entry's globals at call time,
so a monkeypatched binding is the one the mode reads).
"""


def route_modes(flags, target_token, seams):
    """Route a parsed local invocation to its mode.
    Returns the mode's exit code, or None for a job
    dispatch (the caller then requires a job positional
    and dispatches)."""
    fail = seams["fail"]
    if flags.get("target") is not None and (
        flags["seal"] or flags["verify-sealed"] or flags["poll"] or flags["wait"] or flags["stop"]
        or flags.get("envelope") is not None or flags.get("failure-history")
        or flags.get("shards") is not None or flags.get("refire") is not None
    ):
        return fail("--target pins a job dispatch; it does not ride an attach, seal, envelope, shard-set, or reading invocation")
    if flags["seal"]:
        if target_token is None:
            return fail("usage: venue-run --seal <job-name> --evidence \"<flag class and count>\"")
        return seams["seal_job"](target_token, flags.get("evidence"))
    if flags["verify-sealed"]:
        if target_token is None:
            return fail("usage: venue-run --verify-sealed <job-name>")
        return seams["verify_sealed"](target_token)
    if flags["poll"] or flags["wait"] or flags["stop"]:
        # The attach route lives in the runner leaf
        # (sync/runner/local_attach.py): attach, never
        # dispatch — an invocation carrying an attach flag
        # resolves to an existing run record or fails in
        # the leaf; it can never fall through to the job
        # path, whose bare job name is the only dispatch
        # spelling. --stop rides the same route: the leaf's
        # attach delegates to its stop form on the flag.
        return seams["attach"](flags, target_token, seams["attach_seams"]())
    if flags.get("envelope") is not None:
        # The envelope form names its whole dispatch; nothing rides it.
        if target_token is not None:
            return fail("--envelope names the whole dispatch; a job positional does not ride it")
        if flags["union"] or flags["check-path"]:
            return fail("--union does not ride an envelope dispatch")
        return seams["envelope_dispatch"](flags["envelope"], flags, seams["envelope_seams"]())
    if flags.get("failure-history"):
        # A reading, served from the record store alone.
        if target_token is None:
            return fail("--failure-history names the job whose family history it serves")
        return seams["failure_history"](target_token)
    if flags.get("shards") is not None or flags.get("refire") is not None:
        # The shard-set form rides a job dispatch; the leaf
        # (sync/runner/shard_dispatch.py) owns the whole
        # composition from here, including the admission
        # price: this twin's venue class is persistent, so
        # a set is admitted here only on a fragile failure
        # history for the job's family.
        if target_token is None:
            return fail("--shards/--refire ride a job dispatch: name the job")
        if flags["union"] or flags["check-path"]:
            return fail("--union does not ride a shard-set dispatch")
        return seams["shard_dispatch"](target_token, flags, seams["shard_seams"]())
    return None
