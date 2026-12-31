#!/usr/bin/env python3
"""The local upload leg's verified put and part-set
identity (chunked-upload cure): the read side's
chunked discipline ported to uploads, and the
content address of a launch's upload set.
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
    """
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
