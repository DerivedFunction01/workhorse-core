#!/usr/bin/env python3
"""The local upload leg's verified put and part-set
identity (chunked-upload cure): the read side's
chunked discipline ported to uploads, and the
content address of a launch's upload set.

One ssh callable serves both callers
(local_adapter.put_file, and the launch sequence's
part steps through the launch's own ssh binding):
ssh(remote, input_bytes=None, timeout=90) ->
CompletedProcess — the adapter's _ssh shape.

put_bytes(ssh, remote_path, data, chunk_bytes,
attempts) -> str | None: ship data to remote_path
and prove it landed. At or under one chunk the
standing single `cat >` pass carries it; above
one chunk, the first chunk rides `cat >` (creating
or truncating the file) and each later chunk
rides a dd seek write at its offset, so a chunk
write is idempotent and a re-attempt rewrites
only its own range. Every chunk is attempted
`attempts` times — a pass that does not answer
(a timeout, a spawn failure) or answers non-zero
(a reset's 255) is a failed attempt, retried,
never assembled. After the last chunk, the
landed file's SHA-256 is read back and must
equal the sent bytes' digest: the put is proven
whole or it is an error naming the phase that
failed (the chunk's index, or the read-back).
Timeouts and spawn failures inside a chunk's
attempts are absorbed by those attempts; the
sha256sum and control passes let them propagate
to the caller's own discipline (the launch
warmup retries a timed-out step whole, and the
verify-first part step makes that re-run cheap).

parts_digest(uploads) -> (set_digest, digests):
the content address of a launch's upload set.
uploads is the manifest's [(name, bytes)] in
declared order; digests maps each name to its
bytes' SHA-256, and set_digest is the SHA-256
of the ordered (name, digest) lines — the
sealed manifest's identity as the adapter can
see it (the sealed blobs were hash-checked
against the register when the dispatch staged
them). A fresh fire of the same sealed job
computes the same address, so the venue-side
staging set at runs-parts/<set_digest>/ under the venue home
serves every fire of the set: a part is
resumed only when the staged copy's SHA-256
equals digests[name] — verified by the
manifest, never by position alone.
"""

import hashlib
import subprocess


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parts_digest(uploads):
    """(set_digest, {name: sha256}) for a launch's
    [(name, bytes)] uploads, in declared order."""
    digests = {}
    lines = []
    for name, data in uploads:
        digest = _sha(data)
        digests[name] = digest
        lines.append(f"{name} {digest}\n")
    return _sha("".join(lines).encode()), digests


def _chunk_attempt(ssh, remote: str, data: bytes, attempts: int):
    """One chunk write under its attempts: None when
    a pass answers zero, else the last failure's
    error text."""
    error = "no attempt ran"
    for _ in range(attempts):
        try:
            r = ssh(remote, input_bytes=data, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = f"did not answer: {exc}"
            continue
        if r.returncode != 0:
            error = f"failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            continue
        return None
    return error


def put_bytes(ssh, remote_path: str, data: bytes, chunk_bytes: int, attempts: int):
    """Ship data to remote_path in chunks and verify
    the landed file whole. Returns None on a verified
    landing, else the error naming the failed phase."""
    if len(data) <= chunk_bytes:
        error = _chunk_attempt(ssh, f"cat > {remote_path}", data, attempts)
        if error is not None:
            return f"upload to {remote_path} {error}"
    else:
        offset = 0
        index = 0
        while offset < len(data):
            chunk = data[offset:offset + chunk_bytes]
            if index == 0:
                remote = f"cat > {remote_path}"
            else:
                remote = (f"dd of={remote_path} bs={chunk_bytes} "
                          f"seek={index} conv=notrunc status=none")
            error = _chunk_attempt(ssh, remote, chunk, attempts)
            if error is not None:
                return f"upload to {remote_path} failed at chunk {index}: {error}"
            offset += chunk_bytes
            index += 1
    digest = _sha(data)
    r = ssh(f"sha256sum {remote_path}", timeout=90)
    landed = ""
    if r.returncode == 0 and r.stdout.strip():
        landed = r.stdout.decode(errors="replace").split(None, 1)[0]
    if landed != digest:
        return (f"read-back of {remote_path} does not verify: "
                f"landed sha256 {landed or '<none>'} != sent {digest}")
    return None


def part_step(ssh, base: str, parts_dir: str, name: str, data: bytes,
              digest: str, chunk_bytes: int, part_attempts: int,
              read_attempts: int):
    """The launch step for one upload part, as a closure
    over the launch's own ssh binding: verify-first at
    the part grain. A staged copy that hashes to the
    part's digest IS the part, however it landed — a
    prior fire's completed transfer, or this fire's own
    attempt whose answer a reset ate — and copies into
    the run dir with no payload on the channel; only a
    missing or corrupt copy moves bytes, through the
    chunked verified put above. The part's whole
    transfer is attempted part_attempts times inside
    the fire before the step refuses. (A timed-out
    pass still propagates to the launch warmup, whose
    re-run of this step is cheap for the same
    verify-first reason.)"""
    staged = f"{parts_dir}/{name}"

    def copy_in() -> str | None:
        r = ssh(f"cp ~/{staged} ~/{base}/{name}", timeout=90)
        if r.returncode != 0:
            return (f"upload {name} failed: the verified staged part did not "
                    f"copy into the run dir: {r.stderr.decode(errors='replace').strip()[-200:]}")
        return None

    def step() -> str | None:
        error: str | None = f"upload {name} did not run"
        for _attempt in range(part_attempts):
            r = ssh(f"sha256sum ~/{staged}", timeout=90)
            landed = ""
            if r.returncode == 0 and r.stdout.strip():
                landed = r.stdout.decode(errors="replace").split(None, 1)[0]
            if landed == digest:
                error = copy_in()
                if error is None:
                    return None
                continue
            error = put_bytes(ssh, f"~/{staged}", data, chunk_bytes, read_attempts)
            if error is None:
                error = copy_in()
                if error is None:
                    return None
        return error

    return step
