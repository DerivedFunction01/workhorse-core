#!/usr/bin/env python3
"""The clone-don't-transfer form (owner direction):
cloning a repo (from GitHub) or pulling a
dataset file (from HF) on-session is faster than
transferring files over the CLI, so a payload/input leg
"""

import json
from pathlib import Path

_PAYLOAD_KINDS = ("origin",)

# The routing keys on the shared payload object:
# payloadcheck's partition-pricing face (its exemption
# for an over-cap leg), reserved by payload_error below.
_ROUTING_KEYS = ("route", "partition")

_ORIGIN_FIELDS = ("repo", "branch", "path")
_BUCKET_FIELDS = ("bucket", "path")


def _bucket_adapter_present() -> bool:
    """Whether a bucket backend stands registered and
    available. The core names only the generic route
    kind; every provider fact lives behind bucket.py's
    adapter seam."""
    try:
        from . import bucket as _bucket_mod

        return _bucket_mod.load_backend() is not None
    except Exception:  # noqa: BLE001 — an unformable adapter is an absent one
        return False


def _upload_basenames(job) -> set:
    """The basenames the manifest's uploads legs answer
    to: the launch window stages and ships every leg by
    its basename, so the declaration keys on it."""
    names = set()
    for entry in job.get("uploads") or []:
        if isinstance(entry, str):
            name = Path(entry).name
            if name:
                names.add(name)
    return names


def payload_error(job) -> "str | None":
    """A loud-refusal verdict for the manifest's payload
    declaration: an object keyed by upload basename, each
    entry a source object — origin {repo, branch, path}
    """
    declared = job.get("payload")
    if declared is None:
        return None
    if job.get("venue") == "local":
        return "manifest payload: the clone form is the Colab form; a local manifest's legs move with its standing local transport — remove the declaration"
    if not isinstance(declared, dict):
        return f"manifest payload must be an object keyed by upload basename, got {type(declared).__name__}"
    basenames = _upload_basenames(job)
    for name, source in declared.items():
        if name in _ROUTING_KEYS and not (
            isinstance(source, dict) and "kind" in source
        ):
            continue  # payloadcheck's routing face, not a leg
        if not isinstance(name, str) or not name or "/" in name:
            return f"manifest payload key must be a plain upload basename, got {name!r}"
        if name not in basenames:
            return f"manifest payload names leg {name!r}, which is not among the manifest's upload legs {sorted(basenames)} — a declaration rides a declared leg or it is a defect"
        if not isinstance(source, dict):
            return f"manifest payload leg {name!r} must be a source object, got {type(source).__name__}"
        kind = source.get("kind")
        if kind not in _PAYLOAD_KINDS and kind != "bucket":
            return f"manifest payload leg {name!r} kind {kind!r} is not a declared source (only 'origin', and 'bucket' when a bucket adapter stands)"
        fields = _BUCKET_FIELDS if kind == "bucket" else _ORIGIN_FIELDS
        for field in fields:
            value = source.get(field)
            if value is None:
                return f"manifest payload leg {name!r} (kind {kind}) is missing its {field} field"
            if not isinstance(value, str) or not value:
                return f"manifest payload leg {name!r} {field} must be a non-empty string, got {value!r}"
    return None


def parse_payload_sources(job) -> dict:
    """The manifest's payload declarations as a plain map,
    basename -> source dict, or an empty map when the job
    names none (or names one incompletely — payload_error
    """
    declared = job.get("payload")
    if not isinstance(declared, dict):
        return {}
    basenames = _upload_basenames(job)
    sources = {}
    for name, source in declared.items():
        if name not in basenames or not isinstance(source, dict):
            continue
        kind = source.get("kind")
        fields = {"origin": _ORIGIN_FIELDS, "bucket": _BUCKET_FIELDS}.get(kind)
        if fields is None:
            continue
        values = {field: source.get(field) for field in fields}
        if any(not isinstance(v, str) or not v for v in values.values()):
            continue
        sources[name] = {"kind": kind, **values}
    return sources


def payload_fire_error(job, *, repo, repo_registry) -> "str | None":
    """The composed fire-time verdict for the clone form,
    in the placement/payload family: the declaration's
    shape, and for every origin leg the registry key's
    """
    err = payload_error(job)
    if err is not None:
        return err
    if job.get("venue") == "local":
        return None
    sources = parse_payload_sources(job)
    if not sources:
        return None
    if any(s["kind"] == "bucket" for s in sources.values()) and not _bucket_adapter_present():
        # A bucket-declared leg with no adapter standing
        # is a route refusal for that leg only — the
        # runner itself runs whole without the adapter.
        return "payload: a leg declares the bucket route but no bucket adapter is available on this machine — the leg refuses; the runner's other routes stand"
    registry = None
    for name, source in sources.items():
        if source["kind"] != "origin":
            continue
        if registry is None:
            try:
                registry = repo_registry.load_local_registry(repo)
            except Exception as exc:  # noqa: BLE001 — an unreadable registry is a named refusal, never a crash at fire time
                return f"payload: the repos registry could not be read ({type(exc).__name__}: {exc})"
        try:
            repo_registry.get_entry(registry, source["repo"])
        except ValueError as exc:
            return f"payload: leg {name!r}: {exc}"
    return None


def payload_leg_face(name, source, info=None) -> dict:
    """One leg's face on the run record, stamped by the
    launch window as the leg lands: the form it rode
    (clone-origin) and the source it rode from,
    """
    face = {"name": name, "form": f"clone-{source['kind']}"}
    for field in ("repo", "branch", "path", "bucket"):
        if field in source:
            face[field] = source[field]
    if info:
        face.update(info)
    return face


def transfer_leg_face(name) -> dict:
    """A transfer leg's face on the run record: the leg
    rode the standing CLI transfer form — the
    named-exception path, readable on the face rather
    """
    return {"name": name, "form": "transfer"}


# The on-session origin clone, carried as source the drive
# bakes its spec into (SPEC, a dict literal the drive
# prepends): clone the named branch of the registry
ORIGIN_CLONE_SOURCE = '''\
import json, os, shutil, subprocess, sys

n = os.getcwd
BASE = "/content" if n() == "/content" else n()
spec = SPEC
dest_dir = os.path.join(BASE, spec["dest_dir"])
scratch = os.path.join(dest_dir, ".payload-src-" + spec["name"])


def fail(msg):
    print(json.dumps({"ok": False, "error": msg}))
    sys.exit(0)


if os.path.exists(scratch):
    shutil.rmtree(scratch)
r = subprocess.run(
    ["git", "clone", "--depth", "1", "--branch", spec["branch"],
     spec["clone_url"], scratch],
    capture_output=True, text=True)
if r.returncode != 0:
    fail("git clone of %s (%s) failed: %s"
         % (spec["repo"], spec["branch"], (r.stderr or "")[-300:]))
head = subprocess.run(["git", "-C", scratch, "rev-parse", "HEAD"],
                      capture_output=True, text=True).stdout.strip()
src = os.path.join(scratch, spec["path"])
if not os.path.exists(src):
    fail("path %s does not stand in the clone of %s (%s)"
         % (spec["path"], spec["repo"], spec["branch"]))
dest = os.path.join(dest_dir, spec["name"])
if os.path.isdir(src):
    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    landed = sum(os.path.getsize(os.path.join(dp, f))
                 for dp, _dn, fns in os.walk(dest) for f in fns)
else:
    shutil.copy2(src, dest)
    landed = os.path.getsize(dest)
shutil.rmtree(scratch, ignore_errors=True)
print(json.dumps({"ok": True, "head": head, "bytes": landed}))
'''

def _drive_source(session, run_id, name, source_text, spec, heartbeat=None):
    """Write one on-session source, baked with its spec,
    into the runner's var drivers and exec it in the
    session; parse its one JSON verdict. Returns (error,
    """
    from .foundation import REPO, colab, json_object_from_output

    driver = REPO / "var" / f"payload-clone-{run_id}-{name}.py"
    driver.parent.mkdir(parents=True, exist_ok=True)
    driver.write_text(f"SPEC = {spec!r}\n" + source_text)
    if heartbeat is not None:
        heartbeat()
    try:
        r = colab("exec", "-s", session, "--timeout", "1800", "-f", str(driver), timeout=1900)
        out = r.stdout or ""
    except Exception as exc:  # noqa: BLE001 — a channel timeout is the leg's failure face, never a dead launcher
        return f"the on-session drive timed out or failed to run ({type(exc).__name__})", None
    try:
        verdict = json_object_from_output(out)
    except ValueError:
        return f"the on-session drive returned no verdict: {out.strip()[-200:]}", None
    if not isinstance(verdict, dict) or not verdict.get("ok"):
        error = verdict.get("error") if isinstance(verdict, dict) else None
        return f"the on-session drive refused: {error or out.strip()[-200:]}", None
    info = {k: verdict[k] for k in ("head", "bytes") if k in verdict}
    return None, info


def drive_payload_leg(session, run_id, name, source, heartbeat=None) -> "tuple[str | None, dict | None]":
    """Drive one declared leg's session-side clone
    into the run's upload directory, in place of its CLI
    upload: the leg lands at runs/<run_id>/<name>, the
    """
    from .foundation import REPO, lease, repo_registry
    from .launch import run_upload_dir, verify_git_plant

    dest_dir = run_upload_dir(run_id)
    try:
        registry = repo_registry.load_local_registry(REPO)
        _repo_id, entry = repo_registry.get_entry(registry, source["repo"])
    except ValueError as exc:
        return f"payload clone: leg {name!r}: {exc}", None
    plant_err = verify_git_plant(session, run_id, heartbeat)
    if plant_err is not None:
        lease.append_launch_outcome(REPO, session, "payload-clone", False, name)
        return f"payload clone: leg {name!r}: {plant_err}", None
    spec = {
        "clone_url": entry["clone_url"], "repo": source["repo"],
        "branch": source["branch"], "path": source["path"],
        "dest_dir": dest_dir, "name": name,
    }
    error, info = _drive_source(
        session, run_id, name, ORIGIN_CLONE_SOURCE, spec, heartbeat)
    lease.append_launch_outcome(REPO, session, "payload-clone", error is None, name)
    if error is not None:
        return f"payload clone: leg {name!r}: {error}", None
    return None, info
