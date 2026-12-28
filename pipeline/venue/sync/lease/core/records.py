import importlib.util as _ilu
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from . import foundation, run_store, accounts as _accounts

# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths",
    Path(__file__).resolve().parent.parent.parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

_naming_spec = _ilu.spec_from_file_location("colab_naming", _paths.NAMING)
naming = _ilu.module_from_spec(_naming_spec)
_naming_spec.loader.exec_module(naming)

_liveness_spec = _ilu.spec_from_file_location("venue_liveness_entry", _paths.LIVENESS_ENTRY)
liveness_entry = _ilu.module_from_spec(_liveness_spec)
_liveness_spec.loader.exec_module(liveness_entry)


def session_record_path(repo: Path, session: str) -> Path:
    return foundation.var_dir(repo) / f"lease-{session}.json"


def session_evidence_path(repo: Path, session: str) -> Path:
    return foundation.var_dir(repo) / f"session-evidence-{session}.json"


def write_session_evidence(repo: Path, rec: dict) -> None:
    """Project the record's deadline-bearing fields into the
    session-evidence file (E2): {deadline, acquired_at, shape,
    spec, caller} — a verbatim copy of the same record, written
    with the record's own staged-sibling discipline. The
    projection exists so orphan derivation keeps an evidenced
    deadline when the record itself is lost; save_record
    refreshes it on every save, so no lifecycle path that
    creates or moves a deadline — acquire, extend, shorten,
    renewal, adoption — can miss it, and it never depends on
    the renewal kit having installed."""
    session = rec.get("session")
    if not session:
        return
    evidence = {
        "deadline": rec.get("deadline"),
        "acquired_at": rec.get("acquired_at"),
        "shape": rec.get("shape"),
        "spec": rec.get("shape_spec"),
        "caller": rec.get("caller"),
        # Venue key (S5, plan §7 V1): the projection carries the
        # record's venue — save_record stamps the record before
        # this refresh runs, so the two never disagree. The
        # session-evidence schema is amended to match (contract
        # 12, finding 1 disposition).
        "venue": rec.get("venue"),
    }
    p = session_evidence_path(repo, session)
    foundation.staged_write(p, json.dumps(evidence, indent=2).encode())


def _valid_record(data) -> dict | None:
    return data if isinstance(data, dict) and data.get("session") else None


def _record_files(repo: Path) -> list[Path]:
    """Every file that may hold a lease record: the per-session
    files under var/ (the name a file carries says nothing; its
    record's session is the key)."""
    var = foundation.var_dir(repo)
    files = []
    if var.exists():
        for path in sorted(var.glob("lease-*.json")):
            if path.name in ("lease-spend.json", "lease-request.json"):
                continue
            files.append(path)
    return files


def _filename_session(name: str) -> str:
    """The session a record file's NAME claims
    (lease-<session>.json): the only attribution a file whose
    contents cannot be read still carries."""
    stem = name[len("lease-"):] if name.startswith("lease-") else name
    return stem[: -len(".json")] if stem.endswith(".json") else stem


def _record_from_bytes(path: Path) -> dict | None:
    """The record a file holds, or None when the file cannot
    yield one — unreadable, unparseable, or not a record."""
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return _valid_record(data)


def torn_records(repo: Path) -> list[dict]:
    """Every lease-record file whose contents cannot yield a
    record (E1): served as a finding instead of vanishing from
    every reader the way an unparseable file does today. A
    torn file is attributed by the only thing it still
    carries — its filename. The handover file is a different
    class living under the same prefix (a live handover
    marker, never a record) and is excluded by name. This is
    a pure read: nothing here renames anything — quarantine
    is a writer's act, below."""
    out = []
    for path in _record_files(repo):
        if path.name == "lease-handover.json":
            continue
        if _record_from_bytes(path) is not None:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        out.append({"session": _filename_session(path.name), "file": path.name, "bytes": size})
    return out


def quarantine_torn(repo: Path, session: str | None = None, now_dt: datetime | None = None) -> list[dict]:
    """Rename torn record files out of the record namespace —
    <name>.torn-<ts>, bytes preserved — so the writers that
    need the path (save_record's target, the adoption path)
    never reason about a torn file in place. With a session,
    only that session's file moves. The rename is the whole
    remedy: the torn bytes are evidence and are never deleted
    here. Returns the quarantined entries, each with its new
    name under "quarantined_as"."""
    now_dt = now_dt or datetime.now(timezone.utc)
    stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
    out = []
    for entry in torn_records(repo):
        if session is not None and entry["session"] != session:
            continue
        src = foundation.var_dir(repo) / entry["file"]
        dst = src.with_name(f"{entry['file']}.torn-{stamp}")
        if dst.exists():
            dst = src.with_name(f"{entry['file']}.torn-{stamp}-{os.getpid()}")
        os.replace(src, dst)
        out.append({**entry, "quarantined_as": dst.name})
    return out


def all_records(repo: Path) -> list[dict]:
    """Every lease record on disk, exactly as written. One record
    per session: when two files hold the same session, the
    session-keyed file wins. Order: acquisition order."""
    by_session: dict[str, dict] = {}
    canonical: set[str] = set()
    for path in _record_files(repo):
        rec = _valid_record(foundation.load_json(path, None))
        if rec is None:
            continue
        session = rec["session"]
        if path.name == f"lease-{session}.json":
            by_session[session] = rec
            canonical.add(session)
        elif session not in canonical:
            by_session.setdefault(session, rec)
    recs = list(by_session.values())
    recs.sort(key=lambda r: (r.get("acquired_at") or "", r.get("session") or ""))
    return recs


def load_record(repo: Path, session: str | None = None) -> dict | None:
    """With a session: that session's record. Without: the most
    recently used record (the lease a job call most plausibly
    belongs to), or None when no lease is on disk."""
    recs = all_records(repo)
    if session is not None:
        return next((r for r in recs if r.get("session") == session), None)
    if not recs:
        return None
    return max(recs, key=lambda r: (r.get("last_used_at") or "", r.get("acquired_at") or ""))


# --- Pruned-jobs projection ----------------------------------------------------
# Local why: job registrations were append-only — touch_job adds,
# finish_job removes, and a registration whose backing record
# ended without a finish (a killed runner, a detached call nobody
# polled to its end) stayed on the record forever: one live
# record carried 63 registrations, 23 of them backed by terminal
# or missing records, and every consumer that read the raw list
# (the state document, the reap's idle test, the sync-claim
# evidence) inherited the lie. The projection is the one truth:
# a registration counts only while its backing run record
# (results/runs/<id>.json) or detached record
# (results/detached/<id>.json) exists and is non-terminal.
# The state vocabularies are the consumers' own: the runner's
# terminal states for runs, and a detached record is live only
# in its running state with no finish stamp. A backing record
# that names a different session is that session's work, never
# this one's: a registration carried across a renewal onto a
# successor generation's record otherwise counts forever when
# its own generation died before its finish was written (the
# 24 detached registrations carried on teal r1797077631 read
# as 24 tenants while the sampler read the session idle,
# pids 0). detached_activity already filters by session; the
# projection now does too, on both legs.

RUN_NONTERMINAL_STATES = ("starting", "running", "polling")
DETACHED_LIVE_STATES = ("running",)


def run_backing(repo: Path, run_id: str) -> tuple[dict | None, bool]:
    """One run record by id: (record, file_exists). The record
    is None when the file cannot yield one — missing, or torn
    mid-write; the flag separates the two, because a torn
    record is unknown, never dead."""
    # Under the database backend the store read either
    # assembles or the row is absent: no torn form stands.
    if run_store.backend() == "db":
        rec = run_store.record(repo, run_id)
        return rec, rec is not None
    path = repo / "results" / "runs" / f"{run_id}.json"
    rec = foundation.load_json(path, None)
    return (rec if isinstance(rec, dict) else None), path.exists()


def detached_backing(repo: Path, det_id: str) -> tuple[dict | None, bool]:
    """One detached record by id (the part after `detached:`),
    under the same contract as run_backing."""
    path = repo / "results" / "detached" / f"{det_id}.json"
    rec = foundation.load_json(path, None)
    return (rec if isinstance(rec, dict) else None), path.exists()


def detached_activity(repo: Path, session: str) -> str | None:
    """The newest activity stamp among the session's detached
    records (results/detached/): a record's activity is its
    finished_at when it has one, else its started_at. None
    when the session has no detached records. This is the
    evidence the served last-use line folds in (state.status):
    detached shell work is session use even though no lease
    path stamps the lease record for it — the panel read cozy
    as unused since 15:55Z while a detached probe ran there
    from 15:58Z."""
    latest = None
    detached = repo / "results" / "detached"
    if detached.is_dir():
        for path in sorted(detached.glob("*.json")):
            det = foundation.load_json(path, None)
            if not isinstance(det, dict) or det.get("session") != session:
                continue
            stamp = det.get("finished_at") or det.get("started_at")
            if isinstance(stamp, str) and (latest is None or stamp > latest):
                latest = stamp
    return latest


def job_entry(repo: Path, job_id: str, session: str | None = None) -> dict | None:
    """One registration resolved against its backing record:
    {id, kind, state, started_at} while the backing record
    exists and is non-terminal, else None (pruned). A backing
    file that exists but cannot be read is torn — unknown,
    never dead — and the registration stands with state
    "unknown". A registration with no backing-record kind (a
    bare name that is neither a run id nor `detached:<id>`)
    resolves against the runs directory like any run id.
    When the lease record's session is given, a backing
    record that names a different session is pruned: it is
    that session's work, and a finish its own generation
    died before writing must not make it this session's
    tenant forever. A backing with no session named falls
    through to the state checks, as before."""
    if not isinstance(job_id, str):
        return None
    if job_id.startswith("detached:"):
        det_id = job_id.split(":", 1)[1]
        det, exists = detached_backing(repo, det_id)
        if det is None:
            return {"id": job_id, "kind": "detached", "state": "unknown", "started_at": None} if exists else None
        if session is not None and det.get("session") not in (None, session):
            return None
        if det.get("finished_at"):
            return None
        state = det.get("state", "running")
        if state not in DETACHED_LIVE_STATES:
            return None
        return {"id": job_id, "kind": "detached", "state": state, "started_at": det.get("started_at")}
    run, exists = run_backing(repo, job_id)
    if run is None:
        return {"id": job_id, "kind": "run", "state": "unknown", "started_at": None} if exists else None
    if session is not None and run.get("session") not in (None, session):
        return None
    state = run.get("state")
    if state not in RUN_NONTERMINAL_STATES:
        return None
    return {"id": job_id, "kind": "run", "state": state, "started_at": run.get("started_at")}


def live_jobs(repo: Path, rec: dict) -> list[dict]:
    """The record's pruned jobs projection: the kinded entries
    of the registrations that are still backed by a live
    record, in registration order. Every consumer of a record's
    jobs — the state document, the census, adoption seeding,
    the reap's idle test — reads this, never the raw list."""
    out = []
    for job_id in rec.get("jobs") or []:
        entry = job_entry(repo, job_id, session=rec.get("session"))
        if entry is not None:
            out.append(entry)
    return out


def _pulse_pair_newer(disk: dict, rec: dict) -> bool:
    """True when the on-disk record's pulse stamp is fresher
    than the saver's copy. An absent saver stamp is older than
    any disk stamp (the disk pair is preserved); an unparseable
    stamp on either side is never newer — the saver's copy wins
    that doubt, so this test can only preserve, never invent."""
    disk_raw = disk.get("last_pulse_at")
    if disk_raw is None:
        return False
    try:
        disk_at = foundation.parse_dt(disk_raw)
    except (TypeError, ValueError):
        return False
    if disk_at is None:
        return False
    rec_raw = rec.get("last_pulse_at")
    if rec_raw is None:
        return True
    try:
        rec_at = foundation.parse_dt(rec_raw)
    except (TypeError, ValueError):
        return False
    return rec_at is None or disk_at > rec_at


def save_record(repo: Path, rec: dict) -> None:
    """Write one lease's record at its session path. Any other
    file holding a record for the same session is removed, so a
    stale copy can never resurrect the lease's old shape."""
    # The pulse stamp is the reap's field, written on its own
    # cadence into a fresh load (the reap cure);
    # every other writer saves a whole record from a copy it
    # loaded for its own mutation — jobs, deadline, lifecycle —
    # and a save whose load straddled the reap's stamp used to
    # overwrite the stamp with its stale values, every cycle
    # (the writer-side lost update: records read pulse-stale
    # for hours while the reap reported pulse ok). The stamp
    # pair therefore merges at this one funnel: when the
    # on-disk stamp is fresher, it is carried into the saver's
    # copy (and so into the caller's dict, like the jobs
    # pruning below) before the write. The saver's own fields
    # are never merged — this preserves the one field whose
    # writer is not the saver, nothing else.
    try:
        disk = load_record(repo, rec.get("session"))
    except Exception:
        disk = None
    if disk is not None and _pulse_pair_newer(disk, rec):
        rec["last_pulse_at"] = disk.get("last_pulse_at")
        rec["last_pulse_result"] = disk.get("last_pulse_result")
    # The jobs list merges at the same funnel, for the same
    # reason: registrations are appended by touch_job on its
    # own load, and a saver whose load predates that append
    # would erase a live run's registration by writing its
    # stale list back — the sampler's projection, the reap's
    # idle test, and the census all read the list, so the
    # erasure reads as a vanished job on a standing tree
    # (the livec3 specimen: a polling run with a live,
    # writing payload dropped from its session's face for
    # hours). The disk's registrations join the saver's
    # before the prune below; a registration still leaves
    # only through finish_job's detach or the prune itself,
    # whose backing test is the terminal/gone read — a
    # settled run's backing is terminal, so the merge cannot
    # carry it past the prune.
    if disk is not None and isinstance(disk.get("jobs"), list) and isinstance(rec.get("jobs"), list):
        merged = list(rec["jobs"])
        for job_id in disk["jobs"]:
            if job_id not in merged:
                merged.append(job_id)
        rec["jobs"] = merged
    # The jobs list persists pruned (the projection above):
    # registrations whose backing records are gone or terminal
    # are dropped at the write, so the store self-heals with no
    # migration. The caller's dict is pruned too — a save is the
    # moment the record's jobs become the projection everywhere,
    # including in the hands of the code that just saved it.
    if isinstance(rec.get("jobs"), list):
        rec["jobs"] = [entry["id"] for entry in live_jobs(repo, rec)]
    # Venue key (S5, plan §7 V1): stamped at write time from
    # the first extracted write. A record loaded from the
    # legacy stock gains the stamp the §10.3 migration would
    # give it the first time the extracted core saves it; no
    # reader ever defaults the key at read time.
    rec.setdefault("venue", foundation.VENUE)
    # Account key (venue rework): the account the session was
    # minted under, stamped at write the same way — the config's
    # default account for this venue. Pricing and spend
    # attribution address the record by it; no reader defaults
    # the key at read time.
    rec.setdefault("account", _accounts.default_account(foundation.load_config(repo), foundation.VENUE))
    session = rec["session"]
    p = session_record_path(repo, session)
    p.parent.mkdir(parents=True, exist_ok=True)
    # A torn file at this record's own path is quarantined
    # first (E1): the staged replace below would otherwise
    # destroy the torn bytes, which are the only evidence the
    # damage happened. A failed quarantine never fails the
    # save — landing the record is the critical act.
    try:
        quarantine_torn(repo, session=session)
    except OSError:
        pass
    # Through the unified writer (S5, plan §4.15): the
    # stage → fsync → read-back → rename protocol the record
    # writers used to hand-roll here is the platform writer's
    # one implementation — a denied or torn write leaves the
    # standing record byte-identical, and the failure surfaces
    # to the caller instead.
    foundation.staged_write(p, json.dumps(rec, indent=2).encode())
    for other in _record_files(repo):
        if other == p:
            continue
        held = _valid_record(foundation.load_json(other, None))
        if held is not None and held.get("session") == session:
            other.unlink(missing_ok=True)
    # Session liveness: a saved live record carries its derived
    # scheduler entry (sync/liveness_entry.py). The sync never
    # fails the save — drift is repaired by the reaper janitor.
    try:
        liveness_entry.sync_for_record(repo, rec)
    except Exception:
        pass
    # Session evidence (E2): the record's deadline projection,
    # refreshed on every save so every lifecycle write that
    # creates or moves a deadline leaves it current. Also
    # best-effort, for the same reason as the liveness sync:
    # the record itself is the primary copy.
    try:
        write_session_evidence(repo, rec)
    except Exception:
        pass


def retire_superseded(repo: Path, old_session: str, new_session: str, now_dt: datetime | None = None) -> str | None:
    """Retire a superseded generation's record at a renewal
    swap: the old session's record leaves the live
    namespace in the swap's own act, preserved as a tombstone
    beside it — <file>.superseded-<ts>, the quarantine_torn
    rename-out form — carrying the record as it stood plus
    retired / superseded_by / superseded_at stamps. The bare
    delete this replaces left a reader of the old name nothing
    to reason from, and the failure it answers is the standing
    copy: a resume priced its run against a generation whose
    record still read as the lease's current pin while the
    server no longer held that session ("not found
    server-side", sunny-ridge-19 r1795368082). Out of the
    namespace, no pool, census, pin, or reap pass can mistake
    the tombstone for a live lease; on disk, the pointer names
    the generation that replaced it. The old session's
    evidence projection and liveness entry die with the live
    record, exactly as delete_record's. Returns the
    tombstone's file name, or None when no live record stood
    for the old session (the delete still runs)."""
    now_dt = now_dt or datetime.now(timezone.utc)
    stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
    held_path: Path | None = None
    held: dict | None = None
    for path in _record_files(repo):
        rec = _valid_record(foundation.load_json(path, None))
        if rec is not None and rec.get("session") == old_session:
            held_path, held = path, rec
            if path.name == f"lease-{old_session}.json":
                break
    tomb_name = None
    if held is not None and held_path is not None:
        tomb = dict(held)
        tomb.update(retired=True, superseded_by=new_session, superseded_at=now_dt.isoformat())
        dst = held_path.with_name(f"{held_path.name}.superseded-{stamp}")
        if dst.exists():
            dst = held_path.with_name(f"{held_path.name}.superseded-{stamp}-{os.getpid()}")
        foundation.staged_write(dst, json.dumps(tomb, indent=2).encode())
        tomb_name = dst.name
    delete_record(repo, old_session)
    return tomb_name


def _superseded_pointers(repo: Path) -> dict[str, str]:
    """{old_session: new_session} from the renewal tombstones on
    disk: each <record file>.superseded-<ts> carries its session
    and the superseded_by pointer retire_superseded stamped.
    A tombstone that cannot yield a record contributes nothing
    — a pointer is evidence, and unreadable evidence is no
    evidence."""
    out: dict[str, str] = {}
    var = foundation.var_dir(repo)
    if var.exists():
        for path in sorted(var.glob("lease-*.json.superseded-*")):
            tomb = _valid_record(foundation.load_json(path, None))
            if tomb is not None and tomb.get("superseded_by"):
                out[tomb["session"]] = tomb["superseded_by"]
    return out


def resolve_session_record(repo: Path, session: str) -> dict | None:
    """Resolve a session name to the live lease record that
    currently carries its lineage (adoption-liveness cure): the name's own record when it stands; else
    the renewal chain — tombstone superseded_by pointers
    followed to the live generation; else the live record
    sharing the name's lineage (naming.lineage, renewal's own
    derivation, for a swap whose tombstone is gone). Returns
    {"record", "session", "via"} with via naming the route
    (exact | superseded | lineage), or None when no live
    record carries the lineage. A pin resolves through this:
    it names a lineage, not a frozen instance, and another
    lineage's record is never a resolution."""
    rec = load_record(repo, session)
    if rec is not None:
        return {"record": rec, "session": session, "via": "exact"}
    pointers = _superseded_pointers(repo)
    name, seen = session, set()
    while name in pointers and name not in seen:
        seen.add(name)
        name = pointers[name]
        rec = load_record(repo, name)
        if rec is not None:
            return {"record": rec, "session": name, "via": "superseded"}
    stem = naming.lineage(session)
    kin = [r for r in all_records(repo) if r["session"] != session and naming.lineage(r["session"]) == stem]
    if kin:
        rec = max(kin, key=lambda r: (r.get("acquired_at") or "", r["session"]))
        return {"record": rec, "session": rec["session"], "via": "lineage"}
    return None


def delete_record(repo: Path, session: str) -> None:
    """Remove a lease's record, wherever it lives — for the same
    reason save cleans up: no stale copy may resurrect a released
    lease."""
    for path in _record_files(repo):
        held = _valid_record(foundation.load_json(path, None))
        if held is not None and held.get("session") == session:
            path.unlink(missing_ok=True)
    # The session-evidence projection (E2) dies with the
    # record it projects: a released lease leaves no deadline
    # evidence behind for a session that no longer exists.
    session_evidence_path(repo, session).unlink(missing_ok=True)
    # Session liveness: the derived scheduler entry dies with
    # the record, in the same call.
    try:
        liveness_entry.remove_for_session(repo, session)
    except Exception:
        pass
