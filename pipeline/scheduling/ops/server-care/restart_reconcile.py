#!/usr/bin/env python3
"""Restart reconciliation: orphaned runs become a pushed event.

Owner-escalated commission: VM restarts
silently orphan in-flight work — a detached
Colab run survives session-side, but the lane that would collect
it died with the old VM, its run record sits at a non-terminal
state forever, and nothing notices. Restart DETECTION already
exists (vm-restart-detector reports each new boot to the main
chat); this job is the reconciliation leg that names the damage.

Each pass:

- reads the Colab runner's run records (the read needs no
  credential) — state, caller, session, and the
  collector heartbeat: collector_at once the runner stamps
  it, last_evidence_at before that. Evidence freshness is
  attendance: a non-terminal record whose heartbeat has
  frozen has no live collector (the run itself may be fine
  session-side — the event says unattended, never dead).
- restart leg: when the kernel boot id differs from the last
  boot reconciled, every non-terminal record whose evidence
  predates the boot time was orphaned by this restart.
- stuck leg: every pass, a non-terminal record whose evidence
  is older than the staleness bound (default 30m) is orphaned
  in fact, restart or not.
- episodes, not spam: this job's state records each reported
  run under its episode key (the boot id for the restart leg,
  "stuck" otherwise). A record reports once per episode; a
  later pass finding it terminal closes it silently; still
  non-terminal at the next boot, it reports again under the
  new boot.

The second population is the scheduler's own fired jobs.
The firing layer ledgers a run_started event at fire time,
carrying the entry's timeout budget, and a run event at
completion; a started fire with neither a completion nor a
mark is a record in a non-terminal state — the shape a serve
death mid-run leaves behind (the specimen shape: a
fired daily job frozen at running across a VM replacement,
unreconciled for hours). The same two legs judge it: its
start predates a changed boot (restart leg), or it stands
past its budget plus the staleness bound with no completion
(budget leg). A judged fire is MARKED, not just reported:
the sweep appends the fire's terminal event to the ledger —
kind interrupted, the cause on the record — so the pair
closes for every later pass and the mark, once written, can
never be written twice. The sweep marks and surfaces only;
the owed work is the owning thread's to re-drive or write
off, never this job's.

The run-record source is store-aware. The runner's live
store is the SQLite runs database beside the runs directory:
when it exists and the runs directory has not been written
since the database was, the pass reads the summaries from
the database in one query and keeps no cache for them — a
file-backend writer (the soak rollback form) touches the
directory on every birth, so a directory fresher than the
database means the per-run JSON files are the current
population, and the file scan below is the source. An
unreadable database, or one with no runs table, falls back
to the file scan the same way. The file scan keeps a
per-file cache (fingerprint: mtime_ns + size) in the job's
state dir: an unchanged file's parsed summary is reused, so
a steady-state pass stats the population instead of parsing
it — the population is append-mostly and terminal records
never change again. The fired scan keeps a ledger high-water
mark (the AUTOINCREMENT event id) plus the derived open and
closed pair sets: a pass reads only the events appended
since the last pass. The mark presumes one ledger forever;
when the ledger's greatest event id stands below the cached
mark, the store was replaced (a fresh start restarts its
ids), the cache is discarded, and the scan rebuilds from a
full read. A missing or unreadable cache rebuilds from a
full scan; the caches are derived state, never a source of
truth, and re-processing a delta is idempotent.

Delivery: one addressed ping per affected owning thread is
planted in the scheduler outbox (body
bodies/restart-reconcile.md; detail carries the restart facts
and that owner's items — run ids, jobs, sessions, evidence
ages, never payloads). Owners resolve from the live config
bodies/restart-reconcile-owners.yaml by exact caller, else by
the caller's namespace — the segment before its first colon,
the caller registry's own lane grammar (program:lane). A
caller with no resolved owner is never guessed: its items
print on UNRESOLVED
lines, which the entry's report rule carries to the main chat,
and the printed RECONCILE summary is the main chat's copy of
every event regardless.

Exit codes: 0 = pass complete (silent when nothing is new);
3 = the boot-id source, the run-record store, or the fired
ledger is unreadable, so the check cannot run — a distinct
outcome the entry declares, loud rather than silently never
firing.

Stdlib only; paths derived from this file's location, with env
overrides (SCHEDULER_RECONCILE_RUNS_DIR,
SCHEDULER_RECONCILE_STALE_SECS, SCHEDULER_VM_BOOT_ID_FILE,
SCHEDULER_RECONCILE_LEDGER_DB) for tests and proof runs.
"""
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

import importlib.util as _importlib_util
_env_spec = _importlib_util.spec_from_file_location(
    "pipeline_scheduling_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = _importlib_util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

_here = os.path.dirname(os.path.abspath(__file__))
_paths_spec = _importlib_util.spec_from_file_location(
    "ops_paths",
    next(_p for _p in (os.path.join(os.path.dirname(_here), "paths.py"),
                       os.path.join(_here, "paths.py"))
         if os.path.isfile(_p)))
paths = _importlib_util.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(paths)

REPO = paths.REPO_ROOT
sys.path.insert(0, REPO)
sys.path.insert(0, paths.script_dir(__file__))

from server import registry  # noqa: E402
from dispatch.ledger import Ledger  # noqa: E402
from dispatch.outbox import Outbox  # noqa: E402

# The tolerant ISO parse home is the workrecord lib's
# (one owner per helper); its root joins the path the same
# derived way paths.py reaches the platform writer.
sys.path.insert(0, os.path.join(os.path.dirname(REPO), "workrecord"))
from lib.util import parse_instant as parse_ts  # noqa: E402

UTC = timezone.utc
WORKSPACE = paths.WORKSPACE_ROOT

RUNS_DIR = env.get(
    "SCHEDULER_RECONCILE_RUNS_DIR") or os.path.join(
        os.path.dirname(REPO), "venue", "results", "runs")
BOOT_ID_FILE = env.get(
    "SCHEDULER_VM_BOOT_ID_FILE") or "/proc/sys/kernel/random/boot_id"
STATE_PATH = env.get(
    "SCHEDULER_RECONCILE_STATE") or os.path.join(
        paths.STATE_DIR, "restart-reconcile.json")
STATE_DIR = paths.STATE_DIR
OWNERS_PATH = env.get(
    "SCHEDULER_RECONCILE_OWNERS") or os.path.join(
        paths.BODIES_DIR, "restart-reconcile-owners.yaml")
BODY_REF = "bodies/restart-reconcile.md"
JOB_PREFIX = "restart-reconcile-"
LEDGER_DB = env.get(
    "SCHEDULER_RECONCILE_LEDGER_DB") or os.path.join(
        paths.STATE_DIR, "scheduler.db")
FIRED_PREFIX = "fired:"
NONTERMINAL = {"polling", "starting", "running", "launched"}
DEFAULT_STALE_SECS = int(
    env.get("SCHEDULER_RECONCILE_STALE_SECS") or 1800)
MAX_DETAIL_ITEMS = 25


def read_boot_id(path=BOOT_ID_FILE):
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def read_boot_time():
    """Kernel boot time (epoch -> datetime) from /proc/stat btime."""
    with open("/proc/stat", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("btime "):
                return datetime.fromtimestamp(
                    int(line.split()[1]), tz=UTC)
    raise OSError("btime not found in /proc/stat")


def load_owners(path):
    """(exact, namespaces, prefixes) caller routing from the
    live owners config in the registry YAML subset: `owners`
    maps a full caller name to {chat}; `namespaces` maps a
    caller's namespace — the segment before its first colon,
    the caller registry's own lane grammar (program:lane) —
    to {chat}; `prefixes` maps a caller-name prefix (the dash
    families) to {chat}. A missing or malformed config
    resolves nobody."""
    empty = ({}, {}, {})
    try:
        with open(path, encoding="utf-8") as fh:
            config = registry.parse_yaml(fh.read(), path)
    except (OSError, registry.EntryError):
        return empty
    if not isinstance(config, dict):
        return empty

    def chats(section):
        mapping = config.get(section)
        if not isinstance(mapping, dict):
            return {}
        resolved = {}
        for caller, spec in mapping.items():
            if isinstance(spec, dict) \
                    and isinstance(spec.get("chat"), str) \
                    and spec["chat"]:
                resolved[str(caller)] = spec["chat"]
        return resolved

    return chats("owners"), chats("namespaces"), chats("prefixes")


def resolve_owner(caller, owners):
    """Exact caller first, else the caller's namespace (the
    segment before its first colon), else the longest dash-
    family prefix, else None."""
    exact, namespaces, prefixes = owners
    if caller in exact:
        return exact[caller]
    # The namespace is the segment before the first colon; a
    # caller with no colon is its own namespace (a bare caller
    # named for its namespace — e.g. specimen-caller — resolves
    # by its full name).
    chat = namespaces.get(caller.split(":", 1)[0])
    if chat:
        return chat
    best = None
    for prefix, chat in prefixes.items():
        if caller.startswith(prefix):
            if best is None or len(prefix) > len(best[0]):
                best = (prefix, chat)
    return best[1] if best else None


def _record_summary(raw):
    """One run record reduced to the fields the sweep keys
    on, in JSON-native form (the evidence stamp as its ISO
    string) — the form the scan cache stores."""
    # The collector heartbeat: collector_at once the
    # runner's cure lands it (stamped at launch, every
    # evidence save, every poll reconcile, finalize);
    # last_evidence_at on pre-cure records — they advance
    # together on collected runs.
    evidence = parse_ts(raw.get("collector_at")) \
        or parse_ts(raw.get("last_evidence_at")) \
        or parse_ts(raw.get("started_at"))
    return {
        "run_id": raw["run_id"],
        "job": raw.get("job") or "",
        "caller": raw.get("caller") or "",
        "session": raw.get("session") or "",
        "state": raw.get("state") or "",
        "started_at": raw.get("started_at") or "",
        "evidence": evidence.isoformat() if evidence else None,
    }


def scan_records(runs_dir, cache=None):
    """(records, unreadable_count). Each record keeps only the
    fields the sweep keys on, plus its evidence stamp.

    With a cache dict, files whose fingerprint (mtime_ns,
    size) matches their cached entry reuse the cached
    summary — None for a file that was unreadable at that
    fingerprint — and only new or changed files are parsed.
    The cache is updated in place and pruned to the files
    present, so a caller that persists it makes the next
    pass stat-only over the unchanged population."""
    records = []
    unreadable = 0
    seen = set()
    for name in sorted(os.listdir(runs_dir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(runs_dir, name)
        summary = ...
        if cache is not None:
            try:
                stat = os.stat(path)
                fingerprint = [stat.st_mtime_ns, stat.st_size]
            except OSError:
                fingerprint = None
            entry = cache.get(name)
            if fingerprint is not None and entry is not None \
                    and entry[0] == fingerprint:
                summary = entry[1]
                seen.add(name)
            elif fingerprint is not None:
                summary = None
                try:
                    with open(path, encoding="utf-8") as fh:
                        raw = json.load(fh)
                    if isinstance(raw, dict) and raw.get("run_id"):
                        summary = _record_summary(raw)
                except (OSError, ValueError):
                    summary = None
                cache[name] = [fingerprint, summary]
                seen.add(name)
        if summary is ...:
            try:
                with open(path, encoding="utf-8") as fh:
                    raw = json.load(fh)
            except (OSError, ValueError):
                unreadable += 1
                continue
            if not isinstance(raw, dict) or not raw.get("run_id"):
                unreadable += 1
                continue
            summary = _record_summary(raw)
        if summary is None:
            unreadable += 1
            continue
        record = dict(summary)
        record["evidence"] = parse_ts(summary["evidence"])
        records.append(record)
    if cache is not None:
        for name in list(cache):
            if name not in seen:
                del cache[name]
    return records, unreadable


_RUNS_COLUMNS = ("run_id", "job", "caller", "session", "state",
                 "started_at", "collector_at", "last_evidence_at")


def scan_records_store(runs_dir):
    """(records, unreadable_count) from the runner's SQLite
    run-record store, or None when the store is not the live
    source for runs_dir. The store is live when a runs.db
    exists beside the runs directory and the directory has
    not been written since the database was (a file-backend
    writer touches the directory on every birth, so a fresher
    directory names the file population as current). A store
    that cannot be read, or has no runs table, is also None:
    the caller falls back to the file scan — the store's
    absence is never a pass failure. Rows map through the
    same _record_summary shape as file records, so the one
    evidence rule serves both sources."""
    db_path = os.path.join(os.path.dirname(runs_dir), "runs.db")
    try:
        if os.stat(runs_dir).st_mtime_ns \
                > os.stat(db_path).st_mtime_ns:
            return None
    except OSError:
        return None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT " + ", ".join(
                _RUNS_COLUMNS) + " FROM runs").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    records = []
    for row in rows:
        raw = dict(zip(_RUNS_COLUMNS, row))
        if not raw["run_id"]:
            continue
        record = dict(_record_summary(raw))
        record["evidence"] = parse_ts(record["evidence"])
        records.append(record)
    return records, 0


FIRED_KINDS = "('run_started', 'run', 'interrupted')"


def _fired_key(job_id, due):
    """The cache form of a (job_id, due) pair key."""
    return job_id + "\x00" + due


def scan_fired(db_path, cache=None):
    """(open, closed) fired-job records from the scheduler's
    own ledger. A fire is the (job_id, due) pair of a
    run_started event; the pair closes when a run event (the
    engine's completion record) or an interrupted event (a
    prior sweep's mark) lands for it. Open records keep the
    fire's start and its timeout budget. A missing ledger is
    an empty population — the serve has never run here; a
    present one that cannot be read raises OSError, and the
    entry exits 3: the check does not run blind.

    With a cache dict, the scan is incremental: the cache
    carries the ledger high-water mark (last_id) and the
    derived pair sets (open records in JSON-native form,
    closed pair keys), and only events appended past the
    mark are read and folded in. The ledger is append-only
    with AUTOINCREMENT ids, so the delta fold is exact; a
    caller that persists the cache makes the next pass read
    only its own interval's events. The delta read rides
    the rowid range past the mark (the kind index scans
    the whole fired history instead), and the closed set
    is pruned to pairs whose start is still in the map —
    a closed pair is consulted only in the pass that
    folds its terminal event. The mark presumes one ledger
    forever: when the ledger's greatest event id stands
    below the cached mark, the store was replaced, so the
    cache is discarded and the scan rebuilds from a full
    read — otherwise every delta read stands empty and the
    cache's open pairs ride on as unclosable ghosts."""
    if not os.path.exists(db_path):
        return [], set()
    last_id = 0
    started, closed = {}, set()
    if cache is not None and cache.get("last_id"):
        last_id = cache["last_id"]
        for key_str, rec in cache.get("open", {}).items():
            job_id, due = key_str.split("\x00", 1)
            started[(job_id, due)] = {
                "job_id": job_id, "due": due,
                "started": parse_ts(rec.get("started")),
                "timeout_secs": rec.get("timeout_secs"),
            }
        closed = {_fired_split(k) for k in cache.get("closed", [])}
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            if cache is not None and last_id:
                max_id = con.execute(
                    "SELECT MAX(id) FROM events").fetchone()[0]
                if max_id is None or last_id > max_id:
                    # Store replaced under the cache: discard
                    # it; the full scan below rebuilds.
                    last_id = 0
                    started, closed = {}, set()
            if last_id:
                # The delta path rides the rowid range: the
                # events past the high-water mark are a few
                # hundred rows, read directly and filtered
                # by kind here. The kind index cannot serve
                # this query — it holds every historical row
                # of the three kinds, so a kind-first plan
                # scans the ledger's whole fired history on
                # every pass to find one interval's events.
                rows = con.execute(
                    "SELECT id, record FROM events "
                    "WHERE id > ? ORDER BY id",
                    (last_id,)).fetchall()
            else:
                rows = con.execute(
                    "SELECT id, record FROM events WHERE kind IN "
                    + FIRED_KINDS + " AND id > ? ORDER BY id",
                    (last_id,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise OSError(f"fired ledger unreadable: {exc}") from exc
    delta = last_id > 0
    for event_id, raw in rows:
        last_id = max(last_id, event_id)
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        if delta and rec.get("kind") not in (
                "run_started", "run", "interrupted"):
            continue
        key = (rec.get("job_id"), rec.get("due"))
        if None in key:
            continue
        if rec.get("kind") == "run_started":
            started[key] = {
                "job_id": rec["job_id"], "due": rec["due"],
                "started": parse_ts(rec.get("ts")),
                "timeout_secs": rec.get("timeout_secs"),
            }
        else:
            closed.add(key)
    # A closed pair matters only while its start is in the
    # map: it closes a reported episode in the pass that
    # folds its terminal event, and after that pass its
    # start leaves the open map and the pair can never be
    # consulted again (event ids only move forward, so no
    # later fold replays its start). Pruning the rest keeps
    # the cache at the size of the live population instead
    # of every pair ever closed.
    closed = {key for key in closed if key in started}
    open_records = [rec for key, rec in started.items()
                    if key not in closed]
    if cache is not None:
        cache["last_id"] = last_id
        cache["open"] = {
            _fired_key(rec["job_id"], rec["due"]): {
                "started": rec["started"].isoformat()
                if rec["started"] else None,
                "timeout_secs": rec["timeout_secs"],
            } for rec in open_records}
        cache["closed"] = sorted(
            _fired_key(job_id, due) for job_id, due in closed)
    return open_records, closed


def _fired_split(key_str):
    job_id, due = key_str.split("\x00", 1)
    return (job_id, due)


def mark_interrupted(ledger, rec, cause, leg, boot_id):
    """Append the fire's terminal event: kind interrupted,
    the cause on the record. The ledger is append-only, so
    the mark is a new event for the fire's (job_id, due)
    pair — after it, scan_fired reads the pair closed, and
    no later pass can mark it again."""
    try:
        ledger.record(
            "interrupted", job_id=rec["job_id"], due=rec["due"],
            cause=cause, leg=leg, boot_id=boot_id)
    except sqlite3.Error as exc:
        raise OSError(f"fired ledger unwritable: {exc}") from exc


SCAN_CACHE_NAME = "restart-reconcile-scan-cache.json"
FIRED_CACHE_NAME = "restart-reconcile-fired-cache.json"


def _load_cache(state_dir, name):
    """A scan cache from the job's state dir; a missing or
    unreadable cache is an empty one — the scan rebuilds it
    from a full read, so cache loss costs one slow pass,
    never correctness."""
    try:
        with open(os.path.join(state_dir, name),
                  encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        return {}
    return cache if isinstance(cache, dict) else {}


def _save_cache(state_dir, name, cache):
    os.makedirs(state_dir, exist_ok=True)
    paths.save_json(os.path.join(state_dir, name), cache)


def load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        return {"boot_id": None, "reported": {}}
    if not isinstance(state, dict):
        return {"boot_id": None, "reported": {}}
    state.setdefault("boot_id", None)
    if not isinstance(state.get("reported"), dict):
        state["reported"] = {}
    return state


def save_state(path, state):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    paths.save_json(path, state)


def _write_items_manifest(state_dir, ping_key, items):
    """Preserve one ping's complete run set beside the outbox
    state and return its path. The manifest unions across
    passes by run_id — a later pass for the same ping adds
    its newly reported runs and never shrinks the set the
    ping counts; an unreadable prior manifest restarts from
    this pass's set rather than failing the pass."""
    items_dir = os.path.join(state_dir, "restart-reconcile-items")
    os.makedirs(items_dir, exist_ok=True)
    path = os.path.join(items_dir, ping_key + ".json")
    merged = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                for entry in json.load(fh):
                    merged[entry["run_id"]] = entry
        except (OSError, ValueError, TypeError, KeyError):
            merged = {}
    for entry in items:
        merged[entry["run_id"]] = entry
    paths.save_json(path, [merged[k] for k in sorted(merged)])
    return path


def run(runs_dir=RUNS_DIR, state_path=STATE_PATH,
        owners_path=OWNERS_PATH, state_dir=STATE_DIR,
        boot_id=None, boot_time=None, now=None,
        stale_secs=DEFAULT_STALE_SECS, outbox=None,
        ledger_db=LEDGER_DB, ledger=None):
    """One reconciliation pass. Returns the output lines."""
    now = now or datetime.now(UTC)
    if boot_id is None:
        boot_id = read_boot_id()
    if boot_time is None:
        boot_time = read_boot_time()
    scanned = scan_records_store(runs_dir)
    if scanned is not None:
        records, unreadable = scanned
    else:
        scan_cache = _load_cache(state_dir, SCAN_CACHE_NAME)
        records, unreadable = scan_records(runs_dir, scan_cache)
        _save_cache(state_dir, SCAN_CACHE_NAME, scan_cache)
    by_id = {r["run_id"]: r for r in records}
    fired_cache = _load_cache(state_dir, FIRED_CACHE_NAME)
    fired, fired_closed = scan_fired(ledger_db, fired_cache)
    _save_cache(state_dir, FIRED_CACHE_NAME, fired_cache)
    state = load_state(state_path)
    reported = state["reported"]

    # Closures: a reported run that reached a terminal state
    # (or whose record is gone) leaves the episode silently.
    # A reported fire closes when its pair reaches a terminal
    # event in the ledger — its completion, or a prior mark.
    for run_id in list(reported):
        if run_id.startswith(FIRED_PREFIX):
            entry = reported[run_id]
            if (entry.get("job_id"), entry.get("due")) \
                    in fired_closed:
                del reported[run_id]
            continue
        record = by_id.get(run_id)
        if record is None or record["state"] not in NONTERMINAL:
            del reported[run_id]

    restarted = state["boot_id"] is not None \
        and boot_id != state["boot_id"]
    fresh = []
    for record in records:
        if record["state"] not in NONTERMINAL:
            continue
        evidence = record["evidence"]
        leg = None
        key = None
        if restarted and evidence is not None \
                and evidence < boot_time:
            leg, key = "restart", boot_id
        elif evidence is not None \
                and (now - evidence).total_seconds() > stale_secs:
            leg, key = "stuck", "stuck"
        if leg is None:
            continue
        # One report per episode: a report under the current
        # boot's key covers both legs for the whole boot (a
        # restart-reported run must not re-report as stuck on
        # the next pass); a "stuck" report does not cover a
        # later restart leg, which is a new episode.
        prev = reported.get(record["run_id"], {}).get("key")
        if prev is not None and (prev == key or prev == boot_id):
            continue
        item = dict(record)
        item["leg"] = leg
        item["episode"] = key
        item["evidence_age_min"] = int(
            (now - evidence).total_seconds() // 60) if evidence else None
        fresh.append(item)
        reported[record["run_id"]] = {
            "key": key, "at": now.isoformat(),
            "caller": record["caller"]}

    # The fired population, under the same two legs. A judged
    # fire is marked first and unconditionally — the pair is
    # open and judged, so its terminal event lands now, and
    # scan_fired closes it for every later pass: marked
    # exactly once, however the episodes fall. The episode
    # dedup below it governs only the ping.
    fired_ledger = ledger
    for rec in fired:
        started = rec["started"]
        if started is None:
            continue
        leg = key = cause = None
        if restarted and started < boot_time:
            leg, key = "restart", boot_id
            cause = (
                f"boot {boot_id} at {boot_time.isoformat()}: "
                "the serve owning this run died with the prior "
                "boot; no completion record landed")
        elif rec["timeout_secs"] is not None and \
                (now - started).total_seconds() \
                > rec["timeout_secs"] + stale_secs:
            leg, key = "budget", "budget"
            cause = (
                f"past budget: fired {started.isoformat()} with "
                f"timeout {rec['timeout_secs']}s and no "
                "completion record")
        if leg is None:
            continue
        if fired_ledger is None:
            fired_ledger = Ledger(os.path.dirname(ledger_db))
        mark_interrupted(fired_ledger, rec, cause, leg, boot_id)
        rid = FIRED_PREFIX + rec["job_id"] + ":" + rec["due"]
        prev = reported.get(rid, {}).get("key")
        if prev is not None and (prev == key or prev == boot_id):
            continue
        item = {
            "run_id": rid, "job": rec["job_id"],
            "caller": rec["job_id"], "session": "",
            "state": "interrupted", "leg": leg, "episode": key,
            "evidence_age_min": int(
                (now - started).total_seconds() // 60),
            "due": rec["due"], "cause": cause,
        }
        fresh.append(item)
        reported[rid] = {
            "key": key, "at": now.isoformat(),
            "caller": rec["job_id"], "job_id": rec["job_id"],
            "due": rec["due"]}

    state["boot_id"] = boot_id
    save_state(state_path, state)
    if not fresh:
        return []

    owners = load_owners(owners_path)
    groups = {}
    for item in fresh:
        chat = resolve_owner(item["caller"], owners)
        groups.setdefault(chat, []).append(item)

    if outbox is None:
        outbox = Outbox(state_dir, Ledger(state_dir))
    fired_new = sum(1 for i in fresh
                    if i["run_id"].startswith(FIRED_PREFIX))
    lines = [
        f"RECONCILE boot={boot_id[:8]} "
        f"booted={boot_time.isoformat()} new={len(fresh)} "
        f"owners={sum(1 for c in groups if c)}"
        + (f" fired={fired_new}" if fired_new else "")
        + (f" unreadable={unreadable}" if unreadable else "")]
    for chat, items in sorted(
            groups.items(), key=lambda kv: (kv[0] is None, kv[0] or "")):
        callers = sorted({i["caller"] for i in items})
        if chat is None:
            for item in items:
                lines.append(
                    f"UNRESOLVED caller={item['caller']} "
                    f"run={item['run_id']} job={item['job']} "
                    f"session={item['session']} "
                    f"evidence_age_min={item['evidence_age_min']}")
            continue
        ping_key = JOB_PREFIX + boot_id[:8] + "-" + chat[:8]
        full_items = [{
            "run_id": i["run_id"], "job": i["job"],
            "caller": i["caller"], "session": i["session"],
            "state": i["state"], "leg": i["leg"],
            "evidence_age_min": i["evidence_age_min"],
            **({"due": i["due"], "cause": i["cause"]}
               if "cause" in i else {}),
        } for i in items]
        detail = {
            "target_chat": chat,
            "boot_id": boot_id,
            "booted_at": boot_time.isoformat(),
            "items": full_items[:MAX_DETAIL_ITEMS],
            "more": max(0, len(items) - MAX_DETAIL_ITEMS),
        }
        # The detail caps its inline items; the complete set
        # the ping counts is preserved in the manifest the
        # detail points at — written for every group, so a
        # later pass's small group unions into the same set
        # rather than leaving the ping's earlier remainder
        # enumerable nowhere (a ping whose counted runs exist
        # in no store can never satisfy its ack condition).
        detail["items_ref"] = _write_items_manifest(
            state_dir, ping_key, full_items)
        _ping, created = outbox.add_or_coalesce(
            ping_key, now,
            "agent-due", body_ref=BODY_REF, detail=detail, now=now)
        lines.append(
            f"ORPHANS owner={chat} callers={','.join(callers)} "
            f"runs={len(items)} ping={'planted' if created else 'standing'}")
    return lines


DECL = {"name": "restart_reconcile",
        "summary": "Reconcile scheduler-server restarts "
                   "against standing runs. Takes no arguments."}


def main(argv):
    _result, code = paths.parse_argv(DECL, argv)
    if _result is None:
        return code
    try:
        lines = run()
    except OSError as exc:
        sys.stderr.write(f"restart-reconcile: cannot run: {exc}\n")
        return 3
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
