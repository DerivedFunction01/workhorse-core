"""The manifest's load-point shape contract: pure verdicts
over a loaded manifest dict, homed in a leaf module so every
fire form validates through the one home.
Two verdicts, both loud-refusal strings naming the field and
"""

import json
import os
import posixpath
import re
import subprocess
from pathlib import Path

_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")

# --- The canonical schema (venue unification, W4) ---
# One manifest shape downstream of the loader, whichever
# tree the manifest was written for:
RESOLUTION_BASES = {
    "colab": {"script": "venue-root", "uploads": "venue-root"},
    "local": {"script": "manifest", "uploads": "venue-root"},
}


def _venue_from_path(manifest_dir, venue_root) -> "str | None":
    """The venue kind a manifest's directory declares, from
    its place in the venue tree (adapters/<kind>/jobs/...),
    or None when the directory stands outside the adapter
    """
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
    manifest-relative form: a manifest-base entry is
    already canonical; a venue-root-base entry is
    """
    if base == "manifest":
        return posixpath.normpath(entry)
    return posixpath.relpath(entry, manifest_dir_rel or ".")


import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def timeout_s_of(job) -> int:
    """The job's canonical timeout in seconds: timeout_s
    from the normalized manifest, the standing default when
    the manifest declares none. The one read every consumer
    """
    value = job.get("timeout_s")
    return int(value) if value is not None else tunables.value("manifest_default_timeout_s")


def heartbeat_of(job) -> "str | None":
    """The job's declared heartbeat file: a plain basename
    the payload rewrites in its out dir (or its run dir) on
    its own cadence to prove life through stretches where
    """
    value = job.get("heartbeat")
    return value if isinstance(value, str) and value else None


def heartbeat_max_age_of(job) -> "int | None":
    """The declared freshness window for the job's
    heartbeat, in seconds: a heartbeat whose mtime is
    older than this at reap time no longer proves life.
    """
    value = job.get("heartbeat_max_age_s")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def normalize_manifest(job, *, manifest_dir, venue_root):
    """Normalize a freshly loaded manifest dict to the
    canonical schema above, in place; returns the dict.
    Every conversion is named in the dict's manifest_notes
    """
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
    """
    stamped = job.get("manifest_dir") if isinstance(job, dict) else None
    return Path(stamped) if stamped else Path(venue_root)


def manifest_entry_path(job, entry, *, venue_root) -> Path:
    """One canonical manifest entry resolved to a local
    path — the one resolution downstream of the loader, on
    both venues. Canonical entries can carry .. (a Colab
    """
    return Path(os.path.normpath(manifest_base(job, venue_root) / entry))


def _form_local_name(entry, manifest_dir, sealed):
    """One declared entry's manifest-local name when the
    file it names stands beside the manifest — by its
    basename, or (a sealed form's entry) by its blob's —
    """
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
    """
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
    """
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
    """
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
    """
    mod = sealed_module()
    return mod.entry_for(mod.load_register(venue_root), job_name)


def staged_uploads(job, *, manifest_dir, venue_root, reserved=(), sealed_bytes=None):
    """The local staging form of a manifest's uploads:
    ([(basename, bytes)], None) in declared order, or
    (None, error). The refusal's object is the RESOLVED
    """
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
    """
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
SURROGATE_CREDENTIALS = frozenset({"llm-provider"})


def transport_error(job) -> "str | None":
    """A loud-refusal verdict for the manifest's transport
    declaration (branch transport plan): the
    manifest declares the tree's form and the runner holds
    """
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
    if kind == "bundle":
        # The channel form is a declared exception
        # (venue-refresh Step 1): it stands only with its
        # stated reason; a committed tree takes branch.
        reason = declared.get("reason")
        if not isinstance(reason, str) or not reason:
            return "manifest transport kind 'bundle' is a declared exception and requires its reason field — a stated reason, or the run takes the branch default for a committed tree"
        return None
    if kind != "branch":
        return f"manifest transport kind {kind!r} is not a declared transport (only 'branch', 'bundle' with a stated reason, and 'ssh-tree' are)"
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
    as a repo-relative path, so a manifest without it (or
    """
    script = job.get("script")
    if script is None:
        return "manifest is missing its script field"
    if not isinstance(script, str) or not script:
        return f"manifest script must be a non-empty string, got {script!r}"
    return None


def local_script_field_error(job) -> "str | None":
    """The local form's script-field verdict, in the local
    entry's own terms: the entry defaults the script name
    (run.sh) when the field is absent or empty, so only a
    """
    if "script" in job and not isinstance(job.get("script"), str):
        return f"manifest script must be a string, got {job.get('script')!r}"
    return None


def script_verdict_for(job) -> "str | None":
    """The script-field verdict for the manifest's own
    form. A surface validating both forms (the daemonize
    parent's pre-claim) prices this one verdict — applying
    """
    if job.get("venue") == "local":
        return local_script_field_error(job)
    return script_field_error(job)


def presence_error(job, *, script_path=None, uploads_base=None, sealed_files=()) -> "str | None":
    """A loud-refusal verdict for the files the manifest
    declares: the script file and every declared upload must
    stand on disk at dispatch. Each entry names its own
    """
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
    """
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


def catalog_for_repo(repo) -> dict:
    """The catalog as it stands in the one file:
    config/lease.json read directly - the formation leg
    needs only its venue_shapes, verbatim."""
    try:
        parsed = json.loads((Path(repo) / "config" / "lease.json").read_text())
    except (OSError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def catalog_shape_error(job, cfg) -> "str | None":
    """The manifest's shape against the one catalog:
    config/lease.json's venue_shapes is the single source
    for shape ids - a manifest naming a shape outside its
    venue kind's catalog refuses here, at formation, with
    the catalog's real ids named. A kind with no catalog
    in the config (the Colab space is the CLI's, dynamic)
    is not bound by this leg."""
    venue = job.get("venue") or "colab"
    shapes = ((cfg or {}).get("venue_shapes") or {}).get(venue)
    if not shapes:
        return None
    ids = [s.get("id") for s in shapes if isinstance(s, dict) and s.get("id")]
    shape = job.get("shape")
    if shape not in ids:
        return (f"manifest shape {shape!r} is not in the {venue} catalog - "
                f"config/lease.json venue_shapes.{venue} carries exactly: "
                f"{', '.join(ids)} (names live in that one file)")
    return None


def preflight_error(job, *, script_path=None, uploads_base=None, claim_error=None, shape_error=None, pin_error=None, payload_error=None, results_error=None, form_error=None, catalog_error=None, sealed_files=()) -> "str | None":
    """The one pre-dispatch validation pass: every verdict a
    dispatch can know before any upload, lease, or launch
    work, composed in the order the fire would meet them —
    """
    return (
        manifest_shape_error(job)
        or transport_error(job)
        or catalog_error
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
    """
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
    """
    transport = parse_transport(job)
    if transport is not None:
        return transport
    declared = job.get("transport")
    if isinstance(declared, dict) and declared.get("kind") == "ssh-tree":
        return {"kind": "ssh-tree"}
    return None
