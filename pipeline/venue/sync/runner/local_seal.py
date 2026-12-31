#!/usr/bin/env python3
"""The local form's seal verbs for bin/venue-run: --seal
and --verify-sealed over the sealed register.
Split from the entry along the seal seam (the
local_attach precedent): the entry keeps thin bindings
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
    """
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
    """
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
