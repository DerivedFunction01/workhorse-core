"""Attention workers: the measure pass and the digest
assembly pass over the workbench attention store.

Second half of fold plan B2: the sensing system's two
supervised workers from the :8797 service (the capacity
collector's measure pass, attention/capacity.py, and
the digest assembly pass, attention/server.py's
_digest_pass) re-homed onto the B1 store
(lib/attention), behaviour unchanged:

- measure_pass runs the same collectors, in the legacy
  order, over a state view assembled from the store
  (server/attention_api.assemble_state — the B3
  assembly, reused, not reinvented), and writes each
  snapshot back as its own shape row, replacing only
  its own rows: a collector whose snapshot did not
  change writes nothing, and no other row is touched.
  The contracts sync's one non-shape output, the
  programs catalog, replaces only that catalog kind.
  A failed pass lands nothing and records the failure
  in the capacity_pass_error shape, the legacy merge
  discipline's shape.
- digest_pass is the legacy freshness discipline over
  the store: when the stored digest_assembly shape's
  fingerprint no longer matches the assembled state's,
  or the assembly is older than settings'
  digest_max_age_s, it recomputes through the legacy
  assemble_digest (same builder, same fingerprint) and
  stores the record into the digest_assembly shape,
  with the staffing measure's first-seen memory —
  the assembly's one state mutation — into the
  staffing_rows shape. Those two shapes are the only
  rows it writes.

Home: beside the endpoint in server/, not in
lib/attention. The lib is the store — one mutation
path, no builder imports (SPEC §1.1, census B1) — while
these passes are serve-process workers whose inputs
are the endpoint's assembled state view and the legacy
builder/collector packages; the census B234 re-point
target for the workers is the workbench serve
(pipeline/workrecord/server/).

Serve wiring (the cutover wiring): `workers()` below
is the registration the workbench serve's build_mount
merges into its supervised workers — the measure loop
on the legacy capacity cadence (a pass, then
max(60 s, capacity_collect_minutes) between passes)
and the digest loop in the legacy save-epoch form (a
pass whenever the store has been written since the
last pass, and at least every digest_max_age_s,
polling at digest_poll_s). The store has no in-process
epoch counter — it is written by several processes —
so the loop's epoch is the store files' identity
(size + mtime of the DB and its WAL sidecars): any
landed write moves it, and a pass that finds the
fingerprint unmoved recomputes nothing, as the legacy
worker's did. The legacy tick worker (waits engine,
action rules, continuation, 60 s) has no folded pass:
its continuation step mints sends into the ledger
plan A2 excludes from the store, so it is not re-homed
here — it stops with the :8797 service at cutover.

Settings and windows ride the legacy Settings seam
(attention.settings): digest windows 07:30 / 12:30 /
17:30 and the verdict vocabulary are the builders',
unchanged.
"""

from datetime import datetime
from pathlib import Path

from attention import server as attn_server
from attention.services import contracts
from attention.services.measure import (
    lanes,
    plans,
    records,
    staffing,
    stamps,
    venue,
    worktrees,
)
from attention.services.reads import digest as digest_mod
from attention.settings import Settings

from lib import attention as att

from . import attention_api as api

# The measure pass's shape rows: each collector's own
# snapshot key(s), in legacy collector order. The
# capacity pair rides the staffing collector;
# frontier_snapshot is the frontier collector's row —
# it predates the B1 SHAPE_KEYS list and is carried
# here so the pass loses no snapshot the legacy pass
# wrote; the assembly overlay below reads it back.
MEASURE_SHAPE_KEYS = (
    "capacity_snapshot", "capacity_error",
    "worktree_snapshot", "record_snapshot",
    "lane_snapshot", "consumption_snapshot",
    "unlanded_snapshot", "goal_snapshot",
    "stamp_snapshot", "blocked_snapshot",
    "venue_snapshot", "frontier_snapshot",
    "plan_snapshot", "digest_wb_snapshot",
)

# The digest pass's own rows (the legacy _ASSEMBLY_KEYS).
DIGEST_SHAPE_KEYS = ("digest_assembly", "staffing_rows")


def _assemble(db_path) -> dict:
    """The B3 state view, plus any shape row the B1
    SHAPE_KEYS list does not name (frontier_snapshot):
    the view the workers run over is the endpoint's,
    extended, never a second assembly. The extra rows
    ride in their stored JSON-native form too, as
    assemble_state serves its own shape payloads, with
    the same one stamp restoration applied."""
    state = api.assemble_state(db_path)
    for name in att.list_shape_names(db_path):
        if name not in state or state[name] is None:
            row = att.get_shape(db_path, name)
            if row is not None:
                state[name] = row["payload"]
                if name in api._SHAPE_AT_KEYS:
                    api._decode_shape_at(state, name)
    return state


def _put_shape(db_path, name, value, *, now) -> None:
    payload = api._jsonable(value)
    assembled_at = None
    fingerprint = None
    if isinstance(payload, dict):
        assembled_at = payload.get("assembled_at")
        if assembled_at is None and isinstance(payload.get("at"), str):
            assembled_at = payload["at"]
        fingerprint = payload.get("fingerprint")
    att.put_shape(db_path, name, payload,
                  assembled_at=assembled_at, fingerprint=fingerprint)


def measure_pass(db_path, *, settings=None, now=None) -> dict:
    """One measure pass over the store. Returns
    {"written": [shape names replaced], "programmes":
    bool, "error": None | "Type: message"} — on error
    nothing but the capacity_pass_error row landed."""
    settings = settings or Settings()
    now = now if now is not None else datetime.now().astimezone()
    working = _assemble(db_path)
    before_capacity = (api._jsonable(working.get("capacity_snapshot")),
                       api._jsonable(working.get("capacity_error")))
    before_error = api._jsonable(working.get("capacity_pass_error"))
    try:
        staffing.collect_capacity(working, settings, now)
        changed = {
            "worktree_snapshot": worktrees.collect(working, now),
            "record_snapshot": records.collect(working, now),
            "lane_snapshot": lanes.collect(working, now),
            "consumption_snapshot": records.collect_consumption(
                working, settings, now),
            "unlanded_snapshot": records.collect_unlanded(
                working, settings, now),
            "goal_snapshot": records.collect_goals(working, now),
            "stamp_snapshot": stamps.collect(working, settings, now),
            "venue_snapshot": venue.collect(working, settings, now),
            "frontier_snapshot": venue.collect_frontier(
                working, settings, now),
            "plan_snapshot": plans.collect(working, now),
            "digest_wb_snapshot": digest_mod.collect_wb_facts(
                working, settings, now),
        }
        # stamps.collect reports one flag for its pair.
        changed["blocked_snapshot"] = changed["stamp_snapshot"]
        contracts_changed = contracts.sync(working)
    except Exception as err:
        record = {"at": now.isoformat(),
                  "error": f"{type(err).__name__}: {err}"}
        att.put_shape(db_path, "capacity_pass_error", record,
                      assembled_at=now.isoformat())
        return {"written": [], "programmes": False,
                "error": record["error"]}
    # The legacy merge discipline, per row: the merge
    # runs when the capacity pair moved, a failure
    # record stands, or any collector reported change;
    # it writes the capacity pair, each flagged
    # collector's own snapshot, the programs catalog
    # when the contracts sync moved, and clears the
    # failure record — a collector that merely touched
    # its snapshot without reporting change (a setdefault
    # empty) lands nothing, exactly as the legacy merge
    # dropped it.
    after_capacity = (api._jsonable(working.get("capacity_snapshot")),
                      api._jsonable(working.get("capacity_error")))
    if not (after_capacity != before_capacity
            or working.get("capacity_pass_error")
            or contracts_changed
            or any(changed.values())):
        return {"written": [], "programmes": False, "error": None}
    written = []
    for key in ("capacity_snapshot", "capacity_error"):
        _put_shape(db_path, key, working.get(key), now=now)
        written.append(key)
    for key, flag in changed.items():
        if flag:
            _put_shape(db_path, key, working.get(key), now=now)
            written.append(key)
    programmes_written = False
    if contracts_changed:
        att.replace_catalog(
            db_path, "programmes",
            api._jsonable(working.get("programmes") or []))
        programmes_written = True
    if before_error is not None:
        _put_shape(db_path, "capacity_pass_error", None, now=now)
        written.append("capacity_pass_error")
    return {"written": written, "programmes": programmes_written,
            "error": None}


def digest_pass(db_path, *, settings=None, now=None,
                push_facts=None) -> bool:
    """One digest assembly pass over the store: True
    when a new assembly landed in the digest_assembly
    shape (with staffing_rows beside it). A fresh
    assembly — fingerprint matching, younger than
    digest_max_age_s — recomputes nothing. A failed
    pass is contained, as the legacy worker's was.
    `push_facts` is the legacy assemble_digest test
    seam, carried."""
    settings = settings or Settings()
    now = now if now is not None else datetime.now().astimezone()
    try:
        working = _assemble(db_path)
        record = working.get("digest_assembly") or {}
        fresh = (record.get("fingerprint")
                 == attn_server.digest_fingerprint(working))
        assembled_raw = record.get("assembled_at")
        assembled_at = (
            assembled_raw
            if isinstance(assembled_raw, datetime)
            else datetime.fromisoformat(assembled_raw)
            if assembled_raw
            else None
        )
        if (
            fresh
            and assembled_at is not None
            and (now - assembled_at).total_seconds()
            < settings.digest_max_age_s
        ):
            return False
        record = attn_server.assemble_digest(
            working, settings, now, push_facts)
        _put_shape(db_path, "digest_assembly", record, now=now)
        _put_shape(db_path, "staffing_rows",
                   working.get("staffing_rows", {}), now=now)
        return True
    except Exception:
        return False


# -- serve wiring: the supervised loops --------------------


def store_epoch(db_path):
    """The store's save epoch, read from outside it:
    (size, mtime_ns) for the DB and its WAL sidecars.
    Any landed write moves at least one entry; a
    missing store reads as the empty epoch."""
    epoch = []
    for suffix in ("", "-wal", "-shm"):
        path = Path(f"{db_path}{suffix}")
        try:
            stat = path.stat()
            epoch.append((stat.st_size, stat.st_mtime_ns))
        except OSError:
            epoch.append(None)
    return tuple(epoch)


def measure_loop(stop, db_path=None, *, settings=None) -> None:
    """The capacity collector's loop, legacy form: a
    pass, then a wait of max(60 s, the configured
    collect cadence) — panel reads cost tens of
    seconds, so the collection runs on its own slow
    cadence. The pass contains its own failures."""
    settings = settings or Settings()
    db_path = db_path or api.ATTN_DB
    while not stop.is_set():
        measure_pass(db_path, settings=settings)
        stop.wait(max(60.0, settings.capacity_collect_minutes * 60))


def digest_loop(stop, db_path=None, *, settings=None) -> None:
    """The digest assembly worker, legacy save-epoch
    form: a pass whenever a save the worker has not
    seen has landed (the store epoch moved), and at
    least every maximum-age interval for the inputs
    that move no store row — the run records on disk,
    the push items' git facts, the clock itself.
    Between passes it only compares the epoch: the
    check costs one stat per store file, and a pass
    that finds the fingerprint unmoved recomputes
    nothing."""
    settings = settings or Settings()
    db_path = db_path or api.ATTN_DB
    seen_epoch = None
    last_pass = None
    while not stop.is_set():
        now = datetime.now().astimezone()
        epoch = store_epoch(db_path)
        due = (
            seen_epoch is None
            or epoch != seen_epoch
            or last_pass is None
            or (now - last_pass).total_seconds()
            >= settings.digest_max_age_s
        )
        if due:
            digest_pass(db_path, settings=settings, now=now)
            seen_epoch = store_epoch(db_path)
            last_pass = now
        stop.wait(settings.digest_poll_s)


def workers(db_path=None, *, settings=None) -> dict:
    """The supervised workers the workbench serve runs
    for the folded sensing system, under their legacy
    names: the measure (capacity) loop and the digest
    loop, over the store at attention_store_path (the
    endpoint's ATTN_DB) unless a path is given."""
    db_path = db_path or api.ATTN_DB
    return {
        "attention-capacity": lambda stop: measure_loop(
            stop, db_path, settings=settings),
        "attention-digest": lambda stop: digest_loop(
            stop, db_path, settings=settings),
    }
