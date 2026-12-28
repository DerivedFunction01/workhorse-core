#!/usr/bin/env python3
"""Venue-kind classification for the unified bin/venue-run
entry: which kind's main an invocation belongs to.

The two historical entries were record-compatible twins
over this package — a thin form (this package's main) and
a fat form (its own main in the entry) — and venue-run is
their union: one entry whose main classifies the
invocation and hands it, untouched, to the kind's own
main, so each kind keeps its exact flag surface, defaults,
and refusal forms. Classification reads only the core args
(everything before "--": what follows is the job's own
argv on the Colab form and never classifies). A flag
token's kind is read from its head (the part before any
"="), so an equals-form flag classifies as its bare form
does.

The classification, in order:

- A local-only token (--seal, --verify-sealed, --target)
  routes local; a Colab-only token (--sweep,
  --collect-stale, plant-git-identity, --daemonize,
  --session, --reclaim-content) routes Colab. Each set
  is a form the other
  kind's parser refuses, so the token is the caller's own
  declaration of the kind.
- A shared dispatch flag (--seed, --union, --envelope)
  declares no kind either: both kinds carry the form, so
  the job decides — for --seed and --union (which ride a
  job dispatch, --check-path its rider), the named job by
  the manifest trees, as a bare dispatch resolves; for
  --envelope, the envelope's own name by the declaration
  each tree holds (a tree holding <name>/envelope.json),
  the manifest trees as its fallback. Neither evidence
  refuses venue-indeterminate, as a bare dispatch's does.
- A --resume invocation declares no kind: both kinds
  carry the re-drive form, so the verb resolves like a
  bare dispatch — the named job decides by the manifest
  trees; a job in neither tree falls back to the resumed
  record's carried venue (the run being re-driven is
  evidence of its kind even when its job has left the
  trees); neither evidence refuses venue-indeterminate.
- An attach (--poll / --wait / --stop — the shared spellings whose
  grammars differ: a value flag on the Colab form, a
  boolean flag with a positional target on the local form,
  the target token the same in both) resolves its target:
  a run record under that id decides by its venue field;
  else a job manifest in one adapter tree decides by the
  tree (a name in both trees is decided by a manifest's
  declared venue — the local smoke job declares "local"
  against the Colab tree's undeclared default); else the
  record store's own scan (the core store's resolution:
  a record whose job or run id the target names). An
  attach nothing resolves refuses venue-indeterminate:
  there is no default kind for a dead target — the
  unified attach resolves run ids and job names in the
  core store for both kinds, so a target no evidence
  resolves has no venue to route to, and the refusal
  names that rather than borrowing one kind's.
- A bare dispatch (a job name with no mode token) resolves
  by the manifest trees as above; a name in neither tree
  determines no venue, and neither does an invocation
  with no positional at all — both refuse
  venue-indeterminate (below) instead of defaulting to a
  kind whose refusal they would borrow. A record likewise
  decides only by a venue field it actually carries:
  "local" or "colab"; a record carrying neither (or
  another value) determines no venue.

Loaded by path from bin/venue-run (the entry's
_load_runner_leaf form, like local_attach): everything it
needs arrives in the seams dict — the two job trees, the
record store, and the record reader — bound from the
entry module's globals at call time, so a monkeypatched
entry global is the binding classification reads.
"""

import json
from pathlib import Path


class VenueIndeterminate(Exception):
    """The invocation's (or a record's) venue cannot be
    determined from the evidence classification reads —
    no kind token, no resolvable target, no manifest, no
    carried venue field. Routing refuses with this named
    error instead of silently defaulting to a kind: a
    default would hand the invocation to a main whose
    refusals and defaults are the wrong kind's, and the
    misroute reads as that kind's verdict. The entry
    serves it as a refusal (exit 2, "venue-indeterminate:
    <detail>")."""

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
# --envelope, the envelope's own name) decides by the
# trees each kind holds.
KIND_FLAG_TOKENS = ("--seed", "--union", "--envelope")
ATTACH_TOKENS = ("--poll", "--wait", "--stop")
# Shared value flags whose values the positional scan must
# not mistake for a target. (The kind-only value flag
# --session classifies by its token before the scan ever
# runs; --resume's value is skipped here because the
# resume route extracts it itself, in _resume_kind. The
# kind-flag value flags — --union, --check-path,
# --envelope — are skipped so a union's constituents, a
# check path, or an envelope's name is never mistaken for
# the job the scan serves.)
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
    Colab form the target is the value after --poll/--wait,
    on the local form it is the positional; in both forms
    that token is the first positional this scan serves. An
    equals-form attach flag (--poll=<id>) contributes its
    value as that positional."""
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
    it.

    A name both trees hold with no declared venue to
    decide it is a dual-plant job: it refuses by name
    (VenueIndeterminate) instead of silently re-routing
    to either kind's form — the silent re-route (the
    local form, in the booked defect; a Colab default, in
    this leaf's earlier shape) handed the invocation to a
    main whose defaults and refusals are the wrong kind's,
    whatever the caller named. An explicit kind named by
    the caller on this invocation (explicit_kind — the
    --session form's Colab declaration, passed by a
    consumer that parsed the invocation) decides a
    dual-plant name, as a declared venue does: honoring
    --session explicitly is the caller's own declaration
    of the kind, never the router's guess."""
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
    a consumer resolving a manifest ahead of dispatch (the
    daemonize pre-claim) and the entry's own routing of the
    spawned child agree by construction. (None, None) when
    neither tree holds the name; a dual-plant name with no
    declared venue and no explicit kind raises
    VenueIndeterminate, as classification does."""
    kind = _job_kind(name, seams, explicit_kind=explicit_kind)
    if kind is None:
        return None, None
    tree = seams["local_jobs"] if kind == "local" else seams["colab_jobs"]
    return kind, tree / name / "job.json"


def _record_kind(rec):
    """The kind a record's venue field decides: "local"
    or "colab", the two values a record can carry. Any
    other value — a missing field, a legacy face —
    decides nothing (None): the record's venue cannot
    be determined, and the caller refuses
    venue-indeterminate rather than defaulting."""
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
    valueless at the end."""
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
    the job decides, by the manifest trees, as a bare
    dispatch does; a job in neither tree falls back to
    the resumed record's carried venue (a record carrying
    no determinate venue refuses, as an attach's does);
    neither evidence refuses venue-indeterminate."""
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
    as a bare dispatch resolves — the token's position
    (before or after the job) is not evidence. No job, or
    a job in neither tree, refuses venue-indeterminate."""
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
    the kind whose envelope dispatch composes it. One
    tree holding it decides; both holding it falls back
    to the manifest trees' declared-venue rule over the
    name; neither holding it falls back to the manifest
    trees alone (a name whose declaration has left both
    trees still routes by any manifest evidence), and no
    evidence at all refuses venue-indeterminate."""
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
    # store's stems through the record reader for a record
    # whose run id or job the target names. Under the
    # database backend the seams carry iter_records (the
    # wrapper's iteration) and the scan reads it instead.
    iter_records = seams.get("iter_records")
    if iter_records is not None:
        candidates = [rec for rec in iter_records()
                      if isinstance(rec, dict)]
    else:
        runs = seams["runs"]
        try:
            stems = sorted(p.stem for p in Path(runs).glob("*.json"))
        except OSError:
            stems = []
        candidates = []
        for stem in stems:
            rec = seams["load_run_record"](stem)
            if rec is not None:
                candidates.append(rec)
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
    venue; the entry serves that as the refusal."""
    core = _core_args(list(args))
    heads = [_head(token) for token in core]
    if any(head in LOCAL_ONLY_TOKENS for head in heads):
        return "local"
    if "--session" in heads:
        # --session is honored explicitly: it is the
        # caller's own declaration of the Colab kind, and
        # it decides even a dual-plant job name (the
        # _job_kind explicit_kind form's classification
        # twin) — never a silent re-route by plant
        # population.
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
            # named at all): the message names the token, as
            # the option-like refusal the kinds serve does.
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
