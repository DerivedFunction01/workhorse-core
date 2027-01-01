#!/usr/bin/env python3
"""The HF Buckets backend: the one module that knows the provider - its CLI bucket
commands, the hf://buckets/ address form, credentials read from the environment at
invocation (never planted), and its rate/reset face. It registers behind bucket.py's
adapter seam on import; absent the CLI or a token it forms no backend.

The backend serves bucket.py's two-generation rotation: VENUE_BUCKET_ID names the
base id, writes resolve to the active generation's bucket, reads resolve across
the readable generations (the retired one inside its overlap window), and a write
or listing pass wipes the retired generation once its window has passed.
"""

import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import bucket as _bucket
from .bucket import BucketBackend, BucketUnavailable
from .foundation import env

# The bucket base this backend serves, named by the
# environment at invocation: VENUE_BUCKET_ID, in the
# provider's namespace/name form. The rotation's
# generation suffix derives from it per call.
_BUCKET_ENV = "VENUE_BUCKET_ID"
_TOKEN_ENVS = ("HF_TOKEN", "HUGGINGFACE_HUB_TOKEN")
_CLI_TIMEOUT_S = 600


def _token_present() -> bool:
    return any(env.get(name) for name in _TOKEN_ENVS)


def available() -> bool:
    """The backend's own requirements: the hf CLI on
    PATH, a token in the environment, a bucket named."""
    return bool(shutil.which("hf") and _token_present() and env.get(_BUCKET_ENV))


class HfBucketBackend(BucketBackend):
    name = "hf"

    def __init__(self, bucket_id, hf_bin="hf", now_fn=None):
        self.bucket_id = bucket_id
        self.hf_bin = hf_bin
        self._now_fn = now_fn or time.time

    def _now(self):
        return self._now_fn()

    def _gen_id(self, generation):
        return _bucket.rotated_bucket_id(self.bucket_id, generation)

    def _active_id(self):
        return self._gen_id(_bucket.active_generation(self._now()))

    def _readable_ids(self):
        return [self._gen_id(g) for g in _bucket.readable_generations(self._now())]

    def _addr(self, prefix, name=None, bucket_id=None):
        addr = f"hf://buckets/{bucket_id or self._active_id()}/{prefix}"
        return f"{addr}/{name}" if name else addr

    def _run(self, args, input_bytes=None) -> subprocess.CompletedProcess:
        env_map = dict(env.mapping())
        try:
            result = subprocess.run(
                [self.hf_bin, *args],
                input=input_bytes, capture_output=True, env=env_map,
                timeout=_CLI_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BucketUnavailable("refused", f"hf {' '.join(args[:3])} could not run ({type(exc).__name__})") from exc
        if result.returncode != 0:
            stderr = (result.stderr or b"").decode(errors="replace")
            if "429" in stderr or "rate limit" in stderr.lower():
                # The provider's 429 carries its reset; the
                # hub client auto-waits to it, so a surfaced
                # 429 is the bound exhausted - degrade.
                raise BucketUnavailable("rate-limited", stderr.strip()[-200:])
            raise BucketUnavailable("refused", stderr.strip()[-200:] or f"hf exited {result.returncode}")
        return result

    def _download(self, prefix, name, bucket_id):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / name
            result = subprocess.run(
                [self.hf_bin, "buckets", "cp", self._addr(prefix, name, bucket_id), str(dest)],
                capture_output=True, env=dict(env.mapping()), timeout=_CLI_TIMEOUT_S)
            if result.returncode != 0 or not dest.is_file():
                return None
            return dest.read_bytes()

    def _actuate_rotation_wipe(self):
        """The rotation's wipe, actuated opportunistically
        on the rendezvous verbs: once the retired
        generation's overlap window has passed, its
        standing prefixes are removed. Stateless - an
        already-wiped generation lists empty and the
        pass is a no-op."""
        due = _bucket.wipe_due_generation(self._now())
        if due is None:
            return
        due_id = self._gen_id(due)
        for prefix in self._list_runs_in(due_id):
            self._run(["buckets", "remove", self._addr(prefix, bucket_id=due_id), "--recursive"])

    def put_outputs(self, prefix, files):
        # Batch-first: one sync call carries the run's
        # payload + catalog (+ marker, when the caller
        # stages it in the same batch) in a single
        self._actuate_rotation_wipe()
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
        # stamp - the prior attempt's marker is never
        # silently overwritten (the per-attempt prefix
        if self.read_marker(prefix) is not None:
            raise BucketUnavailable("refused", f"marker already stands at {prefix} - create-only")
        data = json.dumps(marker, sort_keys=True).encode()
        self._run(["buckets", "cp", "-", self._addr(prefix, "marker.json")], input_bytes=data)

    def read_marker(self, prefix):
        data = self.read_output(prefix, "marker.json")
        if data is None:
            return None
        try:
            parsed = json.loads(data)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def read_output(self, prefix, name):
        for bucket_id in self._readable_ids():
            data = self._download(prefix, name, bucket_id)
            if data is not None:
                return data
        return None

    def _list_runs_in(self, bucket_id):
        result = self._run(["buckets", "list", self._addr("runs", bucket_id=bucket_id), "--recursive"])
        prefixes = set()
        for line in (result.stdout or b"").decode(errors="replace").splitlines():
            parts = line.strip().split("/")
            if len(parts) >= 4 and parts[0] == "runs":
                prefixes.add("/".join(parts[:4]))
        return sorted(prefixes)

    def list_runs(self):
        self._actuate_rotation_wipe()
        prefixes = set()
        for bucket_id in self._readable_ids():
            prefixes.update(self._list_runs_in(bucket_id))
        return sorted(prefixes)

    def _remove_prefix(self, prefix):
        removed = []
        for bucket_id in self._readable_ids():
            if prefix in self._list_runs_in(bucket_id):
                self._run(["buckets", "remove", self._addr(prefix, bucket_id=bucket_id), "--recursive"])
                removed.append(bucket_id)
        return removed

    def expire(self, prefixes):
        for prefix in prefixes:
            self._remove_prefix(prefix)
        return list(prefixes)

    def wipe(self):
        removed = []
        for generation in _bucket.ROTATION_GENERATIONS:
            bucket_id = self._gen_id(generation)
            for prefix in self._list_runs_in(bucket_id):
                self._run(["buckets", "remove", self._addr(prefix, bucket_id=bucket_id), "--recursive"])
                removed.append(prefix)
        return removed

    def invalidate(self, prefix):
        self._remove_prefix(prefix)

    def grant_session(self, session, prefix, expires_at):
        # No CLI expression exists for a grant; the grant record itself is written into the
        # bucket, scoped to one run prefix with its expiry, and the collector checks the
        # session's scope against it. The credential rides the plant channel (the exception).
        grant = {"session": session, "prefix": prefix, "expires_at": expires_at}
        data = json.dumps(grant, sort_keys=True).encode()
        self._run(["buckets", "cp", "-", self._addr(f"grants/{session}.json")], input_bytes=data)
        return grant


def _factory():
    if not available():
        return None
    return HfBucketBackend(env.require(_BUCKET_ENV))


_bucket.register_backend("hf", _factory)
