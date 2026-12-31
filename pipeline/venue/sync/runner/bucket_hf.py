#!/usr/bin/env python3
"""The HF Buckets backend: the one module that knows
the provider — the `hf` CLI's bucket commands, the
hf://buckets/ address form, credentials read from the
environment at invocation (never planted in the tree),
and the provider's rate/reset face. It registers
behind bucket.py's adapter seam on import; with the
CLI or a token absent it forms no backend, and the
runner runs whole without it.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import bucket as _bucket
from .bucket import BucketBackend, BucketUnavailable

# The bucket this backend serves, named by the
# environment at invocation: VENUE_BUCKET_ID, in the
# provider's namespace/name form.
_BUCKET_ENV = "VENUE_BUCKET_ID"
_TOKEN_ENVS = ("HF_TOKEN", "HUGGINGFACE_HUB_TOKEN")
_CLI_TIMEOUT_S = 600


def _token_present() -> bool:
    return any(os.environ.get(name) for name in _TOKEN_ENVS)


def available() -> bool:
    """The backend's own requirements: the hf CLI on
    PATH, a token in the environment, a bucket named."""
    return bool(shutil.which("hf") and _token_present() and os.environ.get(_BUCKET_ENV))


class HfBucketBackend(BucketBackend):
    name = "hf"

    def __init__(self, bucket_id, hf_bin="hf"):
        self.bucket_id = bucket_id
        self.hf_bin = hf_bin

    def _addr(self, prefix, name=None) -> str:
        addr = f"hf://buckets/{self.bucket_id}/{prefix}"
        return f"{addr}/{name}" if name else addr

    def _run(self, args, input_bytes=None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        try:
            result = subprocess.run(
                [self.hf_bin, *args],
                input=input_bytes, capture_output=True, env=env,
                timeout=_CLI_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BucketUnavailable("refused", f"hf {' '.join(args[:3])} could not run ({type(exc).__name__})") from exc
        if result.returncode != 0:
            stderr = (result.stderr or b"").decode(errors="replace")
            if "429" in stderr or "rate limit" in stderr.lower():
                # The provider's 429 carries its reset; the
                # hub client auto-waits to it, so a surfaced
                # 429 is the bound exhausted — degrade.
                raise BucketUnavailable("rate-limited", stderr.strip()[-200:])
            raise BucketUnavailable("refused", stderr.strip()[-200:] or f"hf exited {result.returncode}")
        return result

    def _download(self, prefix, name):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / name
            result = subprocess.run(
                [self.hf_bin, "buckets", "cp", self._addr(prefix, name), str(dest)],
                capture_output=True, env=dict(os.environ), timeout=_CLI_TIMEOUT_S)
            if result.returncode != 0 or not dest.is_file():
                return None
            return dest.read_bytes()

    def put_outputs(self, prefix, files):
        # Batch-first: one sync call carries the run's
        # payload + catalog (+ marker, when the caller
        # stages it in the same batch) in a single
        # request, never per-file writes.
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            for name, data in files:
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            self._run(["buckets", "sync", str(stage), self._addr(prefix)])
        return [name for name, _data in files]

    def stamp_marker(self, prefix, marker):
        # Create-only: a standing marker refuses the
        # stamp — the prior attempt's marker is never
        # silently overwritten (the per-attempt prefix
        # is the other half of the guard).
        if self.read_marker(prefix) is not None:
            raise BucketUnavailable("refused", f"marker already stands at {prefix} — create-only")
        data = json.dumps(marker, sort_keys=True).encode()
        self._run(["buckets", "cp", "-", self._addr(prefix, "marker.json")], input_bytes=data)

    def read_marker(self, prefix):
        data = self._download(prefix, "marker.json")
        if data is None:
            return None
        try:
            parsed = json.loads(data)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def read_output(self, prefix, name):
        return self._download(prefix, name)

    def list_runs(self):
        result = self._run(["buckets", "list", self._addr("runs"), "--recursive"])
        prefixes = set()
        for line in (result.stdout or b"").decode(errors="replace").splitlines():
            parts = line.strip().split("/")
            if len(parts) >= 4 and parts[0] == "runs":
                prefixes.add("/".join(parts[:4]))
        return sorted(prefixes)

    def _remove_prefix(self, prefix):
        self._run(["buckets", "remove", self._addr(prefix), "--recursive"])

    def expire(self, prefixes):
        for prefix in prefixes:
            self._remove_prefix(prefix)
        return list(prefixes)

    def wipe(self):
        removed = self.expire(self.list_runs())
        return removed

    def invalidate(self, prefix):
        self._remove_prefix(prefix)

    def grant_session(self, session, prefix, expires_at):
        # No CLI expression exists for a grant; this is
        # adapter code over the bucket API surface: the
        # grant record itself is written into the bucket,
        # scoped to one run prefix with its expiry. The
        # session's credential rides the plant channel
        # (the standing exception); this record is what
        # the collector checks the session's scope
        # against.
        grant = {"session": session, "prefix": prefix, "expires_at": expires_at}
        data = json.dumps(grant, sort_keys=True).encode()
        self._run(["buckets", "cp", "-", self._addr(f"grants/{session}.json")], input_bytes=data)
        return grant


def _factory():
    if not available():
        return None
    return HfBucketBackend(os.environ[_BUCKET_ENV])


_bucket.register_backend("hf", _factory)
