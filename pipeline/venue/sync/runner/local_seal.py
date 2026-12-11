#!/usr/bin/env python3
"""The local form's seal verbs for bin/venue-run: --seal
and --verify-sealed over the sealed register.

Split from the entry along the seal seam (the
local_attach precedent): the entry keeps thin bindings
that resolve the seams from its own globals at call time,
so a monkeypatched entry global is the binding this leaf
calls. Content is never printed by either verb — the
output names files and hashes only.

A seal lands whole or not at all. The pre-cure seal
wrote each blob to its final name and unlinked its
plaintext as it went, and wrote the register entry
last: a failure partway (the specimen: a payload copy
carrying a restrictive mode, unreadable after two
state files had sealed) left blobs standing with no
entry, plaintexts gone, and nothing on any face
marking the seal incomplete — and a re-seal overwrote
a standing entry's blob long before the entry moved,
so an interruption left the old entry naming the old
hash over the new blob. The seal therefore runs in
two phases around the register's locked update:

- Stage (no lock): every candidate is read, sealed,
  and written to a staging sibling (<name>.sealed.stage)
  and the staged blob is opened back and hash-checked
  against its plaintext. A staging manifest
  (.seal-manifest.json, staged-written, naming the
  job, the phase, and each file's plaintext hash)
  stands in the job dir from the first staged write.
  No final blob, no plaintext, and no register byte
  moves in this phase, so any failure or kill here
  leaves the standing state exactly as it was.
- Swap (inside sealed.update_register's flock, as the
  mutator's act): the manifest's phase is first
  restaged as "swapping"; then, per file, a standing
  final blob is renamed to its backup sibling
  (<name>.sealed.backup), the staged blob is renamed
  over the final name, and the plaintext is unlinked;
  the mutator then returns the register carrying the
  new entry and update_register saves it — the save
  is the commit. Renames are the only acts inside the
  lock; the blob writes stay outside it, as the
  register's discipline has always held.

A failure raised anywhere after staging begins rolls
the seal back before it propagates (the recovery
below), and a kill leaves the manifest standing: the
next seal of the same job runs the same recovery
before it scans its candidates, so the interrupted
seal's state is restored first and its restored
plaintexts become that seal's candidates. Recovery
reads the standing entry against the manifest: if
the entry already names the manifest's exact file
set, the swap committed and recovery only reaps the
backups, the staging siblings, and the manifest; if
not, no byte of it committed — a swapped-in blob is
unswapped (its plaintext restored from the blob
itself where the swap unlinked it), a backed-up blob
is renamed back over the final name, and the staging
siblings and the manifest are reaped. Staging and
backup siblings never take an entry blob's exact
name, so no orphan of an interrupted seal can
masquerade as part of an entry: verify-sealed and
dispatch resolve entry files by their exact
<name>.sealed paths and never see them.
"""

import json
import os

STAGE_SUFFIX = ".sealed.stage"
BACKUP_SUFFIX = ".sealed.backup"
MANIFEST_NAME = ".seal-manifest.json"


def _blob_path(job_dir, name):
    return job_dir / (name + ".sealed")


def _staging_path(job_dir, name):
    return job_dir / (name + STAGE_SUFFIX)


def _backup_path(job_dir, name):
    return job_dir / (name + BACKUP_SUFFIX)


def _manifest_path(job_dir):
    return job_dir / MANIFEST_NAME


def _write_manifest(sealed, job_dir, manifest):
    data = (json.dumps(manifest, indent=1) + "\n").encode("utf-8")
    sealed.staged_write(_manifest_path(job_dir), data)


def _read_manifest(job_dir):
    path = _manifest_path(job_dir)
    if not path.exists():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        return None
    return manifest


def _opens_to(sealed, key, path, sha256):
    """The blob at path opens under the key to bytes
    whose hash is sha256; any failure to open is a no."""
    try:
        opened = sealed.open_bytes(key, path.read_bytes())
    except (sealed.SealError, OSError):
        return None
    return opened if sealed.sha256_hex(opened) == sha256 else None


def _recover_interrupted(sealed, repo, job_dir, key):
    """Restore the state an interrupted seal left in
    this job dir, per the module docstring: a
    committed swap is only reaped; an uncommitted one
    is unswapped file by file, then reaped. Runs at
    the head of every seal of the job, and again on
    the failure path of the seal itself. A job dir
    with no manifest standing has nothing to recover.
    """
    manifest = _read_manifest(job_dir)
    if manifest is None:
        return
    names = [f["name"] for f in manifest["files"]]
    hashes = {f["name"]: f["sha256"] for f in manifest["files"]}
    if manifest.get("phase") == "swapping":
        entry = sealed.entry_for(sealed.load_register(repo), manifest["job"])
        committed = entry is not None and {
            f["name"]: f["sha256"] for f in entry["files"]
        } == hashes
        if not committed:
            for name in names:
                final = _blob_path(job_dir, name)
                backup = _backup_path(job_dir, name)
                plaintext = job_dir / name
                if backup.exists():
                    if not plaintext.exists():
                        opened = _opens_to(sealed, key, final, hashes[name])
                        if opened is not None:
                            sealed.staged_write(plaintext, opened)
                    os.replace(backup, final)
                elif final.exists():
                    opened = _opens_to(sealed, key, final, hashes[name])
                    if opened is not None:
                        if not plaintext.exists():
                            sealed.staged_write(plaintext, opened)
                        final.unlink()
    for name in names:
        _staging_path(job_dir, name).unlink(missing_ok=True)
        _backup_path(job_dir, name).unlink(missing_ok=True)
    _manifest_path(job_dir).unlink(missing_ok=True)


def seal_job(job_name: str, evidence: str | None, seams: dict) -> int:
    """Seal one job's script files in place, whole or
    not at all: every file beside the manifest except
    job.json and existing blobs is staged, verified,
    and swapped in under the register's locked update
    (sealed.update_register), so the register entry,
    the blobs it names, and the plaintexts' removal
    land as one act — see the module docstring for
    the phase and recovery discipline. A re-seal
    replaces the job's entry with the files this run
    seals, as it always has; an interrupted re-seal
    keeps the old entry whole."""
    fail = seams["fail"]
    sealed = seams["sealed"]
    repo = seams["repo"]
    manifest_path = seams["jobs_dir"] / job_name / "job.json"
    if not manifest_path.exists():
        return fail(f"no job manifest at {manifest_path}")
    if not evidence:
        return fail("--seal needs --evidence \"<the flag class and count that classes this job>\"")
    job_dir = manifest_path.parent
    key_path = None
    key = None
    if _manifest_path(job_dir).exists():
        key_path = sealed.ensure_key(repo)
        key = sealed.load_key(repo)
        _recover_interrupted(sealed, repo, job_dir, key)
    candidates = sorted(
        p
        for p in job_dir.iterdir()
        if p.is_file() and p.name != "job.json" and not p.name.endswith(".sealed")
    )
    if not candidates:
        return fail(f"job {job_name}: no unsealed script files beside the manifest")
    if key is None:
        key_path = sealed.ensure_key(repo)
        key = sealed.load_key(repo)
    files = []
    try:
        for path in candidates:
            data = path.read_bytes()
            files.append(
                {"name": path.name, "sha256": sealed.sha256_hex(data), "bytes": len(data)}
            )
        manifest = {"job": job_name, "phase": "staging", "files": files}
        _write_manifest(sealed, job_dir, manifest)
        for path, info in zip(candidates, files):
            blob = sealed.seal_bytes(key, path.read_bytes())
            staging = _staging_path(job_dir, info["name"])
            sealed.staged_write(staging, blob)
            if _opens_to(sealed, key, staging, info["sha256"]) is None:
                raise sealed.SealError(
                    f"staged blob for {info['name']} does not open to its plaintext hash"
                )
        entry = {
            "job": job_name,
            "sealed_at": seams["now"](),
            "evidence": evidence,
            "files": files,
        }

        def swap(register: dict) -> dict:
            manifest["phase"] = "swapping"
            _write_manifest(sealed, job_dir, manifest)
            for info in files:
                name = info["name"]
                final = _blob_path(job_dir, name)
                if final.exists():
                    os.replace(final, _backup_path(job_dir, name))
                os.replace(_staging_path(job_dir, name), final)
                (job_dir / name).unlink()
            register["jobs"] = [
                e for e in register.get("jobs", []) if e.get("job") != job_name
            ] + [entry]
            return register

        sealed.update_register(repo, swap)
    except BaseException:
        _recover_interrupted(sealed, repo, job_dir, key)
        raise
    for info in files:
        _backup_path(job_dir, info["name"]).unlink(missing_ok=True)
    _manifest_path(job_dir).unlink(missing_ok=True)
    print(
        json.dumps(
            {
                "job": job_name,
                "sealed": [f["name"] for f in files],
                "sha256": {f["name"]: f["sha256"] for f in files},
                "register": str(sealed.register_path(repo)),
                "key": str(key_path),
            },
            indent=2,
        )
    )
    return 0


def open_for_dispatch(job_name: str, seal_entry: dict, script_name: str, manifest_dir, seams: dict) -> dict:
    """Open a sealed job's blobs for a dispatch, in memory
    under the runner's server-side key; the plaintext is
    never written locally. A plaintext standing beside the
    manifest is the gate defect state — refuse it, never
    dispatch it. Every register file is opened and
    hash-checked here, the script and the sealed uploads
    alike: the staging seam ships the opened bytes for an
    upload the register carries, under the same
    verification the script has always had. Returns
    {"sealed_bytes", "script_bytes", "error"} — error is
    the dispatch's refusal text, or None."""
    sealed = seams["sealed"]
    for f in seal_entry["files"]:
        if (manifest_dir / f["name"]).exists():
            return {"sealed_bytes": None, "script_bytes": None, "error": (
                f"job {job_name} is sealed (sealed-register.json) but plaintext "
                f"{f['name']} stands beside the manifest — remove the plaintext; "
                "a sealed job is never dispatched from plaintext"
            )}
    sealed_bytes = {}
    key = sealed.load_key(seams["repo"])
    for f in seal_entry["files"]:
        blob_path = manifest_dir / (f["name"] + ".sealed")
        try:
            opened = sealed.open_bytes(key, blob_path.read_bytes())
        except sealed.SealError as exc:
            return {"sealed_bytes": None, "script_bytes": None,
                    "error": f"job {job_name}: {exc}"}
        if sealed.sha256_hex(opened) != f["sha256"]:
            return {"sealed_bytes": None, "script_bytes": None, "error": (
                f"job {job_name}: the opened {f['name']} does not match the "
                "register's hash — refusing to dispatch")}
        sealed_bytes[f["name"]] = opened
    script_bytes = sealed_bytes.get(script_name)
    if script_bytes is None:
        return {"sealed_bytes": None, "script_bytes": None, "error": (
            f"job {job_name}: the register carries no sealed script named "
            f"{script_name} — refusing to dispatch")}
    return {"sealed_bytes": sealed_bytes, "script_bytes": script_bytes, "error": None}


def verify_sealed(job_name: str, seams: dict) -> int:
    """Open each of a sealed job's blobs in memory and
    compare against the register's hashes. Prints file
    names and match facts only — never content."""
    fail = seams["fail"]
    sealed = seams["sealed"]
    repo = seams["repo"]
    register = sealed.load_register(repo)
    entry = sealed.entry_for(register, job_name)
    if entry is None:
        return fail(f"job {job_name} is not in the sealed register")
    job_dir = seams["jobs_dir"] / job_name
    try:
        key = sealed.load_key(repo)
    except sealed.SealError as exc:
        return fail(str(exc))
    ok = True
    results = {}
    for f in entry["files"]:
        blob_path = job_dir / (f["name"] + ".sealed")
        if not blob_path.exists():
            results[f["name"]] = "blob missing"
            ok = False
            continue
        try:
            data = sealed.open_bytes(key, blob_path.read_bytes())
        except sealed.SealError as exc:
            results[f["name"]] = f"open failed: {exc}"
            ok = False
            continue
        match = sealed.sha256_hex(data) == f["sha256"]
        results[f["name"]] = "match" if match else "HASH MISMATCH"
        ok = ok and match
    print(json.dumps({"job": job_name, "files": results}, indent=2))
    return 0 if ok else 1
