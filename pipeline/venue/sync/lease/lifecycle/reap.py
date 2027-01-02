import contextlib
import sys
import dataclasses
import fcntl
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ..core import foundation, records, spend
from ..access import access, grants
from ..sessions import sessions, keepalive, renewal, identity
from ..state import listeners, orphans
from . import endings, lease_stop, lifecycle, local_venue
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# --- Cycle budget ---------------------------------------------------------------
# Local why: the hook bounds a reap pass at 420 s and kills the
# wait; the pass itself carried no budget, so at peak channel load



def _budget_s() -> float:
    return tunables.value("reap_budget_s")


# --- Approval-gate scope -------------------------------------------------------
# The reaper hook's approval gate (initiation-time approval plan,
# Step 4) tracks tunnel hosts with no proven contact as pending:

_HOST_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclasses.dataclass(frozen=True)
class GateScope:
    """One pass's approval-gate scope: the tunnel hosts with no
    proven contact (pending) and the subset whose hourly probe
    is due on this pass (probe)."""

    pending_hosts: frozenset = frozenset()
    probe_hosts: frozenset = frozenset()

    def __post_init__(self):
        for host in (*self.pending_hosts, *self.probe_hosts):
            if not isinstance(host, str) or not _HOST_TOKEN.match(host):
                raise ValueError(f"malformed gate host token: {host!r}")
        extra = self.probe_hosts - self.pending_hosts
        if extra:
            raise ValueError(f"gate probe hosts not pending: {sorted(extra)}")


def parse_gate_scope(pending_csv: str | None, probe_csv: str | None) -> GateScope:
    """Parse the reap command line's comma-separated gate host
    lists. None (flag absent) and an empty value both parse to
    the empty set; a malformed token raises ValueError."""

    def tokens(csv: str | None) -> frozenset:
        if csv is None:
            return frozenset()
        return frozenset(tok.strip() for tok in csv.split(",") if tok.strip())

    return GateScope(pending_hosts=tokens(pending_csv), probe_hosts=tokens(probe_csv))


class _CycleBudget:
    """One pass's monotonic budget. `check` is the furniture
    gate: True while time remains; on exhaustion it records the
    skipped item's name and returns False, so a skip is always
    """

    def __init__(self, budget_s: float):
        self.budget_s = budget_s
        self._started = time.monotonic()
        self.skipped: list[str] = []

    def remaining(self) -> float:
        return self.budget_s - (time.monotonic() - self._started)

    def check(self, what: str) -> bool:
        if self.remaining() > 0:
            return True
        self.skipped.append(what)
        return False

    def report(self) -> dict:
        return {"budget_s": self.budget_s, "spent_s": round(time.monotonic() - self._started, 1), "skipped": self.skipped}


def _reap_lifecycle(colab, repo: Path, cfg: dict, rec: dict, grant: dict | None, now_dt: datetime, state: str, diag: dict, scoped: bool = False) -> tuple[dict, bool]:
    """One record's lifecycle legs, given its state verdict:
    the pre-two-tier reap logic (hard deadline, idle shutdown,
    death-clearing, renewal) plus grant-expiry enforcement for
    """
    stop = lease_stop.current(repo)
    if stop is not None and stop["level"] == "kill" and (rec.get("venue") or foundation.VENUE) != "local":
        # The kill broadcast leg: every cycle re-runs the release
        # while the stop stands, so a lease minted in a race is
        # released next pass; release is idempotent, duplicates harmless.
        out = endings.release(colab, repo, reason="kill-stop", session=rec["session"], now_dt=now_dt)
        return out, out.get("action") != "released"
    if state == "unknown":
        return {"action": "kept-unknown", "session": rec["session"], "read_error": diag.get("read_error"), "attempts": diag.get("attempts")}, False
    if state == "absent":
        if not scoped and rec.get("renew") and not rec.get("standing") and now_dt < foundation.parse_dt(rec["deadline"]):
            # Window lease whose session died mid-window: renew it
            # instead of clearing (lease-extension plan). A failed
            # renewal keeps the record — the next cycle retries, and
            renewed = renewal._attempt_renewal(colab, repo, cfg, rec, state, now_dt)
            if renewed is not None:
                foundation.clear_absent_stamp(repo, rec["session"])
                return {"action": "renewed", "session": rec["session"], **renewed}, False
            return {"action": "renewal-failed", "session": rec["session"]}, False
        # Deletion needs the absence confirmed across passes: a
        # single absent read is as often the session list's
        # flicker as the runtime's death (adopted
        since = foundation.absent_since(repo, rec["session"])
        if since is None or (now_dt - since).total_seconds() < foundation.absent_confirm_s():
            foundation.stamp_absent(repo, rec["session"], since or now_dt, now_dt)
            return {"action": "kept-absent-unconfirmed", "session": rec["session"], "absent_since": (since or now_dt).isoformat()}, False
        foundation.clear_absent_stamp(repo, rec["session"])
        spend.append_spend_segment(repo, rec, now_dt)
        grants._note_envelope_lease_released(repo, rec, "cleared-dead")
        records.delete_record(repo, rec["session"])
        return {"action": "cleared-dead", "session": rec["session"]}, False
    foundation.clear_absent_stamp(repo, rec["session"])
    if scoped:
        live = records.live_jobs(repo, rec)
        return {"action": "kept", "session": rec["session"], "deadline": rec["deadline"], "jobs": [entry["id"] for entry in live], "gate": "pending"}, True
    if rec.get("standing") and not grants.grant_active(grant, now_dt):
        rel = lifecycle.release(colab, repo, reason="grant-expired", session=rec["session"], now_dt=now_dt)
        return {"action": "released-standing-expired", "stop": rel.get("stop"), "was": rel.get("was")}, False
    if now_dt >= foundation.parse_dt(rec["deadline"]):
        rel = lifecycle.release(colab, repo, reason="deadline", session=rec["session"], now_dt=now_dt)
        return {"action": "released-deadline", "stop": rel.get("stop"), "was": rel.get("was")}, False
    idle = cfg.get("idle_shutdown_minutes")
    # The idle test reads the pruned projection, not the raw
    # registrations: a record whose jobs all ended without a
    # finish_job is idle-eligible, not pinned forever by ghosts.
    live = records.live_jobs(repo, rec)
    if idle is not None and not live:
        if now_dt - foundation.parse_dt(rec["last_used_at"]) > timedelta(minutes=float(idle)):
            rel = lifecycle.release(colab, repo, reason="idle", session=rec["session"], now_dt=now_dt)
            return {"action": "released-idle", "stop": rel.get("stop"), "was": rel.get("was")}, False
    renewal_failed = False
    if rec.get("renew") and not rec.get("standing"):
        # Renewal threshold: the session's age passes the platform cap
        # minus the overlap margin while the window is still open.
        if now_dt - foundation.parse_dt(rec["acquired_at"]) >= timedelta(hours=renewal.session_cap_hours()) - renewal.RENEWAL_MARGIN:
            renewed = renewal._attempt_renewal(colab, repo, cfg, rec, state, now_dt)
            if renewed is not None:
                return {"action": "renewed", "session": rec["session"], **renewed}, False
            renewal_failed = True  # the session still lives; the kept path below maintains it
    out = {"action": "kept", "session": rec["session"], "deadline": rec["deadline"], "jobs": [entry["id"] for entry in live]}
    if renewal_failed:
        out["renewal"] = "failed"
    return out, True


def _dial_pulse(colab, repo: Path, rec: dict, out: dict, now_dt: datetime) -> None:
    """Dial one record's kernel pulse and stamp the result:
    the stamp lands on a FRESH load of the record, not the
    pass's copy — the pass loaded its copy minutes earlier
    """
    result = keepalive.kernel_pulse(colab, repo, rec["session"])
    fresh_rec = records.load_record(repo, rec["session"]) or rec
    fresh_rec["last_pulse_at"] = now_dt.isoformat()
    fresh_rec["last_pulse_result"] = result
    records.save_record(repo, fresh_rec)
    rec["last_pulse_at"] = fresh_rec["last_pulse_at"]
    rec["last_pulse_result"] = result
    out["pulse"] = result


def _reap_pulse(colab, repo: Path, cfg: dict, rec: dict, out: dict, now_dt: datetime) -> None:
    """One kept record's cadenced kernel pulse: dialed when
    the last stamp is older than the keepalive pulse cadence
    (or absent), through the shared dial leg (_dial_pulse).
    """
    if not cfg.get("keepalive", {}).get("enabled"):
        return
    pulse_every = float(cfg["keepalive"].get("pulse_seconds", 600))
    last_pulse = rec.get("last_pulse_at")
    due = last_pulse is None or (now_dt - foundation.parse_dt(last_pulse)).total_seconds() >= pulse_every
    if due:
        _dial_pulse(colab, repo, rec, out, now_dt)
    else:
        out["pulse"] = "not-due"


def _reap_furniture(colab, repo: Path, cfg: dict, rec: dict, out: dict, now_dt: datetime, scoped: bool = False, probe: bool = False, pulse_done: bool = False) -> bool:
    """One kept record's liveness furniture: the kernel
    pulse, the keepalive freshness read, and the runtime
    identity check. Returns True when the keepalive read found
    """
    if scoped:
        if probe:
            if not pulse_done:
                _dial_pulse(colab, repo, rec, out, now_dt)
            out["gate"] = "probe"
        else:
            out["pulse"] = "gated"
            out["gate"] = "pending"
        return False
    launch_owed = False
    if not pulse_done:
        _reap_pulse(colab, repo, cfg, rec, out, now_dt)
    if cfg.get("keepalive", {}).get("enabled"):
        fresh, probe = keepalive.exec_fresh(colab, repo, rec["session"])
        if fresh:
            out["keepalive"] = "ok"
            out["pulse_result"] = probe
        else:
            launch_owed = True
    # Runtime identity, on this pass's cadence: a runtime
    # replaced under this lease's name surfaces here (the
    # check spools the event and re-stamps; an unreadable
    ident = identity.check_identity(colab, repo, rec, now_dt)
    if ident.get("identity") == "replaced":
        out["runtime_identity"] = "replaced"
        out["runtime_jobs"] = ident.get("jobs", [])
        out["runtime_runs"] = ident.get("runs", [])
    return launch_owed


def _local_state(repo: Path, rec: dict, now_dt: datetime) -> str:
    """A local record's lifecycle state, from its own
    venue's probe: answered is alive; unanswered or
    unresolvable is unknown, never absent."""
    return "alive" if local_venue.probe_for_record(repo, rec, now_dt=now_dt) is True else "unknown"


def _reap_record(colab, repo: Path, cfg: dict, rec: dict, grant: dict | None, now_dt: datetime, gate: GateScope | None = None) -> dict:
    """One record's whole reap — lifecycle, furniture, and an
    inline keepalive launch — over its own state read. The
    pass composes the same legs in phases under the cycle
    """
    diag: dict = {}
    if (rec.get("venue") or foundation.VENUE) == "local":
        state = _local_state(repo, rec, now_dt)
    else:
        state = sessions.session_state(colab, rec["session"], diag, attempts=sessions.reap_read_attempts(), timeout=sessions.reap_read_timeout_s())
    scoped = gate is not None and rec.get("host") in gate.pending_hosts
    out, kept = _reap_lifecycle(colab, repo, cfg, rec, grant, now_dt, state, diag, scoped=scoped)
    if kept:
        probe = scoped and rec.get("host") in gate.probe_hosts
        if _reap_furniture(colab, repo, cfg, rec, out, now_dt, scoped=scoped, probe=probe):
            out["keepalive"] = keepalive.ensure_keepalive(colab, repo, rec["session"]).get("keepalive")
    return out


_REAP_PRIORITY = ("released-deadline", "cleared-dead", "released-standing-expired", "released-idle", "renewed", "renewal-failed", "kept-absent-unconfirmed", "kept-unknown", "kept")


@contextlib.contextmanager
def _reap_lock(repo: Path):
    """One reap pass at a time. The hook fires reap on a fixed
    poll and kills its wait at a timeout, but the reap process
    itself used to run on — the next poll then started a second
    """
    path = foundation.var_dir(repo) / "reap.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def reap(colab, repo: Path, now_dt: datetime | None = None, gate: GateScope | None = None) -> dict:
    with _reap_lock(repo) as held:
        if not held:
            return {"action": "already-running", "records": []}
        return _reap_pass(colab, repo, now_dt, gate=gate)


def _census_leg(repo, leg, run):
    """One census leg of the reap pass. Census faces are pure
    derivations, re-derived whole next pass, so a writer failure
    degrades the leg to a stamped deferral; the record acts still run."""
    try:
        return run()
    except foundation.WRITER.WriterError as exc:
        foundation.append_reaper_event(repo, {
            "kind": "census-leg-deferred", "leg": leg,
            "detail": f"{exc.name}: {exc.detail}"[:200]})
        return {"deferred": leg, "reason": "writer-unreachable"}


def _reap_pass(colab, repo: Path, now_dt: datetime | None = None, gate: GateScope | None = None) -> dict:
    """Hook duty: reap every lease record. The top-level
    action/fields are the most consequential per-record result —
    or the sole record's, in a one-lease world — so the hook's
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    cfg = foundation.load_config(repo)
    recs = records.all_records(repo)
    budget = _CycleBudget(_budget_s())
    diag: dict = {}
    snapshot = sessions.list_snapshot(colab, diag, attempts=sessions.reap_read_attempts(), timeout=sessions.reap_read_timeout_s())
    live = sessions.live_sessions(colab, repo, text=snapshot) if snapshot is not None else None
    # Unattributed detection runs even with no records at all —
    # that is precisely the world where a stray matters.
    unattributed = _census_leg(
        repo, "unattributed",
        lambda: access.detect_unattributed(colab, repo, now_dt, live=live))
    # Nameless detection rides the same pass: an assignment
    # with no usable name is invisible to every name-keyed
    # verdict above, so it is censused by endpoint here, the
    nameless = _census_leg(
        repo, "nameless",
        lambda: orphans.detect_nameless(repo, live, now_dt))
    if not recs:
        out = {"action": "none", "records": [], "unattributed": unattributed, "nameless": nameless, "budget": budget.report()}
        if gate is not None:
            out["gate"] = {"pending_sessions": [], "probe_sessions": []}
        return out
    grant = grants.load_grant(repo)
    for rec in recs:
        # Host reconcile (initiation-time approval follow-up):
        # a birth capture is not the last word — the
        # record's first saves and the capture save are seconds
        if (rec.get("venue") or foundation.VENUE) != foundation.VENUE:
            continue
        if keepalive._capture_session_host(repo, rec, "reconcile", spool_on_first=False):
            records.save_record(repo, rec)
    # Approval-gate scope, resolved after the host reconcile so
    # it reads the freshest host per record: the sessions whose
    # record sits on a pending host, and the subset whose host's
    pending_sessions: set[str] = set()
    probe_sessions: set[str] = set()
    if gate is not None:
        for rec in recs:
            host = rec.get("host")
            if host in gate.pending_hosts:
                pending_sessions.add(rec["session"])
                if host in gate.probe_hosts:
                    probe_sessions.add(rec["session"])
    results = []
    kept_pairs = []
    for rec in recs:
        # Liveness is per-venue: the shared snapshot is the home
        # venue's session list and classifies only its own
        # records; a local record classifies from its own
        # venue's probe; any other venue's record reads
        # unknown here.
        venue = rec.get("venue") or foundation.VENUE
        if venue == "local":
            state = _local_state(repo, rec, now_dt)
        elif venue == foundation.VENUE:
            state = sessions.state_in_snapshot(snapshot, rec["session"])
        else:
            state = "unknown"
        out, kept = _reap_lifecycle(colab, repo, cfg, rec, grant, now_dt, state, diag, scoped=rec["session"] in pending_sessions)
        entry = {"session": rec.get("session"), **out}
        results.append(entry)
        if kept:
            kept_pairs.append((rec, entry))
    # Colab venue-state parity (venue-state mechanism,
    # step 6): classify the home sessions and the fleet
    # aggregate from this pass's own reads — the shared
    try:
        from . import venue_state

        live_by_session = {
            rec["session"]: sessions.state_in_snapshot(snapshot, rec["session"]) == "alive"
            for rec in recs
            if (rec.get("venue") or foundation.VENUE) == foundation.VENUE
        }
        venue_state.pass_colab(
            repo, recs, live_by_session, now_dt.isoformat(), colab=colab
        )
    except Exception:  # noqa: BLE001
        pass
    # Pulse phase: every kept record's cadenced kernel
    # pulse, dialed and stamped ahead of the furniture loop
    # and ungated like the lifecycle and parity phases. The
    for rec, entry in kept_pairs:
        if rec["session"] in probe_sessions:
            _dial_pulse(colab, repo, rec, entry, now_dt)
            entry["gate"] = "probe"
        elif rec["session"] in pending_sessions:
            continue
        else:
            _reap_pulse(colab, repo, cfg, rec, entry, now_dt)
    # Local-venue pulse, in the pulse phase with the kernel
    # pulses: the local venue's pulse verdict is its SSH
    # probe, and this pass is the one periodic writer that
    for rec in recs:
        if (rec.get("venue") or foundation.VENUE) != "local":
            continue
        try:
            pulse_every = float(cfg.get("keepalive", {}).get("pulse_seconds", 600))
            last_pulse = rec.get("last_pulse_at")
            due = last_pulse is None or (now_dt - foundation.parse_dt(last_pulse)).total_seconds() >= pulse_every
            if not due:
                continue
            probed = local_venue.probe_for_record(repo, rec, now_dt=now_dt)
            if probed is None:
                continue
            fresh_rec = records.load_record(repo, rec["session"]) or rec
            fresh_rec["last_pulse_at"] = now_dt.isoformat()
            fresh_rec["last_pulse_result"] = "ok" if probed else "unreachable"
            records.save_record(repo, fresh_rec)
        except Exception:  # noqa: BLE001
            pass
    launch_requests = []
    for rec, entry in kept_pairs:
        if not budget.check(f"furniture:{rec['session']}"):
            entry["furniture"] = "skipped-budget"
            continue
        scoped = rec["session"] in pending_sessions
        probed = rec["session"] in probe_sessions
        if _reap_furniture(colab, repo, cfg, rec, entry, now_dt, scoped=scoped, probe=probed, pulse_done=probed or not scoped):
            launch_requests.append((rec, entry))
    for rec, entry in launch_requests:
        if not budget.check(f"keepalive-launch:{rec['session']}"):
            # The next cycle's freshness read finds the loop
            # still stale and asks again — a deferral costs one
            # cycle, never the lease.
            entry["keepalive"] = "launch-deferred"
            continue
        entry["keepalive"] = keepalive.ensure_keepalive(colab, repo, rec["session"]).get("keepalive")
    # Listener census (standing hygiene): throttled
    # per session inside maybe_collect; the collector stamps its
    # own failures and never raises, and this guard keeps even a
    for rec in recs:
        if (rec.get("venue") or foundation.VENUE) != foundation.VENUE:
            # The census reads through the home venue's session
            # tunnel; another venue's record is not its subject.
            continue
        if rec["session"] in pending_sessions:
            # The listener census reads through the session's
            # tunnel — contact the gate reserves like any other.
            continue
        if not budget.check(f"listeners:{rec['session']}"):
            continue
        try:
            listeners.maybe_collect(colab, repo, rec, now_dt)
        except Exception:  # noqa: BLE001
            pass
    top = results[0] if len(results) == 1 else None
    if top is None:
        for action in _REAP_PRIORITY:
            top = next((r for r in results if r["action"] == action), None)
            if top is not None:
                break
    out = dict(top)
    out["records"] = results
    out["unattributed"] = unattributed
    out["nameless"] = nameless
    out["budget"] = budget.report()
    if gate is not None:
        out["gate"] = {"pending_sessions": sorted(pending_sessions), "probe_sessions": sorted(probe_sessions)}
    return out
