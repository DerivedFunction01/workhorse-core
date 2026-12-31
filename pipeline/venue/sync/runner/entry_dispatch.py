#!/usr/bin/env python3
"""Venue-kind classification for the unified bin/venue-run
entry: which kind's main an invocation belongs to.
The two historical entries were record-compatible twins
over this package — a thin form (this package's main) and
"""

import json


class VenueIndeterminate(Exception):
    """The invocation's (or a record's) venue cannot be
    determined from the evidence classification reads —
    no kind token, no resolvable target, no manifest, no
    """

LOCAL_ONLY_TOKENS = (
    "--seal", "--verify-sealed", "--target",
)
COLAB_ONLY_TOKENS = (
    "--sweep", "--collect-stale", "plant-git-identity",
    "--daemonize", "--session", "--reclaim-content",
)
# Dispatch flags both kinds carry: the token declares no
# kind, so classification resolves the invocation the way
# a bare dispatch resolves — the named job (or, for
KIND_FLAG_TOKENS = ("--seed", "--union", "--envelope")
ATTACH_TOKENS = ("--poll", "--wait", "--stop")
# Shared value flags whose values the positional scan must
# not mistake for a target. (The kind-only value flag
# --session classifies by its token before the scan ever
_VALUE_FLAGS = ("--caller", "--max", "--resume", "--union", "--check-path", "--envelope", "--reason")


def _core_args(args):
    core = []
    for token in args:
        if token == "--":
            break
        core.append(token)
    return core


def _head(token):
    return token.split("=", 1)[0]


def _positionals(core):
    """The core args' positional tokens, in order: every
    token that is not a flag and not a shared value flag's
    value. The attach flags scan as booleans here — on the
    """
    out = []
    i = 0
    while i < len(core):
        token = core[i]
        if _head(token) in ATTACH_TOKENS and "=" in token:
            out.append(token.split("=", 1)[1])
            i += 1
            continue
        if token in _VALUE_FLAGS:
            i += 2
            continue
        if token.startswith("-"):
            i += 1
            continue
        out.append(token)
        i += 1
    return out


def _manifest_venue(path):
    try:
        job = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return job.get("venue") if isinstance(job, dict) else None


def _job_kind(name, seams, explicit_kind=None):
    """The kind a job name belongs to, by its manifests:
    the tree that holds it, with a declared venue deciding
    a name both trees hold. None when neither tree holds
    """
    local_manifest = seams["local_jobs"] / name / "job.json"
    colab_manifest = seams["colab_jobs"] / name / "job.json"
    local_has = local_manifest.exists()
    colab_has = colab_manifest.exists()
    if local_has and colab_has:
        if explicit_kind in ("local", "colab"):
            return explicit_kind
        if _manifest_venue(local_manifest) == "local":
            return "local"
        if _manifest_venue(colab_manifest) == "colab":
            return "colab"
        raise VenueIndeterminate(
            f"job {name!r} is planted in both adapters' manifest trees "
            "(dual-plant) with no declared venue to decide it; refusing "
            "by name instead of silently re-routing it to either kind — "
            "declare a venue on one manifest or name the kind explicitly "
            "(--session for the Colab form)")
    if local_has:
        return "local"
    if colab_has:
        return "colab"
    return None


def resolve_job(name, seams, explicit_kind=None):
    """The (kind, manifest path) a job name resolves to,
    by _job_kind's rule over the seams' trees — the same
    evidence classification routes a bare dispatch by, so
    """
    kind = _job_kind(name, seams, explicit_kind=explicit_kind)
    if kind is None:
        return None, None
    tree = seams["local_jobs"] if kind == "local" else seams["colab_jobs"]
    return kind, tree / name / "job.json"


def _record_kind(rec):
    """The kind a record's venue field decides: "local"
    or "colab", the two values a record can carry. Any
    other value — a missing field, a legacy face —
    """
    venue = rec.get("venue")
    if venue == "local":
        return "local"
    if venue == "colab":
        return "colab"
    return None


def _flag_value(core, flag):
    """The value a value flag carries in the core args:
    the token after its bare form, or after "=" in its
    equals form. None when the flag is absent or stands
    """
    for i, token in enumerate(core):
        head, sep, value = token.partition("=")
        if head != flag:
            continue
        if sep:
            return value
        return core[i + 1] if i + 1 < len(core) else None
    return None


def _resume_kind(core, seams):
    """The kind a --resume invocation belongs to. The
    verb re-drives a named run of a named job and both
    kinds carry the form, so the token declares nothing:
    """
    positionals = _positionals(core)
    if positionals:
        kind = _job_kind(positionals[0], seams)
        if kind is not None:
            return kind
    resume_id = _flag_value(core, "--resume")
    if resume_id is not None:
        rec = seams["load_run_record"](resume_id)
        if rec is not None:
            kind = _record_kind(rec)
            if kind is None:
                raise VenueIndeterminate(
                    f"run record {resume_id!r} carries no determinate venue "
                    f"(venue={rec.get('venue')!r})")
            return kind
    raise VenueIndeterminate(
        "the --resume invocation's job is in neither adapter's manifest "
        "tree and its run record resolves to nothing; its venue cannot "
        "be determined")


def _kind_flag_kind(core, seams):
    """The kind a --seed / --union invocation belongs to:
    the flags ride a job dispatch both kinds carry, so
    the named job decides by the manifest trees, exactly
    """
    positionals = _positionals(core)
    if not positionals:
        raise VenueIndeterminate(
            "the --seed/--union invocation names no job; its venue "
            "cannot be determined")
    kind = _job_kind(positionals[0], seams)
    if kind is None:
        raise VenueIndeterminate(
            f"job {positionals[0]!r} is in neither adapter's manifest "
            "tree; its venue cannot be determined")
    return kind


def _envelope_kind(core, seams):
    """The kind a --envelope invocation belongs to: the
    envelope's own name decides, by the declaration each
    tree holds — a tree holding <name>/envelope.json is
    """
    name = _flag_value(core, "--envelope")
    if name is None:
        raise VenueIndeterminate(
            "the --envelope invocation names no envelope; its venue "
            "cannot be determined")
    local_decl = (seams["local_jobs"] / name / "envelope.json").exists()
    colab_decl = (seams["colab_jobs"] / name / "envelope.json").exists()
    if local_decl and not colab_decl:
        return "local"
    if colab_decl and not local_decl:
        return "colab"
    kind = _job_kind(name, seams)
    if kind is not None:
        return kind
    if local_decl and colab_decl:
        raise VenueIndeterminate(
            f"envelope {name!r} is declared in both adapters' trees "
            "with no declared venue to decide it; its venue cannot "
            "be determined")
    raise VenueIndeterminate(
        f"envelope {name!r} is declared in neither adapter's tree; "
        "its venue cannot be determined")


def _attach_kind(target, seams):
    rec = seams["load_run_record"](target)
    if rec is not None:
        kind = _record_kind(rec)
        if kind is None:
            raise VenueIndeterminate(
                f"run record {target!r} carries no determinate venue "
                f"(venue={rec.get('venue')!r})")
        return kind
    kind = _job_kind(target, seams)
    if kind is not None:
        return kind
    # The core store's own resolution, mirrored: scan the
    # store for a record whose run id or job the target
    # names. The seams carry iter_records (the wrapper's
    iter_records = seams.get("iter_records")
    candidates = [rec for rec in iter_records()
                  if isinstance(rec, dict)] \
        if iter_records is not None else []
    for rec in candidates:
        if rec.get("run_id") == target or rec.get("job") == target:
            kind = _record_kind(rec)
            if kind is None:
                raise VenueIndeterminate(
                    f"run record {rec.get('run_id')!r} carries no determinate "
                    f"venue (venue={rec.get('venue')!r})")
            return kind
    raise VenueIndeterminate(
        f"attach target {target!r} resolves to no run record and "
        "no job manifest; its venue cannot be determined")


def classify(args, seams):
    """Route one invocation: "local" or "colab". Pure over
    the seams — no state of its own, no writes. Raises
    VenueIndeterminate when no evidence determines the
    """
    core = _core_args(list(args))
    heads = [_head(token) for token in core]
    if any(head in LOCAL_ONLY_TOKENS for head in heads):
        return "local"
    if "--session" in heads:
        # --session is honored explicitly: it is the
        # caller's own declaration of the Colab kind, and
        # it decides even a dual-plant job name (the
        return "colab"
    if any(head in COLAB_ONLY_TOKENS for head in heads):
        return "colab"
    if "--envelope" in heads:
        return _envelope_kind(core, seams)
    if any(head in KIND_FLAG_TOKENS for head in heads):
        return _kind_flag_kind(core, seams)
    positionals = _positionals(core)
    if any(head in ATTACH_TOKENS for head in heads):
        if not positionals:
            raise VenueIndeterminate(
                "the attach invocation names no target; its venue "
                "cannot be determined")
        return _attach_kind(positionals[0], seams)
    if "--resume" in heads:
        return _resume_kind(core, seams)
    if not positionals:
        option_like = next((h for h in heads if h.startswith("--")), None)
        if option_like is not None:
            # A lone option-like token is the refusal's own
            # specimen (a flag consumed as a value elsewhere
            # is the claim seam's refusal; here nothing was
            raise VenueIndeterminate(
                f"the invocation names no job and no target; its "
                f"option-like token {option_like!r} determines no venue")
        raise VenueIndeterminate(
            "the invocation names no job and no target; its venue "
            "cannot be determined")
    kind = _job_kind(positionals[0], seams)
    if kind is None:
        raise VenueIndeterminate(
            f"job {positionals[0]!r} is in neither adapter's manifest "
            "tree; its venue cannot be determined")
    return kind
