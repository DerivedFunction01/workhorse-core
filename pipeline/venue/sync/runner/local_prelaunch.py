#!/usr/bin/env python3
"""The local dispatch's pre-launch composition
(venue-parity census 3.3 / 1.5): the seed argv split,
the seed/branch transport conflict, and the two staging
windows that run after record birth and before the job's
launch steps — the branch drive and the seed window.

The entry (bin/venue-run) holds the dispatch's refusal
and failure forms; this leaf holds only the decisions
and the staging order, over the entry's seams, in the
local_birth leaf's shape. The branch drive
(local_transport.drive_branch) lands the runner-owned
clone in the run dir with its tip asserted; the seed
window (local_seed) ships the Colab seed path's own
construction through the local upload steps and applies
it in the run dir. Either failing is a pre-launch
failure on the record — nothing has launched, and no
fallback form exists for either.
"""


def split_seed_args(argv):
    """Split a --seed invocation's argv for the local
    parse: the seed's own args (--repo / --variant) ride
    after "--", the Colab form's grammar, but the local
    parse folds a tail into its positionals — so the tail
    is split off here and handed to the seed build
    untouched. Without --seed in the head the argv is
    returned exactly as given, the parse untouched.
    Returns (argv, seed_extra_args)."""
    argv = list(argv)
    sep = next((i for i, token in enumerate(argv) if token == "--"), None)
    head = argv[:sep] if sep is not None else argv
    if "--seed" not in head:
        return argv, []
    return head, (argv[sep + 1:] if sep is not None else [])


def transport_conflict(job_name, seed, resume_id, transport_decl):
    """A seed and a branch declaration are two transports
    for one run; the Colab drive refuses the pair
    (resolve_branch_ctx), and so does this leg. A resume
    names no seed window, so the pair cannot arise there.
    Returns the refusal text, or None."""
    if seed and resume_id is None and transport_decl is not None and transport_decl.get("kind") == "branch":
        return f"job {job_name}: branch transport: the run declares both a bundle seed (--seed) and branch transport; name one transport"
    return None


def run_prelaunch(rec, facts, seams):
    """The staging windows, in launch order: the branch
    drive first (a resumed run keeps its standing clone,
    so the drive is a fresh birth's alone), then the seed
    window (a resume names none — the Colab form builds
    none there either). Returns the first window's error
    string, or None when every window the facts name has
    staged."""
    transport_decl = facts["transport_decl"]
    if transport_decl is not None and transport_decl.get("kind") == "branch" and facts["resume_rec"] is None:
        error = seams["drive_branch"](rec, transport_decl, facts["target"], seams["make_adapter"]())
        if error is not None:
            return error
    if facts["seed"] and facts["resume_id"] is None:
        error, seed_ctx = seams["build_seed"](facts["seed_extra_args"], rec)
        if error is None:
            error = seams["stage_seed"](rec, facts["target"], seed_ctx, seams["make_adapter"]())
        if error is not None:
            return error
    return None
