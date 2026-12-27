#!/usr/bin/env python3
"""The Colab implementation of the venue adapter contract
(venue unification plan, W2): transport + reads only, wrapping
the existing legs — keepalive.bind_probe, reader, pull,
transfer, the cli funnel — with no behavior change to the legs
themselves. The core owns record birth, accounting, freshness,
contention, and settlement; this module answers venue questions
in the contract's verdict vocabulary.

The verdict legs speak the contract's types
(adapter_contract.py): probe returns ProbeResult (its
as_dict is the {live, result, detail} wire the lease's own
bind_probe already speaks), read_run returns RunReading,
and venue_alive returns the aliveness verdict string. The
transport legs (stat / fetch / exec / put_file) keep the
wrapped legs' own receipt shapes — their consumers are
pull's, and the shapes are the legs'.

One deliberate verdict extension over bind_probe: a probe whose
exec timed out ("busy") consults the session's liveness /
approval state before the timeout collapses to busy — an open
approval-outstanding episode for the session's host means the
route, not the kernel, is what did not answer, and the verdict
is "route-blocked" with the episode named (specimen: two
dispatches died at run-dir creation while every probe read
"kernel executing" and the liveness record already carried
the approval episode).
"""

import hashlib
import sys
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import pull, reader
from .adapter_contract import AdapterCapabilities, ProbeResult, RunReading
from .foundation import REPO, colab, lease, transfer
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
# The reader exec's own poll budget, the sweep's standing
# default (VENUE_RUN_POLL_TIMEOUT_S's fallback in sweep.py).
POLL_TIMEOUT_S = 300


def _target_parts(target) -> tuple[str | None, str | None]:
    """(session, host) from a probe target: a session name, a
    lease record, or a run record (its launch session is the
    binding its launch landed on)."""
    if isinstance(target, str):
        return target, None
    if isinstance(target, dict):
        session = target.get("session") or target.get("launch_session")
        return session, target.get("host")
    return None, None


class ColabAdapter:
    """The Colab venue adapter. Handles default to the runner
    foundation's funnel / lease / transfer bindings; tests and
    the fan-in wiring inject fakes through the constructor."""

    name = "colab"
    venue = "colab"
    capabilities = AdapterCapabilities(
        collect_is_noop=False, confirmation_reads=1,
        ending_semantics="stop-runtime", resume_form="flag", stop_form="session-stop")

    def __init__(self, colab_fn=None, repo=None, lease_pkg=None, transfer_mod=None, reader_mod=None, pull_mod=None):
        self.colab = colab_fn if colab_fn is not None else colab
        self.repo = Path(repo) if repo is not None else REPO
        self.lease = lease_pkg if lease_pkg is not None else lease
        self.transfer = transfer_mod if transfer_mod is not None else transfer
        self.reader = reader_mod if reader_mod is not None else reader
        self.pull = pull_mod if pull_mod is not None else pull

    # ------------------------------------------------ probe

    def probe(self, target) -> ProbeResult:
        """One bind verdict in the unified vocabulary:
        ProbeResult with result ok | busy | failed |
        route-blocked. Wraps keepalive.bind_probe; only the
        timeout collapse is intercepted — a "busy" probe whose
        session carries an open approval-outstanding episode
        for its host is route-blocked, never busy, and the
        episode is named in the detail. Never raises (the leg
        never raises; the episode read is best-effort)."""
        session, host = _target_parts(target)
        if not session:
            return ProbeResult(live=False, result="failed", detail="probe target names no session")
        verdict = self.lease.bind_probe(self.colab, self.repo, session)
        out = ProbeResult(
            live=bool(verdict.get("live")),
            result=verdict.get("result"),
            detail=verdict.get("detail") or "",
        )
        if out.result != "busy":
            return out
        episode = self._approval_episode(session, host)
        if episode is None:
            return out
        return ProbeResult(live=False, result="route-blocked", detail=episode)

    def ensure_reachable(self, target) -> ProbeResult:
        """The launch path's reachability guarantee is the
        probe verdict itself (the adoption-liveness cure: a
        launch binds only on a channel that answered, or one
        whose silence is a busy kernel — never on a blocked
        route)."""
        return self.probe(target)

    def _approval_episode(self, session: str, host: str | None) -> str | None:
        """The open episode for this session's host, from the
        two records the liveness checker itself reads: the
        session's liveness file (var/liveness-<session>.json,
        its "open" episodes) and the approval-gate state
        (bin/venue-liveness's gate_state_path:
        hosts[host].contact_ok falsy) keyed by the host on the
        lease record. Approval wording keys on the gate
        state's card_pending_since stamp; a closed latch with
        no card recorded reads contact-unlatched, machinery
        state, while the route-blocked verdict stands.
        Returns a detail string naming the episode, or None.
        Best-effort: an unreadable record is no evidence
        either way."""
        var = self.lease.foundation.var_dir(self.repo)
        try:
            state = json.loads((var / f"liveness-{session}.json").read_text())
        except (OSError, ValueError):
            state = None
        if isinstance(state, dict):
            open_eps = state.get("open")
            if isinstance(open_eps, dict) and "approval-outstanding" in open_eps:
                entry = open_eps["approval-outstanding"]
                if isinstance(entry, dict):
                    detail = entry.get("detail") or ""
                    since = entry.get("since") or ""
                    return f"approval-outstanding: {detail}".strip() if detail else f"approval-outstanding episode open since {since} (session {session})"
                return f"approval-outstanding: {entry}"
            if isinstance(open_eps, dict) and "contact-unlatched" in open_eps:
                entry = open_eps["contact-unlatched"]
                if isinstance(entry, dict):
                    detail = entry.get("detail") or ""
                    since = entry.get("since") or ""
                    return f"contact-unlatched: {detail}".strip() if detail else f"contact-unlatched episode open since {since} (session {session})"
                return f"contact-unlatched: {entry}"
        if host is None:
            host = self._lease_host(session)
        if not host:
            return None
        gate = self._gate_state()
        hosts = gate.get("hosts") if isinstance(gate, dict) else None
        meta = hosts.get(host) if isinstance(hosts, dict) else None
        if isinstance(meta, dict) and not meta.get("contact_ok"):
            first_seen = meta.get("first_seen") or ""
            episode = f"{host}|{first_seen}" if first_seen else host
            if meta.get("card_pending_since"):
                return f"approval-outstanding: approval outstanding for host {host} (session {session}); episode {episode}"
            detail = f"contact-unlatched: contact latch unproven for host {host} (session {session}); the latch opens on an ok kernel pulse stamp or the gate's hourly probe pass"
            if first_seen:
                detail += f"; episode {episode}"
            return detail
        return None

    def _lease_host(self, session: str) -> str | None:
        """The host stamped on the session's lease record —
        the key the approval gate is keyed by."""
        var = self.lease.foundation.var_dir(self.repo)
        try:
            rec = json.loads((var / f"lease-{session}.json").read_text())
        except (OSError, ValueError):
            return None
        host = rec.get("host") if isinstance(rec, dict) else None
        return host if isinstance(host, str) and host else None

    @staticmethod
    def _gate_state() -> dict:
        """The approval-gate state the liveness checker uses
        (bin/venue-liveness's gate_state_path, mirrored: the
        VENUE_LIVENESS_GATE_STATE env override, else the hooks
        state file)."""
        env = env_home.get("VENUE_LIVENESS_GATE_STATE")
        path = Path(env) if env else Path.home() / "hooks" / "state" / "colab-lease-approval.json"
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------ reads

    def read_run(self, rec: dict, outputs=None, poll_timeout: int = POLL_TIMEOUT_S) -> RunReading:
        """One reader pass over the run's launch session,
        mapped to the contract's RunReading:

        - exit — the reader's exit_stamp is the payload's
          own code, carried as exit_code with the job log
          tail. finished_at stays None: the Colab reader
          reports no exit-file mtime (the local reader's
          source); the core stamps completion time at
          finalize, as the poll path already does.
        - running — a footprint: job pids, a checkpoint, or
          a job log tail (the sweep's launch-reading test).
        - absent — a readable pass with no footprint at all:
          the launch provably never landed / left nothing.
        - unknown — the pass itself could not be read: a
          timeout or an unparseable answer is a lost
          response, never a proven negative; and a record
          carrying no session/remote_out has nothing to read.
        """
        session = rec.get("launch_session") or rec.get("session")
        remote_out = rec.get("remote_out")
        if not session or not remote_out:
            return RunReading(kind="unknown")
        names = list(outputs) if outputs is not None else list(rec.get("outputs") or [])
        reader_path = self.reader.write_reader(str(rec.get("run_id") or "adapter-read"), remote_out, names)
        state, _err = self.reader.read_reader(session, reader_path, poll_timeout)
        if state is None:
            return RunReading(kind="unknown")
        if state.get("exit_stamp") is not None:
            return RunReading(
                kind="exit",
                exit_code=state["exit_stamp"],
                output_tail="\n".join(state.get("job_log_tail") or []),
            )
        if state.get("job_pids") or state.get("checkpoint") or state.get("job_log_tail"):
            return RunReading(kind="running")
        return RunReading(kind="absent")

    def stat_outputs(self, session: str, remote_out: str, names, run_id: str = "adapter-stat", poll_timeout: int = POLL_TIMEOUT_S) -> dict | None:
        """The reader-stat leg pull's change detection rides:
        {name: {size, mtime} | None} for the declared outputs
        in the run's out dir, or None when the stat pass itself
        produced no evidence (an unreadable poll proves
        nothing about the files)."""
        reader_path = self.reader.write_reader(run_id, remote_out, list(names))
        state, _err = self.reader.read_reader(session, reader_path, poll_timeout)
        if state is None:
            return None
        return state.get("outputs") or {}

    def stat_root(self, session: str, names, started_epoch: float | None = None) -> list:
        """The /content misplaced probe (pull.misplaced_outputs):
        where the named outputs actually sit at the payload's
        cwd root, [{name, path, bytes, mtime, fresh}] for the
        ones present; [] when none do or the probe failed —
        the probe never breaks a finalize, and this wrap keeps
        that rule."""
        return self.pull.misplaced_outputs(session, list(names), started_epoch)

    def fetch(self, session: str, remote_path: str, dest, size: int | None = None) -> dict:
        """One verified download through pull's legs: above
        the single-file ceiling, transfer.chunked_download
        (32 MB parts, whole-file SHA-256 verified); below it,
        the funnel's plain download, certified only by a
        landed size that agrees with the reader's stat when
        one is given (pull truthfulness). Returns a receipt
        {ok, route, path, bytes, sha256}; a failed fetch is a
        receipt with ok False, never an exception."""
        dest = Path(dest)
        if size is not None and size > self.pull.SINGLE_FILE_CEILING_BYTES:
            res = self.transfer.chunked_download(session, remote_path, dest)
            return {
                "ok": bool(res.get("ok")),
                "route": "chunked",
                "path": str(dest),
                "bytes": res.get("bytes"),
                "sha256": res.get("sha256"),
                "stage": res.get("stage"),
            }
        remote = remote_path if remote_path.startswith("/") else f"/content/{remote_path}"
        try:
            self.colab("download", "-s", session, remote, str(dest), timeout=600)
        except subprocess.TimeoutExpired:
            return {"ok": False, "route": "single", "path": str(dest), "error": "download timed out"}
        except (SystemExit, OSError) as exc:
            return {"ok": False, "route": "single", "path": str(dest), "error": f"{type(exc).__name__}: {exc}"}
        if not dest.exists():
            return {"ok": False, "route": "single", "path": str(dest), "error": "download landed no file"}
        landed = dest.stat().st_size
        if size is not None and landed != size:
            return {
                "ok": False,
                "route": "single",
                "path": str(dest),
                "bytes": landed,
                "error": f"landed {landed} bytes against a remote size of {size}",
            }
        return {
            "ok": True,
            "route": "single",
            "path": str(dest),
            "bytes": landed,
            "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
        }

    # ------------------------------------------------ aliveness

    def venue_alive(self, rec: dict) -> str:
        """The session's aliveness verdict (present |
        absent-confirmed | unknown); aliveness_reading
        carries the same verdict with its evidence."""
        return self.aliveness_reading(rec)["state"]

    def aliveness_reading(self, rec: dict) -> dict:
        """The session's aliveness in the contract's three
        states, over the lease core's own evidence: live-list
        membership plus the absence-stamp rule.

        - present — the launch session is in the live list.
        - absent-confirmed — not in the list, and the shared
          absence stamp's first observation stands at least
          ABSENT_CONFIRM_S in the past.
        - unknown — the list itself was unreadable (no caller
          may act on a list it could not read), or the absence
          is still inside its confirmation window.

        A pure read: the sweep's census pass owns the stamp's
        writes (first-absent stamping, live-sighting clears);
        this answers from the stamp as it stands."""
        session = rec.get("launch_session") or rec.get("session")
        if not session:
            return {"state": "unknown", "session": None, "absent_since": None}
        live = self.lease.live_sessions(self.colab, self.repo)
        if live is None:
            return {"state": "unknown", "session": session, "absent_since": None}
        names = {entry.get("session") for entry in live if isinstance(entry, dict)}
        if session in names:
            return {"state": "present", "session": session, "absent_since": None}
        since = self.lease.absent_since(self.repo, session)
        if since is not None:
            age = (datetime.now(timezone.utc) - since).total_seconds()
            if age >= self.lease.ABSENT_CONFIRM_S:
                return {"state": "absent-confirmed", "session": session, "absent_since": since.isoformat()}
        return {
            "state": "unknown",
            "session": session,
            "absent_since": since.isoformat() if since is not None else None,
        }

    # ------------------------------------------------ stop

    def stop_run(self, rec: dict, target=None) -> dict:
        """The operator stop (stop_form "session-stop"): the
        run's session runtime is stopped through the lease's
        stop_session_safe — the broker verdict's one stop
        form, whose verdict is verified against the
        server-side listing, never assumed from the call.
        The session resolves as every other leg resolves it:
        the launch session the record's launch landed on,
        else the record's session. No session resolves: no
        stop stands. The record is untouched — the core
        settles it from the verdict."""
        session = rec.get("launch_session") or rec.get("session")
        if not session:
            return {"stopped": False, "form": "session-stop",
                    "detail": "the record names no session to stop"}
        verdict = self.lease.stop_session_safe(self.colab, session)
        if verdict in ("stopped", "unassigned-fallback"):
            return {"stopped": True, "form": "session-stop", "session": session,
                    "detail": f"session {session}: {verdict}"}
        return {"stopped": False, "form": "session-stop", "session": session,
                "detail": f"session {session}: {verdict}"}

    # ------------------------------------------------ channel

    def exec(self, session: str, code, timeout: int = 600, remote_timeout: int = 120):
        """One bounded exec through the funnel: a file rides
        colab exec -f (the reader's own form); a code string
        rides transfer's exec leg, which stages and runs it
        through the same funnel. Returns the CompletedProcess;
        a timeout raises as the funnel raises — the caller
        owns its budget, as every existing leg's caller does."""
        if isinstance(code, (str, os.PathLike)) and Path(code).is_file():
            return self.colab("exec", "-s", session, "--timeout", str(remote_timeout), "-f", str(code), timeout=timeout)
        return self.transfer._exec_file(session, str(code), timeout=timeout)

    def put_file(self, session: str, local, remote_name: str, staging_token: str | None = None) -> dict:
        """One verified upload: transfer.chunked_upload — the
        route launch's own large-file leg — whose per-part and
        whole-file SHA-256 verification is the receipt's
        proof. Returns {ok, route, remote_name, transfer} with
        the transfer's own verdict dict carried as the detail."""
        up = self.transfer.chunked_upload(session, Path(local), remote_name, staging_token=staging_token)
        return {
            "ok": bool(up.get("ok")),
            "route": "chunked",
            "remote_name": remote_name,
            "transfer": up,
        }
