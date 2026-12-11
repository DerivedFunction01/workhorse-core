"""The manifest's load-point shape contract: pure verdicts
over a loaded manifest dict, homed in a leaf module so every
fire form validates through the one home.

Two verdicts, both loud-refusal strings naming the field and
the offending entry (None when the shape is the contract's):

- manifest_shape_error: uploads and args are consumed as
  plain strings (a path to upload, an argv entry to quote);
  a mapped entry there crashed a launch mid-flight in the
  wild, so the shapes carry no tolerance semantics. (Outputs
  are the tolerated field — mapped entries normalize to
  plain local names at load; that normalizer lives with the
  pull consumers in pull.py.)
- transport_error / parse_transport: the branch-transport
  declaration — kind branch requires a repos-registry key, a
  branch name, and a full expected SHA; a missing or
  malformed field refuses at load, never mid-launch.

Placement is the contract's other half: the verdicts run at
fire time in BOTH fire forms — the attached flow in dispatch
and the daemonize parent in claims, before its claim — so a
shape-invalid manifest refuses named, with no run record
written, instead of claiming a run whose daemon child then
dies at its own load (the specimen-critic-gate specimen:
a dict-form uploads entry claimed a run that
never launched). The module imports nothing from the
package, so the standalone module loaders in the test suite
reach it without the runner's foundation.

The pre-dispatch pass (wall-clock plan, step 2) is homed
here on the same terms: preflight_error composes every
verdict a dispatch can know before any upload, lease, or
launch work — the shape verdicts above, the entry-resolved
field verdicts (script_field_error for the Colab form's
required script field; the caller's shape resolution), the
presence of the script file and every declared upload on
disk, the caller claim's registration verdict, and the
branch pin's resolution verdict. A defect refuses in
seconds, naming itself; a fire never discovers one minutes
in, holding a session. Each entry computes the verdicts
that need its own seams (the lease registry, the repos
registry) and passes them in as settled strings — the pass
itself stays a pure composition, and both dispatch entries
(venue-run included, through the package's exports) consume
the same one.
"""

import os
import posixpath
import re
import subprocess
from pathlib import Path

_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")

# --- The canonical schema (venue unification, W4) ---
# One manifest shape downstream of the loader, whichever
# tree the manifest was written for:
#
# - timeout_s is the canonical timeout key. The Colab
#   tree's `timeout` is a deprecated alias: accepted at
#   load, normalized into timeout_s, and named in a
#   load-time note on the job dict (manifest_notes). The
#   alias key itself stays as a mirror of the canonical
#   value — consumers not yet migrated read it and see
#   the same number; timeout_s governs wherever both are
#   read.
# - script/uploads entries are manifest-relative in the
#   canonical form. What an on-disk entry means before
#   normalization is declared per adapter below (the
#   resolution bases): the Colab tree writes both fields
#   venue-root-relative; the local tree writes its script
#   manifest-relative and its uploads venue-root-relative.
#   The loader converts every entry to the canonical
#   manifest-relative form and stamps manifest_dir, so a
#   consumer resolves an entry in exactly one way on both
#   venues (manifest_entry_path).
# - venue is optional on disk for both trees; the loader
#   stamps it from the tree the manifest was loaded from
#   when the manifest does not declare it.
RESOLUTION_BASES = {
    "colab": {"script": "venue-root", "uploads": "venue-root"},
    "local": {"script": "manifest", "uploads": "venue-root"},
}


def _venue_from_path(manifest_dir, venue_root) -> "str | None":
    """The venue kind a manifest's directory declares, from
    its place in the venue tree (adapters/<kind>/jobs/...),
    or None when the directory stands outside the adapter
    trees (a test's scratch manifest declares its own
    venue or none)."""
    try:
        rel = Path(manifest_dir).resolve().relative_to(Path(venue_root).resolve())
    except (ValueError, OSError):
        return None
    parts = rel.parts
    if len(parts) >= 3 and parts[0] == "adapters" and parts[2] == "jobs":
        return parts[1] if parts[1] in RESOLUTION_BASES else None
    return None


def _to_manifest_relative(entry, base, manifest_dir_rel) -> str:
    """One declared script/uploads entry in canonical
    manifest-relative form. A manifest-base entry is
    already canonical (normalized for a leading ./); a
    venue-root-base entry is re-expressed relative to the
    manifest's own directory inside the venue tree."""
    if base == "manifest":
        return posixpath.normpath(entry)
    return posixpath.relpath(entry, manifest_dir_rel or ".")


DEFAULT_TIMEOUT_S = 18000


def timeout_s_of(job) -> int:
    """The job's canonical timeout in seconds: timeout_s
    from the normalized manifest, the standing default when
    the manifest declares none. The one read every consumer
    makes — the deprecated 'timeout' alias never survives
    normalization, so no consumer reads it."""
    value = job.get("timeout_s")
    return int(value) if value is not None else DEFAULT_TIMEOUT_S


def heartbeat_of(job) -> "str | None":
    """The job's declared heartbeat file: a plain basename
    the payload rewrites in its out dir (or its run dir) on
    its own cadence to prove life through stretches where
    it produces no output and burns no CPU — a backoff
    sleep, a long quiet compute. The venue-state actuator
    reads the declaration off the run record and stats the
    file in-session before it kills a tree the classifier
    verdicted wedged: a heartbeat fresher than its window
    is life, whatever the evidence clock says. None when
    the manifest declares none (the standing form for jobs
    whose progression is their output). A declaration that
    is not a plain basename is a shape defect —
    manifest_shape_error refuses it at preflight, so this
    read never sees one in a dispatched job."""
    value = job.get("heartbeat")
    return value if isinstance(value, str) and value else None


def heartbeat_max_age_of(job) -> "int | None":
    """The declared freshness window for the job's
    heartbeat, in seconds: a heartbeat whose mtime is
    older than this at reap time no longer proves life.
    None when undeclared — the actuator's own default
    (the classifier's grace) applies."""
    value = job.get("heartbeat_max_age_s")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def normalize_manifest(job, *, manifest_dir, venue_root):
    """Normalize a freshly loaded manifest dict to the
    canonical schema above, in place; returns the dict.
    Every conversion is named in the dict's manifest_notes
    (a load-time note list, created when a conversion
    fires). Entries of the wrong shape (a mapped uploads
    entry) pass through untouched — manifest_shape_error
    owns that verdict, and the normalizer never masks it.
    A manifest whose directory stands outside the adapter
    trees and declares no venue keeps its entries as
    written: no base is declared for it, so no conversion
    is honest."""
    notes = []
    manifest_dir = Path(manifest_dir)
    venue_root = Path(venue_root)
    kind = job.get("venue") or _venue_from_path(manifest_dir, venue_root)
    if kind in RESOLUTION_BASES and not job.get("venue"):
        job["venue"] = kind
        notes.append(f"manifest venue stamped from its adapter tree: {kind}")
    if job.get("timeout_s") is None and job.get("timeout") is not None:
        job["timeout_s"] = job["timeout"]
        notes.append(
            "manifest 'timeout' is a deprecated alias of 'timeout_s'; "
            "normalized to timeout_s"
        )
    elif (
        job.get("timeout_s") is not None
        and job.get("timeout") is not None
        and job.get("timeout") != job.get("timeout_s")
    ):
        notes.append(
            "manifest declares both 'timeout' and 'timeout_s'; "
            "timeout_s is canonical and governs"
        )
    if job.get("timeout_s") is not None:
        # The canonical dict carries the timeout once, under
        # timeout_s: the deprecated alias key is dropped at
        # load (its normalization is named in the notes
        # above), so no consumer can read a stale twin —
        # every consumer reads timeout_s_of().
        job.pop("timeout", None)
    if kind in RESOLUTION_BASES:
        try:
            manifest_dir_rel = manifest_dir.resolve().relative_to(
                venue_root.resolve()
            ).as_posix()
        except (ValueError, OSError):
            manifest_dir_rel = None
        if manifest_dir_rel is not None:
            bases = RESOLUTION_BASES[kind]
            script = job.get("script")
            if isinstance(script, str) and script:
                converted = _to_manifest_relative(
                    script, bases["script"], manifest_dir_rel
                )
                if converted != script:
                    job["script"] = converted
                    notes.append(
                        f"manifest script normalized from {bases['script']} "
                        "resolution to manifest-relative"
                    )
            uploads = job.get("uploads")
            if isinstance(uploads, list):
                converted_uploads = [
                    _to_manifest_relative(e, bases["uploads"], manifest_dir_rel)
                    if isinstance(e, str)
                    else e
                    for e in uploads
                ]
                if converted_uploads != uploads:
                    job["uploads"] = converted_uploads
                    notes.append(
                        f"manifest uploads normalized from {bases['uploads']} "
                        "resolution to manifest-relative"
                    )
            job["manifest_dir"] = str(manifest_dir)
    if notes:
        job["manifest_notes"] = notes
    return job


def manifest_base(job, venue_root) -> Path:
    """The directory a loaded manifest's canonical
    script/uploads entries resolve against: the manifest's
    own directory, stamped at load; the venue root for a
    dict that never rode the loader."""
    stamped = job.get("manifest_dir") if isinstance(job, dict) else None
    return Path(stamped) if stamped else Path(venue_root)


def manifest_entry_path(job, entry, *, venue_root) -> Path:
    """One canonical manifest entry resolved to a local
    path — the one resolution downstream of the loader, on
    both venues. Canonical entries can carry .. (a Colab
    entry that named a venue-root file outside the job's
    own tree), so the join is normalized: the resolved
    path is the file the declared base named."""
    return Path(os.path.normpath(manifest_base(job, venue_root) / entry))


def _form_local_name(entry, manifest_dir, sealed):
    """One declared entry's manifest-local name when the
    file it names stands beside the manifest — by its
    basename, or (a sealed form's entry) by its blob's —
    and the entry itself when it does not."""
    name = Path(entry).name
    if not name or name == entry:
        return entry
    if (manifest_dir / name).is_file():
        return name
    if sealed and (manifest_dir / (name + ".sealed")).is_file():
        return name
    return entry


def form_local_entries(job, manifest_dir, *, sealed=False):
    """Re-base a grouped or sealed form's manifest entries
    to their manifest-local names, in place; returns the
    dict. The grouped forms (a union's job, an envelope's
    members) and the sealed form carry their payload as a
    manifest-local set: the seal register names its files
    by basename and their blobs stand beside the manifest,
    the envelope composition reads a member's script from
    beside its manifest and stages its uploads from there,
    and a union's staging treats the job's declared files
    by basename. A manifest authored for one of these
    forms names its files beside the manifest, which the
    loader's venue-root base for the Colab tree
    re-expresses as a path back out of the job's own
    directory — so an entry whose basename stands beside
    the manifest (or, for a sealed job, whose blob stands
    there) is that manifest-local file, and the entry
    re-bases to the canonical manifest-relative name, its
    basename, so every downstream consumer — the presence
    pass, the staging seam, the launch window — resolves
    it in the one way. An entry naming no beside-manifest
    file keeps its canonical form: a venue-root file a
    grouped job declares stays the venue-root file it
    names. The plain launch form never re-bases: its
    entries keep the loader's resolution exactly."""
    manifest_dir = Path(manifest_dir)
    script = job.get("script")
    if isinstance(script, str) and script:
        job["script"] = _form_local_name(script, manifest_dir, sealed)
    uploads = job.get("uploads")
    if isinstance(uploads, list):
        job["uploads"] = [
            _form_local_name(entry, manifest_dir, sealed)
            if isinstance(entry, str)
            else entry
            for entry in uploads
        ]
    return job


_SEALED_MOD = None
_PATHS_MOD = None


def _paths_module():
    """paths.py at the package root (the paths spine),
    loaded by path from this module's own location — the
    bootstrap form, foundation's own: this module imports
    nothing from the package, so the spine is reached by
    path and its values are taken from there."""
    global _PATHS_MOD
    if _PATHS_MOD is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "venue_paths", Path(__file__).parent.parent.parent / "paths.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _PATHS_MOD = module
    return _PATHS_MOD


def sealed_module():
    """sync/sealed.py (the sealed register), loaded by path
    at the paths spine's SEALED value: the register's
    machinery stands outside the runner package, and a stub
    foundation (the dispatch tests') carries no sealed
    attribute to resolve against. The one loader every
    dispatch form resolves the register through — the
    attached pass, the envelope seams, and the daemonize
    pre-claim in claims. Cached — the register file itself
    is re-read per call through the module's own loader."""
    global _SEALED_MOD
    if _SEALED_MOD is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("venue_sealed", _paths_module().SEALED)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _SEALED_MOD = module
    return _SEALED_MOD


def seal_entry_for(job_name, venue_root):
    """The job's entry in the sealed register, or None when
    the job does not stand sealed: the one computation
    every dispatch form settles before its presence pass —
    a register hit makes the launch a sealed form (its
    entries re-base through form_local_entries, its script
    presence reads the blob, and the register's files are
    exempted from the declared-files check)."""
    mod = sealed_module()
    return mod.entry_for(mod.load_register(venue_root), job_name)


def staged_uploads(job, *, manifest_dir, venue_root, reserved=(), sealed_bytes=None):
    """The local staging form of a manifest's uploads:
    ([(basename, bytes)], None) in declared order, or
    (None, error). The refusal's object is the RESOLVED
    source, not the declared string: canonical entries are
    manifest-relative and may carry .. back toward the
    venue root (a venue-root-declared upload normalizes to
    exactly that form), so a .. part is the canonical
    shape, not an escape. What refuses: a non-string or
    absolute entry, an empty or already-claimed basename
    (the script's name rides in `reserved`), and a
    resolution that lands outside the venue root — the one
    escape the staging seam exists to bar.

    A sealed job's uploads resolve from their blobs, never
    from plaintext: the caller opens every register file's
    blob in memory, hash-checks it against the register
    (the script path's own rule), and passes the opened
    bytes as `sealed_bytes` ({basename: bytes}). An entry
    whose plaintext stands is read from disk as usual —
    the dispatch entry's sealed-plaintext ban refuses that
    state for a sealed job before this seam runs. An entry
    with neither a file on disk nor opened blob bytes is
    a staging refusal here, never a raised absence."""
    uploads = []
    seen = set(reserved)
    for rel in job.get("uploads") or []:
        error = (
            f"upload {rel!r} does not stage under a fresh basename "
            "inside the venue root"
        )
        if not isinstance(rel, str) or Path(rel).is_absolute():
            return None, error
        name = Path(rel).name
        src = Path(os.path.normpath(Path(manifest_dir) / rel))
        try:
            inside = src.resolve().is_relative_to(Path(venue_root).resolve())
        except (ValueError, OSError):
            inside = False
        if not name or name in seen or not inside:
            return None, error
        seen.add(name)
        if src.is_file():
            uploads.append((name, src.read_bytes()))
        elif sealed_bytes is not None and name in sealed_bytes:
            uploads.append((name, sealed_bytes[name]))
        else:
            return None, error
    return uploads, None


def manifest_shape_error(job) -> "str | None":
    """A loud-refusal verdict for the manifest fields that have
    no tolerance semantics: uploads and args are consumed as
    plain strings (a path to upload, an argv entry to quote),
    and a mapped entry there crashed a launch mid-flight in
    the wild (dict-shaped uploads). Returns an
    error naming the field and the offending entry, or None
    when the shapes are the contract's."""
    for field in ("uploads", "args"):
        entries = job.get(field)
        if entries is None:
            continue
        if not isinstance(entries, list):
            return f"manifest {field} must be a list of strings, got {type(entries).__name__}"
        for entry in entries:
            if not isinstance(entry, str):
                return f"manifest {field} entry is not a string: {entry!r}"
    heartbeat = job.get("heartbeat")
    if heartbeat is not None:
        if not isinstance(heartbeat, str) or not heartbeat:
            return f"manifest heartbeat must be a non-empty string basename, got {heartbeat!r}"
        if "/" in heartbeat or heartbeat in (".", ".."):
            return f"manifest heartbeat must be a plain basename, got {heartbeat!r}"
    max_age = job.get("heartbeat_max_age_s")
    if max_age is not None and (
        isinstance(max_age, bool) or not isinstance(max_age, int) or max_age <= 0
    ):
        return f"manifest heartbeat_max_age_s must be a positive int, got {max_age!r}"
    surrogate = job.get("surrogate")
    if surrogate is not None:
        if not isinstance(surrogate, dict) or set(surrogate) != {"credential"}:
            return (
                "manifest surrogate must be an object with exactly one key, "
                f"'credential', got {surrogate!r}"
            )
        if surrogate["credential"] not in SURROGATE_CREDENTIALS:
            return (
                f"manifest surrogate credential {surrogate['credential']!r} is not "
                "one the runner bridges (allowlist: "
                + ", ".join(sorted(SURROGATE_CREDENTIALS))
                + ") — a credential joins the bridge by a runner change, not by declaration"
            )
    return None


# The credential keys the surrogate bridge (sync/runner/
# surrogate_bridge.py) may carry into a local job: the
# manifest names a generic key, the runner bridges only
# what this allowlist holds, and the key resolves to the
# credential's registered wire name through the untracked
# deployment config (config/surrogate-credentials.json)
# at the bridge seam — tracked code never names a
# provider. The surrogate itself is host-bound by the
# credential's registration (the driver's own
# allowed_hosts check enforces it in-process). A new key
# joins here, by a runner change, with its registration
# as the evidence.
SURROGATE_CREDENTIALS = frozenset({"llm-provider"})


def transport_error(job) -> "str | None":
    """A loud-refusal verdict for the manifest's transport
    declaration (branch transport plan): the
    manifest declares the tree's form and the runner holds
    the preference — a committed, pushed tree names
    transport {kind: branch, repo, branch, sha}; an
    uncommitted tree names no transport and takes the
    snapshot-bundle path. Two kinds are declared: branch
    (a repos-registry key, a branch name, and a full
    expected SHA) and ssh-tree (the local leg's standing
    upload form, named explicitly — the files beside the
    manifest ship over SSH, no tree moves). A missing or
    malformed field refuses here, at load, naming the
    field — never mid-launch. Returns an error string, or
    None when the declaration is the contract's (or absent)."""
    declared = job.get("transport")
    if declared is None:
        return None
    if not isinstance(declared, dict):
        return f"manifest transport must be an object, got {type(declared).__name__}"
    kind = declared.get("kind")
    if kind is None:
        return "manifest transport is missing its kind field"
    if kind == "ssh-tree":
        return None
    if kind != "branch":
        return f"manifest transport kind {kind!r} is not a declared transport (only 'branch' and 'ssh-tree' are)"
    for field in ("repo", "branch", "sha"):
        value = declared.get(field)
        if value is None:
            return f"manifest transport (kind branch) is missing its {field} field"
        if not isinstance(value, str) or not value:
            return f"manifest transport {field} must be a non-empty string, got {value!r}"
    if not _FULL_SHA.match(declared["sha"]):
        return f"manifest transport sha must be a full 40-hex commit SHA, got {declared['sha']!r}"
    return None


def script_field_error(job) -> "str | None":
    """A loud-refusal verdict for the Colab form's required
    script field: the launch window consumes job["script"]
    as a repo-relative path, so a manifest without the field
    (or with a non-string one) is a defect of the manifest
    itself — refused at load, not discovered as a KeyError
    inside the launch window after the lease is held. The
    local form defaults its script name and checks the
    field's type at its own entry; this verdict is the
    Colab form's, where no default exists."""
    script = job.get("script")
    if script is None:
        return "manifest is missing its script field"
    if not isinstance(script, str) or not script:
        return f"manifest script must be a non-empty string, got {script!r}"
    return None


def presence_error(job, *, script_path=None, uploads_base=None, sealed_files=()) -> "str | None":
    """A loud-refusal verdict for the files the manifest
    declares: the script file and every declared upload must
    stand on disk at dispatch. Each entry names its own
    bases — the Colab form resolves both against the repo
    root; the local form resolves the script beside the
    manifest (or its sealed blob) and its uploads against
    the venue root. An absent declared file is a manifest
    defect: the fire refuses here rather than failing the
    run inside the launch window, holding a session, over a
    file that was never going to arrive.

    A sealed job's upload stands as its blob: when the
    plaintext is absent, an entry whose basename the seal
    register carries (`sealed_files`) is present when the
    <entry>.sealed blob stands at the resolved path. The
    blob's hash is verified where it is opened (the staging
    seam), not here — presence stays an existence verdict,
    as it is for plaintext.

    A leg the payload declaration names a clone source
    for (payload_clone's form) is present at its source,
    not on this machine: the declaration's shape is
    payload_error's verdict in the composed pass, and the
    launch drive proves the source on-session, so presence
    here reads only the declaration's keys, never its
    shape."""
    if script_path is not None and not script_path.is_file():
        return f"manifest script not found at {script_path}"
    if uploads_base is not None:
        payload_decl = job.get("payload")
        clone_named = set(payload_decl) if isinstance(payload_decl, dict) else set()
        for rel in job.get("uploads") or []:
            if isinstance(rel, str) and Path(rel).name in clone_named:
                continue
            target = uploads_base / rel
            if target.is_file():
                continue
            if (
                Path(rel).name in sealed_files
                and Path(str(target) + ".sealed").is_file()
            ):
                continue
            return f"manifest upload {rel} not found at {target}"
    return None


def pin_resolution_error(transport, *, repo, repo_registry) -> "str | None":
    """Resolve a branch declaration's pin against the source
    repo, as a pre-dispatch verdict (wall-clock plan,
    step 2): the registry key resolves, the entry's local
    checkout stands, and the declared SHA names a commit in
    it. The launch window's own assertion (prepare_branch)
    proves the fetched tip on the session; this leg proves
    the pin is real before any session work is spent on it —
    a pin naming a commit the source repo does not hold is a
    manifest defect, refused in seconds at dispatch rather
    than discovered at the clone, minutes in. The registry
    module arrives injected (the caller's foundation seam),
    so this module keeps importing nothing from the package.
    Returns an error string, or None when the pin resolves
    (or no transport is declared)."""
    if transport is None:
        return None
    try:
        registry = repo_registry.load_local_registry(repo)
        _repo_id, entry = repo_registry.get_entry(registry, transport["repo"])
    except ValueError as exc:
        return f"branch transport: {exc}"
    checkout = Path(os.path.expanduser(entry["local_path"]))
    if not checkout.is_dir():
        return f"branch transport: the source repo checkout for {transport['repo']!r} does not stand at {checkout} — the pin cannot be resolved"
    try:
        probe = subprocess.run(
            ["git", "-C", str(checkout), "cat-file", "-e", f"{transport['sha']}^{{commit}}"],
            capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"branch transport: the pin probe against the source repo at {checkout} could not run ({type(exc).__name__})"
    if probe.returncode != 0:
        return f"branch transport: pinned sha {transport['sha']} does not resolve to a commit in the source repo at {checkout}"
    return None


def preflight_error(job, *, script_path=None, uploads_base=None, claim_error=None, shape_error=None, pin_error=None, payload_error=None, results_error=None, form_error=None, sealed_files=()) -> "str | None":
    """The one pre-dispatch validation pass: every verdict a
    dispatch can know before any upload, lease, or launch
    work, composed in the order the fire would meet them —
    the manifest's field shapes, its transport declaration,
    the entry-resolved field verdicts (shape_error: the
    script field, the shape resolution), the declared files'
    presence, the caller claim's registration, the
    branch pin's resolution, the job-form contract's
    verdict (form_error, from form_error above — the
    stall-cure plan's manifest v1: footprint, progress
    contract, and declared timeout, with the ratchet
    exemption), the payload declaration's
    verdict (payload_error, from payload_clone's fire-time
    pass), and the results-branch verdict
    (results_error, from results_form's fire-time pass, the
    same settled-string discipline). Returns the first refusal, or
    None when the manifest is dispatchable. Verdicts that
    need an entry's own seams arrive as settled strings
    (claim_error from the lease core's caller registry,
    pin_error from pin_resolution_error above), so the
    composition is one home consumed by both dispatch
    entries and both Colab fire forms."""
    return (
        manifest_shape_error(job)
        or transport_error(job)
        or shape_error
        or form_error
        or presence_error(job, script_path=script_path, uploads_base=uploads_base, sealed_files=sealed_files)
        or claim_error
        or pin_error
        or payload_error
        or results_error
    )


def parse_transport(job) -> "dict | None":
    """The manifest's branch-transport declaration as a plain
    dict, or None when the job names no transport (the bundle
    path) or the declaration is incomplete — a branch
    declaration missing a field, or carrying a non-string
    one, parses to None here, and transport_error names the
    defect in the composed pass. The parse never raises on
    the declaration's shape: the dispatch entries compute
    the pin verdict through this function while composing
    the pass, before transport_error's own verdict lands,
    so an incomplete declaration must reach that verdict as
    data, not die here as a KeyError."""
    declared = job.get("transport")
    if not isinstance(declared, dict) or declared.get("kind") != "branch":
        return None
    fields = {name: declared.get(name) for name in ("repo", "branch", "sha")}
    if any(not isinstance(value, str) or not value for value in fields.values()):
        return None
    return {"kind": "branch", **fields}


def parse_local_transport(job) -> "dict | None":
    """The local leg's transport declaration, in the Colab
    declaration's shapes: the branch form parse_transport
    reads, or {"kind": "ssh-tree"} when the manifest names
    the standing upload form explicitly. None when the job
    names no transport — the local leg's undeclared default
    is that same ssh-tree form, taken without a declaration
    (the birth stamp names the form used either way). An
    incomplete branch declaration parses to None here, as
    parse_transport's does, and transport_error names the
    defect in the composed pass."""
    transport = parse_transport(job)
    if transport is not None:
        return transport
    declared = job.get("transport")
    if isinstance(declared, dict) and declared.get("kind") == "ssh-tree":
        return {"kind": "ssh-tree"}
    return None
