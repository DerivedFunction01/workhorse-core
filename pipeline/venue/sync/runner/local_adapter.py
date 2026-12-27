#!/usr/bin/env python3
"""The local venue's adapter (venue-unification plan, W3):
the contract surface for the local venues, wrapping the
lease core's local legs (sync/lease's local_venue) and the
launch sequence extracted from bin/venue-run's local twin.

The contract's shape types (ProbeResult, RunReading,
AdapterCapabilities) are adapter_contract.py's, loaded
below: package-relative in package context, by file path
when this module is itself loaded by path — the types are
the contract's, in both load forms.

Policy declarations (the contract's adapter-declared fields):
- CONFIRMATION_READS = 2: an exit verdict is believed only
  on a second agreeing read. The double-read itself stays
  in the attach consumer (local_attach) for now; this is
  the adapter's declared policy, not a second implementation.
- ABSENCE_WINDOW_S = None: venue_alive carries no absence
  window on local — one resolved reading is the verdict,
  where Colab's census confirms absence across a window.

Target resolution has ONE home here: resolve_target. The
lease core's local_venue.run_target and the attach leaf's
local_attach.record_target both delegate to it; the chain's
primitives (venue_target / shape_target) stay in the lease
core, and a caller that holds its own venue module (a test's
fake, the attach seams) passes it in.

This module is loadable two ways: as a runner package
module (its production form), and by file path (the lease
core's delegation loads it so) — so its top level is
stdlib-only and the package handles (foundation's REPO and
lease) resolve lazily, inside _default_venue().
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
    core's delegation form, where no package context
    exists. adapter_contract is stdlib-only, so both loads
    are safe; every consumer duck-types the shapes, so the
    two load forms never need class identity."""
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
    load forms never need identity."""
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


CONFIRMATION_READS = 2
ABSENCE_WINDOW_S = None

# The launch warmup discipline, carried verbatim from
# bin/venue-run's local twin (launch-path plan, Step 3): a
# launch step that times out retries with bounded backoff
# inside the same fire; only a step that times out on every
# attempt refuses, and its refusal names the warmup.
LAUNCH_ATTEMPTS = 3
LAUNCH_BACKOFF_S = (10, 30)

_RUN_ID_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# The read form's size discipline (sync/transfer.py's
# chunked-download discipline, ported to the SSH channel):
# a file that fits one chunk rides one base64 pass, exactly
# as reads always have; a larger file is first reported by
# the venue with its size and SHA-256, then read in
# byte-range chunks — each chunk attempted READ_ATTEMPTS
# times and length-checked, the assembly verified whole
# against the venue's report before it reads ok. The chunk
# is 8 MiB, not transfer.py's 32 MB: the Colab ceiling is a
# file-API size limit, the local ceiling is one 90 s SSH
# pass over a channel measured under ~1.6 MB/s — 8 MiB raw
# (~11 MB of base64) fits a pass with wide margin where the
# specimen's 46 MB single pass did not answer at all.
READ_CHUNK_BYTES = 8 * 1024 * 1024
READ_ATTEMPTS = 3
_READ_LARGE = "__VENUE_LARGE__"

# The upload leg's part discipline (sync/transfer.py's
# PART_ATTEMPTS, ported): a launch's manifest uploads
# are parts of the job's sealed input set, and a part
# whose transfer resets mid-sequence is retried at
# the part grain, PART_ATTEMPTS times, inside the
# fire — and resumed across fires from the venue-side
# staging set the parts' content address names
# (local_upload.parts_digest): the runs-parts/<digest>/
# directory under the venue home holds each part under
# its name, verified by SHA-256 before it is ever
# skipped or copied into a run dir.
PART_ATTEMPTS = 3
PARTS_ROOT = "runs-parts"


class PutFileError(Exception):
    """A put_file upload or its read-back verification
    failed: the bytes on the venue are not proven to be the
    bytes sent, so no receipt is issued."""


def _default_venue():
    """The lease core's local_venue module, resolved lazily:
    the runner package's foundation handle in package
    context; outside it, the lease package already loaded
    in this process (the path-load contexts are all
    lease-initiated: the lease core's own delegation, and
    the entry, which loads the lease package before this
    leaf). Roots come from the spine or a loaded package,
    never from climbing this file's path."""
    try:
        from .foundation import lease

        return lease.local_venue
    except ImportError:
        import sys

        lease_pkg = sys.modules.get("lease")
        if lease_pkg is None:
            raise
        return lease_pkg.local_venue


def _default_repo():
    """The venue tree root from the spine: the runner
    foundation's REPO — directly in package context, or
    from the loaded runner package when this module is
    loaded by path in a process that carries it (the
    entry). Every in-tree construction passes repo
    explicitly; this default is the defensive form."""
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
    no longer resolves — a record written before its target
    was renamed or the venue split — falls through to the
    same legs rather than ending the chain: the record's
    shape binding names the machine it ran on."""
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
# exchange died, the peer closed at setup). A step that
# fails this way did not run venue-side, so repeating it
# is safe — it belongs to the warmup, not to the step's
# own verdicts.


def _setup_failure(error: str | None) -> bool:
    return error is not None and any(form in error for form in SETUP_FAILURE_FORMS)


def _launch_step(step) -> tuple[str | None, bool]:
    """Run one launch step under the warmup discipline.
    Returns (error, timed_out): error is the step's own
    refusal for an answered failure; timed_out marks a
    step that never got through on any attempt — a pass
    that timed out, or a connection that failed at
    setup (the step's last error rides along so the
    refusal names it). OSError propagates — it is not
    the warmup signature."""
    last_setup: str | None = None
    for attempt in range(LAUNCH_ATTEMPTS):
        try:
            error = step()
        except subprocess.TimeoutExpired:
            error = None
        else:
            if error is None or not _setup_failure(error):
                return error, False
            last_setup = error
        if attempt + 1 < LAUNCH_ATTEMPTS:
            time.sleep(LAUNCH_BACKOFF_S[min(attempt, len(LAUNCH_BACKOFF_S) - 1)])
    return last_setup, True


class LocalAdapter:
    """The local venue's contract implementation, bound to
    one repo and one venue module (the lease core's
    local_venue, or a test's fake of it)."""

    name = "local"
    capabilities = AdapterCapabilities(
        collect_is_noop=True, confirmation_reads=CONFIRMATION_READS,
        ending_semantics="record-only", resume_form="flag", stop_form="tree-term")
    confirmation_reads = CONFIRMATION_READS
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
        The local probe emits ok / failed / unknown only —
        route-blocked is a Colab-side verdict (an egress
        approval), a distinction SSH to a local target
        cannot make."""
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
        own machine. No absence window on local
        (ABSENCE_WINDOW_S is None): one resolved probe is
        the verdict — False is "absent-confirmed", the
        unreachable-or-unconfigured None is "unknown",
        never a verdict."""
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
        attempts, and a read-back `sha256sum` of the
        landed file that must match the sent bytes'
        digest. Returns the verified receipt {path,
        bytes, sha256, verified: True}; any failure —
        a chunk's attempts exhausted, the read-back
        failing, a digest mismatch — raises PutFileError
        and issues no receipt. The launch sequence's
        part steps ride the same verb through the
        launch's own ssh binding (launch(), below)."""
        digest = hashlib.sha256(data).hexdigest()

        def ssh(remote, input_bytes=None, timeout=90):
            return _ssh(self.venue, self.repo, target, remote, input_bytes=input_bytes, timeout=timeout)

        try:
            error = _upload.put_bytes(ssh, remote_path, data, READ_CHUNK_BYTES, READ_ATTEMPTS)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PutFileError(f"upload to {remote_path} did not answer: {exc}") from exc
        if error is not None:
            raise PutFileError(error)
        return {"path": remote_path, "bytes": len(data), "sha256": digest, "verified": True}

    def read_file(self, rec: dict, target: dict, name: str) -> dict:
        """Read one file from the run's venue dir, in the
        pull path's verdict vocabulary: {"status": "ok",
        "data": bytes} when the file stands and its bytes
        arrived whole; {"status": "absent"} when a readable
        pass proves no such file stands; {"status":
        "unknown", "error": ...} when the pass itself could
        not be read — an unreadable channel is never an
        absence. The bytes ride base64: the SSH channel's
        stdout is the file's only road home, and a declared
        output is binary-arbitrary, so the text form is the
        transport's, decoded here or the read is unknown.
        A name that is absolute or climbs out of the run
        dir is "invalid" — a manifest defect, named apart
        from both absence and channel failure.

        Two wire forms, one verdict vocabulary: a file at
        or under READ_CHUNK_BYTES rides the single base64
        pass above, exactly as reads always have; a larger
        file is reported by that same pass with its size
        and SHA-256 and then read in byte-range chunks
        (_read_file_large) — a declared output's size alone
        must not make it unpullable, which the single pass
        did: the specimen's 90 MB output timed the 90 s
        pass out, and its 46 MB checkpoint form already
        had. A file that changes under the read (a growing
        checkpoint output) fails the large form's whole-
        file verification and reads unknown — the pull
        legs' next cadence is its retry, never a truncated
        ok."""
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
        ranges, and the assembly verified whole — size and
        SHA-256 against the report — before it reads ok.
        Any failure is "unknown" with its error: an
        unparseable report, a chunk that cannot be read
        whole in its attempts, an assembly that disagrees
        with the report (the file moved under the read).
        A partial or disagreeing read is never ok, and
        never absent."""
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
        READ_ATTEMPTS times (transfer.py's PART_ATTEMPTS
        discipline): each pass must answer, decode, and
        carry exactly the range's length — a short or
        garbled pass is a failed attempt, retried, never
        assembled. Returns (data, None) on a whole chunk,
        (None, error) when every attempt failed."""
        remote = (
            f'f="$HOME/runs/{run_id}/{name}"; '
            f"dd if=\"$f\" bs={READ_CHUNK_BYTES} skip={index} count=1 status=none | base64 -w 0; echo"
        )
        error = "no attempt ran"
        for _ in range(READ_ATTEMPTS):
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
        launch it detached on the venue, each step under
        the warmup discipline — a step that answered is
        never repeated, so a retry resumes the sequence
        where the timeout fell. The manifest's uploads ride
        as their own steps, between the script upload and
        the launch, each staged under its basename in the
        run dir — as parts (make_part): staged first into
        the upload set's content-addressed set under
        the runs-parts set, verified there by SHA-256, and
        copied into the run dir, so a part a prior fire
        already landed moves no payload bytes in this one.

        A re-drive (redrive=True — a --resume of an
        existing run) prepends one step: the prior launch's
        own artifacts (the exit file, the .launched guard,
        root.pid) are cleared, so the launch step's marker
        guard passes and the job starts afresh in its
        existing run dir; without the clear, the guard
        would answer "launched" over the old run and start
        nothing. Only the launch sequence's own artifacts
        are cleared — the job's outputs in the dir are the
        job's business, as on the Colab form's re-drive
        into its remote run dir.

        The receipt carries the launch's stamp facts:
        {launched, error, root_pid, launched_marker} —
        root_pid is also stamped on the record;
        launched_marker names the venue-side .launched
        guard the launch step sets.

        ssh / launch_step inject the step primitives
        (ssh(remote, input_bytes=None, timeout=90) ->
        CompletedProcess; launch_step(step) -> (error,
        timed_out)): the dispatch entry hands in its own
        _ssh / _launch_step bindings, so the primitives the
        envelope launch also consumes stay the bindings
        every caller shares; the defaults are this module's
        own forms."""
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
        # ordered (name, digest) lines.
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
                READ_CHUNK_BYTES, PART_ATTEMPTS, READ_ATTEMPTS)


        def launch() -> str | None:
            # Marker-guarded on the venue, exactly as the
            # twin's step: an attempt that timed out
            # client-side may still have started the job,
            # and the retry must confirm that launch — the
            # guard answers "launched" without starting a
            # second copy. The job starts in the background
            # so its pid is stamped to root.pid before the
            # wrapper waits on it; output.log is the job's
            # redirected output, and the exit file lands
            # only when the job finishes. The launch
            # environment: TMPDIR names the run dir's own
            # tmp subdir (a default a job's script may
            # override), and GATE_WORKERS rides from the
            # record's share when the venue-state surface
            # sized it at dispatch; a shard's coordinates
            # ride from its record likewise.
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
                # unix-socket-proxy stamp carries the
                # bridged auth-daemon socket in the run dir under
                # the broker's registered socket variable
                # (the stamp's socket_env_var — the name is
                # registry data, never a constant here), the
                # egress proxy retargeted at the bridged
                # port, and the CA variables at the bundle
                # the dispatch staged; an env-passthru stamp
                # passes the dispatch environment's own
                # value under that variable through; a
                # direct stamp stamps nothing. The proxy URL
                # is computed here, in the dispatch process
                # — it never rides the record. A stamp with
                # no mode predates broker stamps and reads
                # as the socket-proxy form it was launched
                # under.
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
                        pin_files=[
                            Path.home() / "workspace" / ".local-fwd.env",
                            Path.home() / "workspace" / ".local-fwd-local-aux.env",
                        ],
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
                warmup = (f"venue warmup: launch timed out on all {LAUNCH_ATTEMPTS} attempts; "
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
        an exit file), "absent" (a readable pass with no
        footprint at all), or "unknown" (the pass itself
        could not be read — never a verdict). Carries the
        root pid when the stamp landed, and the exit code
        when the run already finished."""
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
