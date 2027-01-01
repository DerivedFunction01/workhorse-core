#!/usr/bin/env python3
"""The local venue's adapter (venue-unification plan, W3):
the contract surface for the local venues, wrapping the
lease core's local legs (sync/lease's local_venue) and the
launch sequence extracted from bin/venue-run's local twin.
"""

import base64
import hashlib
import re
import subprocess
import time
from pathlib import Path

def _contract_types():
    """adapter_contract.py (the sibling module), loaded
    package-relative in package context and by file path
    when this module is itself loaded by path — the lease
    """
    try:
        from . import adapter_contract

        return adapter_contract
    except (ImportError, ValueError):
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "venue_adapter_contract", Path(__file__).with_name("adapter_contract.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


_contract = _contract_types()
ProbeResult = _contract.ProbeResult
RunReading = _contract.RunReading
AdapterCapabilities = _contract.AdapterCapabilities


def _bridge_types():
    """surrogate_bridge.py (the sibling module), loaded the
    same two ways as the contract types: it is stdlib-only
    and this module only calls its functions, so the two
    """
    try:
        from . import surrogate_bridge

        return surrogate_bridge
    except (ImportError, ValueError):
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "venue_surrogate_bridge", Path(__file__).with_name("surrogate_bridge.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


_bridge = _bridge_types()


def _upload_types():
    """local_upload.py (the sibling module), loaded the
    same two ways as the bridge types: stdlib-only, and
    this module only calls its functions."""
    try:
        from . import local_upload

        return local_upload
    except (ImportError, ValueError):
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "venue_local_upload", Path(__file__).with_name("local_upload.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


_upload = _upload_types()


import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
ABSENCE_WINDOW_S = None

# The launch warmup discipline, carried verbatim from
# bin/venue-run's local twin (launch-path plan, Step 3): a
# launch step that times out retries with bounded backoff
LAUNCH_BACKOFF_S = (10, 30)

_RUN_ID_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# The read form's size discipline (sync/transfer.py's
# chunked-download discipline, ported to the SSH channel):
# a file that fits one chunk rides one base64 pass, exactly
READ_CHUNK_BYTES = 8 * 1024 * 1024
_READ_LARGE = "__VENUE_LARGE__"

# The upload leg's part discipline (sync/transfer.py's
# PART_ATTEMPTS, ported): a launch's manifest uploads
# are parts of the job's sealed input set, and a part
PARTS_ROOT = "runs-parts"


class PutFileError(Exception):
    """A put_file upload or its read-back verification
    failed: the bytes on the venue are not proven to be the
    bytes sent, so no receipt is issued."""


def _default_venue():
    """The lease core's local_venue module, resolved lazily:
    the runner package's foundation handle in package
    context; outside it, the lease package already loaded
    """
    try:
        from .foundation import lease

        return lease.local_venue
    except ImportError:
        import sys

        lease_pkg = sys.modules.get("lease")
        if lease_pkg is None:
            raise
        return lease_pkg.local_venue


def _local_pin_files(repo):
    """Every local target's forwarder pin file, read from
    the lease config: the surrogate bridge's credential
    sources are the targets' own pins, named by the"""
    try:
        from .foundation import lease

        config = lease.load_config(repo)
    except ImportError:
        import sys

        lease_pkg = sys.modules.get("lease")
        if lease_pkg is None:
            return []
        config = lease_pkg.load_config(repo)
    targets = (config.get("venue_targets") or {}).get("local") or {}
    return [Path(entry["fwd_pin"]) for entry in targets.values()
            if isinstance(entry, dict) and entry.get("fwd_pin")]


def _default_repo():
    """The venue tree root from the spine: the runner
    foundation's REPO — directly in package context, or
    from the loaded runner package when this module is
    """
    try:
        from .foundation import REPO

        return REPO
    except ImportError:
        import sys

        foundation = sys.modules.get("runner.foundation")
        if foundation is None:
            raise
        return foundation.REPO


def resolve_target(repo, rec: dict, venue=None) -> dict | None:
    """THE target-resolution rule for a local run record:
    the target the record itself carries, else its shape's
    binding, else the venue's only target. A carried id that
    """
    if venue is None:
        venue = _default_venue()
    target_id = rec.get("target")
    if isinstance(target_id, str) and target_id:
        target = venue.venue_target(repo, target_id)
        if target is not None:
            return target
    _shape, _tid, target = venue.shape_target(repo, rec.get("shape") or "")
    return target or venue.venue_target(repo)


def _ssh(venue, repo, target: dict, remote: str, input_bytes: bytes | None = None, timeout: int = 90) -> subprocess.CompletedProcess:
    """The local SSH exec form (bin/venue-run's _ssh): the
    lease core's ssh argv for the target, the remote command
    as one argument, bytes on stdin when given."""
    return subprocess.run(
        venue.ssh_args(repo, target) + [remote],
        input=input_bytes, capture_output=True, timeout=timeout)


SETUP_FAILURE_FORMS = ("timed out during banner exchange",
                       "kex_exchange_identification",
                       "Connection closed by")
# The connection-setup signature: the ssh client's own
# failure forms for a connection that never carried the
# remote command (the banner never arrived, the key


def _setup_failure(error: str | None) -> bool:
    return error is not None and any(form in error for form in SETUP_FAILURE_FORMS)


def _launch_step(step) -> tuple[str | None, bool]:
    """Run one launch step under the warmup discipline.
    Returns (error, timed_out): error is the step's own
    refusal for an answered failure; timed_out marks a
    """
    last_setup: str | None = None
    for attempt in range(tunables.value("local_launch_attempts")):
        try:
            error = step()
        except subprocess.TimeoutExpired:
            error = None
        else:
            if error is None or not _setup_failure(error):
                return error, False
            last_setup = error
        if attempt + 1 < tunables.value("local_launch_attempts"):
            time.sleep(LAUNCH_BACKOFF_S[min(attempt, len(LAUNCH_BACKOFF_S) - 1)])
    return last_setup, True


class LocalAdapter:
    """The local venue's contract implementation, bound to
    one repo and one venue module (the lease core's
    local_venue, or a test's fake of it)."""

    name = "local"
    capabilities = AdapterCapabilities(
        collect_is_noop=True, confirmation_reads=tunables.value("local_confirmation_reads"),
        ending_semantics="record-only", resume_form="flag", stop_form="tree-term")
    confirmation_reads = tunables.value("local_confirmation_reads")
    absence_window_s = ABSENCE_WINDOW_S

    def __init__(self, repo=None, venue=None):
        if venue is None:
            venue = _default_venue()
        if repo is None:
            repo = _default_repo()
        self.repo = repo
        self.venue = venue

    # -- target resolution ---------------------------------

    def resolve_target(self, rec: dict) -> dict | None:
        return resolve_target(self.repo, rec, venue=self.venue)

    # -- probe ----------------------------------------------

    def probe(self, target_id: str | None = None, shape: dict | None = None) -> ProbeResult:
        """The lease core's SSH probe, in the shared verdict
        vocabulary: True -> ok, False -> failed, None (no
        target resolves; liveness unverified) -> unknown.
        """
        result = self.venue.probe(self.repo, target_id=target_id, shape=shape)
        if result is None:
            return ProbeResult(live=None, result="unknown", detail="no local target resolves")
        if result:
            return ProbeResult(live=True, result="ok")
        return ProbeResult(live=False, result="failed")

    # -- run reads ------------------------------------------

    def read_run(self, rec: dict, target: dict | None = None) -> RunReading:
        """The container tri-state read (local_venue.
        read_run_state) in the contract's tagged form."""
        reading = self.venue.read_run_state(self.repo, rec, target=target)
        kind = reading.get("reading")
        if kind == "exit":
            return RunReading(
                kind="exit",
                exit_code=reading.get("exit_code"),
                finished_at=reading.get("finished_at"),
                output_tail=reading.get("output_tail", ""))
        if kind in ("running", "absent", "dead"):
            return RunReading(kind=kind)
        return RunReading(kind="unknown")

    def venue_alive(self, rec: dict) -> str:
        """present | absent-confirmed | unknown (the
        contract's aliveness vocabulary) for the venue a
        record belongs to, from the probe for the record's
        """
        result = self.venue.probe_for_record(self.repo, rec)
        if result is None:
            return "unknown"
        return "present" if result else "absent-confirmed"

    # -- transport ------------------------------------------

    def ensure_reachable(self, target: dict | None) -> bool:
        """Whether the target's transport answers, starting
        it first when it is down (local_venue.
        ensure_transport)."""
        return self.venue.ensure_transport(target)

    def exec(self, target: dict, remote: str, input_bytes: bytes | None = None, timeout: int = 90) -> subprocess.CompletedProcess:
        return _ssh(self.venue, self.repo, target, remote, input_bytes=input_bytes, timeout=timeout)

    def put_file(self, target: dict, remote_path: str, data: bytes) -> dict:
        """Ship bytes to a venue path and verify them:
        the chunked verified put (local_upload.put_bytes)
        — byte-range chunks above one chunk, per-chunk
        """
        digest = hashlib.sha256(data).hexdigest()

        def ssh(remote, input_bytes=None, timeout=90):
            return _ssh(self.venue, self.repo, target, remote, input_bytes=input_bytes, timeout=timeout)

        try:
            error = _upload.put_bytes(ssh, remote_path, data, READ_CHUNK_BYTES, tunables.value("local_read_attempts"))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PutFileError(f"upload to {remote_path} did not answer: {exc}") from exc
        if error is not None:
            raise PutFileError(error)
        return {"path": remote_path, "bytes": len(data), "sha256": digest, "verified": True}

    def read_file(self, rec: dict, target: dict, name: str) -> dict:
        """Read one file from the run's venue dir, in the
        pull path's verdict vocabulary: {"status": "ok",
        "data": bytes} when the file stands and its bytes
        """
        run_id = rec.get("run_id")
        if not isinstance(run_id, str) or not _RUN_ID_SAFE.match(run_id):
            return {"status": "unknown", "error": "the record carries no safe run id"}
        parts = Path(name).parts if isinstance(name, str) else ()
        if not name or Path(name).is_absolute() or ".." in parts:
            return {"status": "invalid", "error": f"output name {name!r} is not a run-dir-relative path"}
        remote = (
            f'f="$HOME/runs/{run_id}/{name}"; '
            'if [ -f "$f" ]; then '
            'sz=$(stat -c %s -- "$f") || exit 1; '
            f'if [ "$sz" -le {READ_CHUNK_BYTES} ]; then base64 -w 0 -- "$f"; echo; '
            f'else echo "{_READ_LARGE} $sz"; sha256sum -- "$f"; fi; '
            "else echo __VENUE_ABSENT__; fi"
        )
        try:
            r = _ssh(self.venue, self.repo, target, remote, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"status": "unknown", "error": f"read of {name} did not answer: {exc}"}
        if r.returncode != 0:
            return {"status": "unknown", "error": f"read of {name} failed: {r.stderr.decode(errors='replace').strip()[-200:]}"}
        text = r.stdout.decode(errors="replace").strip()
        if text == "__VENUE_ABSENT__":
            return {"status": "absent"}
        if text.startswith(_READ_LARGE):
            return self._read_file_large(target, run_id, name, text)
        try:
            data = base64.b64decode(text, validate=True)
        except ValueError:
            return {"status": "unknown", "error": f"read of {name} did not decode as the transport's base64 form"}
        return {"status": "ok", "data": data}

    def _read_file_large(self, target: dict, run_id: str, name: str, report: str) -> dict:
        """The large form of read_file: the venue's report
        (the marker line's size, the sha256sum line's
        digest) parsed, the file read in READ_CHUNK_BYTES
        """
        lines = report.splitlines()
        fields = lines[0].split()
        size = None
        digest = ""
        if len(fields) == 2 and len(lines) >= 2:
            try:
                size = int(fields[1])
            except ValueError:
                size = None
            tokens = lines[1].split()
            digest = tokens[0].lower() if tokens else ""
        if (size is None or size <= READ_CHUNK_BYTES or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)):
            return {"status": "unknown",
                    "error": f"read of {name}: the venue's large-file report did not parse: {report[:120]!r}"}
        chunks = []
        offset = 0
        index = 0
        while offset < size:
            want = min(READ_CHUNK_BYTES, size - offset)
            data, error = self._read_chunk(target, run_id, name, index, want)
            if error is not None:
                return {"status": "unknown", "error": f"read of {name} failed at chunk {index}: {error}"}
            chunks.append(data)
            offset += want
            index += 1
        data = b"".join(chunks)
        landed = hashlib.sha256(data).hexdigest()
        if len(data) != size or landed != digest:
            return {"status": "unknown",
                    "error": (f"read of {name} does not verify against the venue's report: "
                              f"{len(data)} bytes / sha256 {landed} against {size} bytes / sha256 {digest}")}
        return {"status": "ok", "data": data}

    def _read_chunk(self, target: dict, run_id: str, name: str, index: int, want: int):
        """One byte-range chunk of a large read, attempted
        tunables.value("local_read_attempts") times (transfer.py's tunables.value("local_part_attempts")
        discipline): each pass must answer, decode, and
        """
        remote = (
            f'f="$HOME/runs/{run_id}/{name}"; '
            f"dd if=\"$f\" bs={READ_CHUNK_BYTES} skip={index} count=1 status=none | base64 -w 0; echo"
        )
        error = "no attempt ran"
        for _ in range(tunables.value("local_read_attempts")):
            try:
                r = _ssh(self.venue, self.repo, target, remote, timeout=90)
            except (OSError, subprocess.TimeoutExpired) as exc:
                error = f"the chunk read did not answer: {exc}"
                continue
            if r.returncode != 0:
                error = f"the chunk read failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
                continue
            try:
                data = base64.b64decode(r.stdout.decode(errors="replace").strip(), validate=True)
            except ValueError:
                error = "the chunk did not decode as the transport's base64 form"
                continue
            if len(data) != want:
                error = f"the chunk carried {len(data)} bytes against the range's {want}"
                continue
            return data, None
        return None, error

    # -- launch ----------------------------------------------

    def launch(self, rec: dict, script: bytes, target: dict, uploads=(), ssh=None, launch_step=None, redrive=False) -> dict:
        """The local launch sequence — the one home of the
        sequence bin/venue-run's local twin used to carry
        (the fan-in deleted the twin): ship the script and
        """
        venue, repo = self.venue, self.repo
        base = f"runs/{rec['run_id']}"
        if ssh is None:
            def ssh(remote, input_bytes=None, timeout=90):  # noqa: F811 — the default binding
                return _ssh(venue, repo, target, remote, input_bytes=input_bytes, timeout=timeout)
        if launch_step is None:
            launch_step = _launch_step

        def clear_stale() -> str | None:
            r = ssh(f"rm -f ~/{base}/exit ~/{base}/.launched ~/{base}/root.pid", timeout=90)
            if r.returncode != 0:
                return f"resume clear of the prior launch's artifacts failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            return None

        # The upload set's content address (local_upload.
        # parts_digest): the staging set every fire of
        # this sealed job shares, keyed by the manifest's
        set_digest, part_digests = _upload.parts_digest(uploads) if uploads else ("", {})
        parts_dir = f"{PARTS_ROOT}/{set_digest}" if uploads else ""

        def mkdir() -> str | None:
            dirs = f"~/{base} ~/{base}/tmp"
            if parts_dir:
                dirs += f" ~/{parts_dir}"
            r = ssh(f"mkdir -p {dirs}", timeout=90)
            if r.returncode != 0:
                return f"venue mkdir failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            return None

        def upload() -> str | None:
            r = ssh(f"cat > ~/{base}/run.sh", input_bytes=script, timeout=90)
            if r.returncode != 0:
                return f"script upload failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            return None

        def make_part(name: str, data: bytes):
            # The part step itself lives with the upload
            # leg (local_upload.part_step); this binding
            # supplies the launch's own coordinates.
            return _upload.part_step(
                ssh, base, parts_dir, name, data, part_digests[name],
                READ_CHUNK_BYTES, tunables.value("local_part_attempts"), tunables.value("local_read_attempts"))


        def launch() -> str | None:
            # Marker-guarded on the venue, exactly as the
            # twin's step: an attempt that timed out
            # client-side may still have started the job,
            share = rec.get("share") or {}
            env_prefix = "TMPDIR=$PWD/tmp "
            # Priced sizings ride (state, -divided, -chunked forms); missing-evidence forms stamp nothing (V5).
            _basis = share.get("basis") or ""
            if share.get("workers") and (_basis == "state" or "-divided" in _basis or "-chunked" in _basis):
                env_prefix += f"GATE_WORKERS={share['workers']} "
            surrogate = rec.get("surrogate") or {}
            if surrogate:
                # The surrogate bridge's launch environment
                # (sync/runner/surrogate_bridge.py), shaped
                # by the record stamp's broker mode: a
                from pathlib import Path

                surrogate_bridge = _bridge

                mode = surrogate.get("mode", "unix-socket-proxy")
                sock_var = surrogate.get("socket_env_var")
                if mode == "env-passthru":
                    value = surrogate_bridge.passthru_socket_value(surrogate)
                    if sock_var and value:
                        env_prefix += f"{sock_var}={value} "
                elif mode != "direct":
                    prox = surrogate_bridge.proxy_url(
                        int(surrogate["port"]),
                        pin_files=_local_pin_files(repo),
                    )
                    if prox:
                        if sock_var:
                            env_prefix += f"{sock_var}=$PWD/{surrogate_bridge.SOCKET_NAME} "
                        env_prefix += (
                            f"HTTPS_PROXY={prox} https_proxy={prox} "
                            f"SSL_CERT_FILE=$PWD/{surrogate_bridge.CA_NAME} "
                            f"REQUESTS_CA_BUNDLE=$PWD/{surrogate_bridge.CA_NAME} "
                            f"CURL_CA_BUNDLE=$PWD/{surrogate_bridge.CA_NAME} "
                        )
            if rec.get("shard_parent"):
                env_prefix += (
                    f"SHARD_PARENT={rec['shard_parent']} "
                    f"SHARD_INDEX={rec['shard_index']} "
                    f"SHARD_COUNT={rec['shard_count']} "
                )
            cmd = (
                f"cd ~/{base} && if [ ! -f .launched ]; then touch .launched; "
                f"nohup bash -c '{env_prefix}bash run.sh > output.log 2>&1 & pid=$!; echo $pid > root.pid; wait $pid; echo $? > exit' "
                ">/dev/null 2>&1 & fi; "
                "for i in 1 2 3 4 5 6 7 8 9 10; do [ -s root.pid ] && break; sleep 1; done; "
                "echo launched; cat root.pid 2>/dev/null || true")
            r = ssh(cmd, timeout=90)
            if r.returncode != 0 or b"launched" not in r.stdout:
                return f"launch failed: {r.stderr.decode(errors='replace').strip()[-200:]}"
            for line in r.stdout.decode(errors="replace").splitlines():
                text = line.strip()
                if text.isdigit():
                    rec["root_pid"] = int(text)
                    break
            return None

        steps = [clear_stale] if redrive else []
        steps += [mkdir, upload]
        steps += [make_part(name, data) for name, data in uploads]
        steps.append(launch)
        for step in steps:
            try:
                err, timed_out = launch_step(step)
            except OSError as exc:
                return {"launched": False, "error": f"venue unreachable: {exc}", "root_pid": rec.get("root_pid"), "launched_marker": False}
            if timed_out:
                warmup = (f"venue warmup: launch timed out on all {tunables.value("local_launch_attempts")} attempts; "
                          "the transport was still warming and the venue was not reached — "
                          "the dispatch may be retried")
                if err is not None:
                    warmup += f" — last attempt: {err}"
                return {"launched": False, "error": warmup,
                        "root_pid": rec.get("root_pid"), "launched_marker": False}
            if err is not None:
                return {"launched": False, "error": err, "root_pid": rec.get("root_pid"), "launched_marker": False}
        return {"launched": True, "error": None, "root_pid": rec.get("root_pid"), "launched_marker": True}

    def confirm_launch(self, rec: dict, target: dict | None = None) -> dict:
        """The launch-footprint verdict over the run's venue
        dir, in the sweep's vocabulary: "footprint" (the
        launch landed — the .launched marker, a root.pid, or
        """
        run_id = rec.get("run_id")
        if not isinstance(run_id, str) or not _RUN_ID_SAFE.match(run_id):
            return {"verdict": "unknown", "root_pid": None}
        if target is None:
            target = self.resolve_target(rec)
        if target is None:
            return {"verdict": "unknown", "root_pid": None}
        remote = (
            f'd="$HOME/runs/{run_id}"; '
            'if [ -f "$d/exit" ]; then echo KIND=exit; '
            'echo "CODE=$(cat "$d/exit" 2>/dev/null)"; '
            'echo "PID=$(cat "$d/root.pid" 2>/dev/null)"; '
            'elif [ -f "$d/.launched" ] || [ -s "$d/root.pid" ]; then echo KIND=footprint; '
            'echo "PID=$(cat "$d/root.pid" 2>/dev/null)"; '
            "else echo KIND=absent; fi"
        )
        try:
            r = _ssh(self.venue, self.repo, target, remote, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            return {"verdict": "unknown", "root_pid": None}
        if r.returncode != 0:
            return {"verdict": "unknown", "root_pid": None}
        lines = r.stdout.decode(errors="replace").splitlines()
        if not lines:
            return {"verdict": "unknown", "root_pid": None}
        fields = {}
        for line in lines[1:]:
            key, sep, value = line.partition("=")
            if sep:
                fields[key] = value.strip()
        pid = None
        try:
            pid = int(fields["PID"]) if fields.get("PID") else None
        except ValueError:
            pid = None
        if lines[0] == "KIND=exit":
            out = {"verdict": "footprint", "root_pid": pid}
            try:
                out["exit_code"] = int(fields["CODE"])
            except (KeyError, ValueError):
                pass
            return out
        if lines[0] == "KIND=footprint":
            return {"verdict": "footprint", "root_pid": pid}
        if lines[0] == "KIND=absent":
            return {"verdict": "absent", "root_pid": None}
        return {"verdict": "unknown", "root_pid": None}

    def stop_run(self, rec: dict, target: dict | None = None) -> dict:
        """The operator stop (stop_form "tree-term"): the
        leaf local_stop.py carries the act."""
        try:
            from . import local_stop
        except (ImportError, ValueError):
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "venue_local_stop", Path(__file__).with_name("local_stop.py"))
            local_stop = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(local_stop)
        return local_stop.stop_run(self, rec, target)
