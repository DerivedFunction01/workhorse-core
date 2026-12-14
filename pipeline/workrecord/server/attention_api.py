"""Attention API: the folded registry/freshness surface.

One slice of the companion server (attention-system fold
plan B2/B3): the handler registry + freshness API and
the digest/glance reads, re-homed from the :8797
attention service to the workbench, serving the same
payload forms the :8797 service serves today:

- GET  /api/v1/registries
- GET  /api/v1/glance
- GET  /api/v1/digest
- GET  /api/v1/handlers/{handle}
- POST /api/v1/presence                    {mode, expires_at, expectation}
- POST /api/v1/presence-window             {windows: [{start, end}]}
- POST /api/v1/handlers                    {handle, label, thread_id}
- POST /api/v1/handlers/{handle}/freshness {verdict, binding_state,
  bound_chat, seat_chat, last_evidence, declaration_age_days, cause}

All store access goes through lib/attention — this
module holds no SQL (the one-mutation-path rule, SPEC
§1.1). Payload construction delegates to the attention
read-model builders and the registry/freshness writers
over a state view assembled from the store, so the
served forms are the :8797 forms by construction; the
writers' validation (the freshness vocabulary refusal
included) is theirs, and their typed refusals cross
this seam as ApiError with the status and field errors
intact.

The store itself never decodes on read (census B1):
records ride as ISO strings. The builders, like the
:8797 service's in-memory state, do datetime arithmetic
over the record-level parts, so the assembled view
restores datetimes there with the attstore load
heuristic, replicated here at the serve seam only.
Shape payloads are the exception: they round-trip in
their stored JSON-native form, because the measure
collectors build fresh snapshots from JSON sources
and compare them against the stored ones — a decoded
datetime on the stored side reads as change on every
pass. Stamps nested inside a snapshot are the
builders' own to parse (the _as_dt / _presence_expiry
discipline, which takes both forms), with one
convicted exception: the capacity snapshot's own
top-level `at`, which its writer stamps as a datetime
(`"at": now`) and build_staffing subtracts from `now`
unparsed, exactly as the legacy in-memory state
carried it — assemble_state restores that one field
(see _SHAPE_AT_KEYS). Every other shape field keeps
the stored form: the digest workbench snapshot's `at`
included, since its own writer stamps the ISO string,
and the goal snapshot's nested declaration stamps,
which the goals collector compares against the goals
file's strings.

Mount point: server/serving.py build_mount registers
ROUTES beside the message routes (the reply/body seam
there); the route handlers below take plain values, so
the table is also directly callable in tests.
"""

from datetime import datetime

from attention.errors import AppError
from attention.services.reads import derive, model
from attention.services.reads import digest as digest_mod
from attention.services.waits import facts
from attention.services.writes import freshness, writes
from attention.settings import Settings
from lib import attention as att
from lib import util

from . import config as cfgmod
from .common import CFG, ApiError

ATTN_DB = cfgmod.attention_store_path(CFG)

# The route table serving.build_mount registers stands
# with the mount below (one table, of record).


# State keys the builders index directly; an absent
# store row serves the empty form, as a fresh :8797
# state's skeleton does.
def _state_defaults() -> dict:
    return {
        "programmes": [],
        "rules": [],
        "status_codes": [],
        "fields": [],
        "wait_classes": [],
        "templates": [],
        "item_kinds": [],
        "action_rules": [],
        "handler_status": {},
        "handler_freshness": {},
        "owner_actions": [],
        "waits": [],
        "action_log": [],
        "verifications": [],
        "muted": [],
        "allowlist": [],
        "armed_rows": [],
        "source_health": {},
        "staffing_rows": {},
        "digest_assembly": None,
        "presence": {"mode": "active", "expires_at": None, "expectation": ""},
    }


def _looks_like_datetime(value: str) -> bool:
    return len(value) >= 19 and value[4] == "-" and value[10] == "T"


def _decode(value):
    """Restore datetimes from ISO strings — the attstore
    load heuristic, replicated at this serve seam (the
    store's own reads stay decode-free, census B1)."""
    if isinstance(value, dict):
        return {key: _decode(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_decode(val) for val in value]
    if isinstance(value, str) and _looks_like_datetime(value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return value
    return value


def _jsonable(value):
    """The served-JSON normalization (the :8797 shell's):
    datetimes ride as ISO strings."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _jsonable(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_jsonable(val) for val in value]
    return value


# Shape payloads whose top-level `at` the assembly
# restores as a datetime (see the module docstring):
# the census of shape consumers found exactly one
# field a builder treats as a datetime unparsed —
# build_staffing's subtraction over the capacity
# snapshot's `at`, the one flat snapshot whose writer
# stamps a datetime object. The other flat snapshot,
# digest_wb_snapshot, stamps its `at` as an ISO string
# by construction and is read through _as_dt, so it is
# deliberately not named here; the per-slug snapshots
# carry no top-level `at` at all.
_SHAPE_AT_KEYS = ("capacity_snapshot",)


def _decode_shape_at(state: dict, name: str) -> None:
    """Restore one shape payload's top-level `at` stamp
    as a datetime, in place, when it carries the stored
    ISO-string form. Any other payload — no `at`, a
    non-string `at`, an unparseable one — is left in
    its stored form."""
    payload = state.get(name)
    if not isinstance(payload, dict):
        return
    at = payload.get("at")
    if isinstance(at, str) and _looks_like_datetime(at):
        try:
            payload["at"] = datetime.fromisoformat(at)
        except ValueError:
            pass


def assemble_state(db_path) -> dict:
    """The state view the builders read, assembled from
    the store in parts — handlers, freshness, status,
    catalogs, programs, items (live and archived; the
    builders filter), shapes, kv, and the owner-action
    audit. Sends are excluded per plan A2: the view
    carries the empty list the builders expect."""
    state = _state_defaults()
    state["handlers"] = att.list_handlers(db_path)
    state["handler_freshness"] = att.list_handler_freshness(db_path)
    state["handler_status"] = att.list_handler_status(db_path)
    for kind in att.CATALOG_KINDS:
        rows = att.list_catalog(db_path, kind)
        if rows:
            state[kind] = rows
    state["items"] = [
        {
            k: v
            for k, v in item.items()
            if k not in ("archived", "archived_at", "version")
        }
        for item in att.list_items(db_path, include_archived=True)
    ]
    state["owner_actions"] = att.list_owner_actions(db_path)
    for name in att.SHAPE_KEYS:
        row = att.get_shape(db_path, name)
        if row is not None:
            state[name] = row["payload"]
            if name == "presence":
                # The declaration instant: the read
                # model's schedule evaluation prices a
                # no-expiry declaration from the store's
                # own stamp for the record.
                state["presence_declared_at"] = row["stored_at"]
    # The presence window (the owner's instance data:
    # wall times + zone) rides beside the shapes; absent
    # a stored record the domain defaults stand.
    window_row = att.get_shape(db_path, "presence_window")
    if window_row is not None:
        state["presence_window"] = window_row["payload"]
    for key in att.KV_KEYS:
        value = att.get_kv(db_path, key)
        if value is not None:
            state[key] = value
    state["sends"] = []
    # The decode covers the record-level parts only;
    # the shape payloads loaded above keep their stored
    # JSON-native form (see the module docstring), apart
    # from the one convicted stamp field, restored here.
    shapes = {name: state.pop(name) for name in att.SHAPE_KEYS if name in state}
    state = _decode(state)
    state.update(shapes)
    for name in _SHAPE_AT_KEYS:
        _decode_shape_at(state, name)
    return state


def _push_facts(state, now):
    """The push facts the read routes serve: the digest
    assembly's stored derivation when one has landed,
    derived live only before the first assembly — the
    :8797 digest route's own fallback discipline."""
    stored = (state.get("digest_assembly") or {}).get("push_facts")
    if stored is not None:
        return stored
    return facts.derive_push_facts(state, now)


def _api_error(exc: AppError) -> ApiError:
    extra = {}
    field_errors = getattr(exc, "field_errors", None)
    if field_errors is not None:
        extra["field_errors"] = field_errors
    return ApiError(exc.status, exc.message, **extra)


def _now(now):
    """A given instant, else the current one — from the
    workrecord lib's homed now helper (lib.util now_iso,
    the date family's 'now' home), parsed back to a
    datetime for the builders."""
    return now if now is not None else util.parse_iso(util.now_iso())


# -- reads -------------------------------------------------


def registries(db_path=None, *, now=None) -> dict:
    """GET /api/v1/registries: handlers + the freshness
    registry, in the :8797 build_registries form."""
    state = assemble_state(db_path or ATTN_DB)
    return model.build_registries(state, _now(now))


def glance(db_path=None, *, now=None, settings=None) -> dict:
    """GET /api/v1/glance, over the assembled state."""
    state = assemble_state(db_path or ATTN_DB)
    now = _now(now)
    return model.build_glance(
        state, settings or Settings(), now, _push_facts(state, now)
    )


def digest(db_path=None, *, now=None, settings=None) -> dict:
    """GET /api/v1/digest: the stored digest_assembly
    shape's payload when one has landed; before the
    first assembly, built live by the same builder the
    :8797 route falls back to."""
    state = assemble_state(db_path or ATTN_DB)
    record = state.get("digest_assembly") or {}
    if record.get("payload"):
        return record["payload"]
    now = _now(now)
    push_facts = facts.derive_push_facts(state, now)
    return digest_mod.build_digest(state, settings or Settings(), now, push_facts)


def handler_detail(handle, db_path=None, *, now=None, settings=None) -> dict:
    """GET /api/v1/handlers/{handle}: the handler detail
    view (the reconciler's evidence read)."""
    state = assemble_state(db_path or ATTN_DB)
    now = _now(now)
    settings = settings or Settings()
    derived = derive.derive_for(state, settings, handle, now)
    view = model.build_handler(
        state, settings, now, handle, derived, _push_facts(state, now)
    )
    if view is None:
        raise ApiError(404, "No such handler.")
    return view


# -- writes ------------------------------------------------


def set_presence(payload, db_path=None, *, now=None):
    """POST /api/v1/presence {mode, expires_at,
    expectation}: the owner's presence declaration, in
    the :8797 route's form (200 with the served presence
    view). The fold's route table carried the presence
    reads and never this write, so no UI surface could
    move the state — the seam (the attention writer over
    the assembled state, the shape store under it)
    existed; this is its mount. Validation refusals
    cross as ApiError with the field errors intact."""
    db_path = db_path or ATTN_DB
    now = _now(now)
    state = assemble_state(db_path)
    try:
        record = writes.set_presence(state, payload)
    except AppError as exc:
        raise _api_error(exc) from exc
    att.put_shape(db_path, "presence", _jsonable(record))
    state["presence_declared_at"] = now
    return 200, model.presence_view(state, now)


def set_presence_window(payload, db_path=None, *, now=None):
    """POST /api/v1/presence-window {windows}: the
    schedule write (the Settings editor's save) — the
    away windows list stored as the presence_window
    record, its zone riding through untouched (200 with
    the served presence view, whose window face is the
    stored schedule). Validation refusals cross as
    ApiError with the field errors intact."""
    db_path = db_path or ATTN_DB
    now = _now(now)
    state = assemble_state(db_path)
    try:
        record = writes.set_presence_window(state, payload)
    except AppError as exc:
        raise _api_error(exc) from exc
    att.put_shape(db_path, "presence_window", _jsonable(record))
    return 200, model.presence_view(state, now)


def register_handler(payload, db_path=None):
    """POST /api/v1/handlers {handle, label, thread_id}:
    the registry write, 201 with the stored handler row
    in the :8797 register_handler form."""
    db_path = db_path or ATTN_DB
    state = assemble_state(db_path)
    try:
        entry = writes.register_handler(state, payload)
    except AppError as exc:
        raise _api_error(exc) from exc
    att.put_handler(db_path, _jsonable(entry))
    return 201, _jsonable(entry)


def record_freshness(handle, payload, db_path=None, *, now=None):
    """POST /api/v1/handlers/{handle}/freshness: the
    composed verdict record, validated against the
    served freshness registry's vocabularies (a verdict,
    binding state, or cause outside it refuses, as does
    retired-with-cause carrying no cause), stored
    verbatim with last_reconcile_at stamped here. 201
    with the :8797 acknowledgement form."""
    db_path = db_path or ATTN_DB
    now = _now(now)
    state = assemble_state(db_path)
    try:
        result = freshness.record_freshness(state, handle, payload, now)
    except AppError as exc:
        raise _api_error(exc) from exc
    record = state["handler_freshness"][handle]
    att.put_handler_freshness(db_path, handle, _jsonable(record))
    return 201, result


def agent_item_post(payload, db_path=None, *, now=None):
    """POST /api/v1/agent/items: the agent item intake
    the attention CLI posts to — the fold's own posting
    seam (lib posting.post_item: the ingest's payload
    form and handle + source_ref dedupe, unchanged),
    stored in this serve's store. 201 with the stored
    item. The route's absence after the client was
    repointed at this serve left every CLI post at a
    404; the seam existed, the mount did not."""
    db_path = db_path or ATTN_DB
    try:
        item = att.post_item(db_path, payload, _now(now))
    except AppError as exc:
        raise _api_error(exc) from exc
    return 201, item


def agent_item_resolve(item_id, payload, db_path=None):
    """POST /api/v1/agent/items/{item_id}/resolve: mark
    one item done through the same posting seam. 200
    with the stored item; an item the store does not
    hold answers 404."""
    db_path = db_path or ATTN_DB
    if not att.resolve_item(db_path, item_id):
        raise ApiError(404, "No such item.")
    return 200, att.get_item(db_path, item_id)


# -- routes ------------------------------------------------

# The route table serving.build_mount registers, in the
# :8797 table's relative order for these routes.
ROUTES = (
    ("GET", "/api/v1/registries", "registries"),
    ("GET", "/api/v1/glance", "glance"),
    ("GET", "/api/v1/digest", "digest"),
    ("GET", "/api/v1/handlers/{handle}", "handler_detail"),
    ("POST", "/api/v1/presence", "set_presence"),
    ("POST", "/api/v1/presence-window", "set_presence_window"),
    ("POST", "/api/v1/handlers", "register_handler"),
    ("POST", "/api/v1/handlers/{handle}/freshness", "record_freshness"),
    ("POST", "/api/v1/agent/items", "agent_item_post"),
    ("POST", "/api/v1/agent/items/{item_id}/resolve", "agent_item_resolve"),
)


def mount(router, *, reply, body):
    """Register the fold's routes on the workbench
    router — the route list of record is ROUTES above.
    Handlers take the request alone, except the payload
    writes, which take the decoded body (and the
    freshness write its path handle).

    The handed-in reply is wrapped once, here: every
    route's payload crosses _jsonable at this single
    point before the shell serializes it. The builders'
    payloads carry the datetimes assemble_state restores
    (a catalog row's `at` stamp is the registries
    specimen), and the shell's serializer is plain JSON
    — a route answering unnormalized 500s on the wire
    while its in-process form looks sound. No route can
    skip the normalization, because no route touches
    the raw reply."""

    def serve_reply(status, payload):
        return reply(status, _jsonable(payload))

    for method, pattern, name in ROUTES:
        fn = globals()[name]
        if name == "handler_detail":
            handler = (
                lambda fn: (
                    lambda request: serve_reply(200, fn(request.params["handle"]))
                )
            )(fn)
        elif name in (
            "register_handler",
            "agent_item_post",
            "set_presence",
            "set_presence_window",
        ):
            handler = (lambda fn: lambda request: serve_reply(*fn(body(request))))(fn)
        elif name == "record_freshness":
            handler = (
                lambda fn: (
                    lambda request: serve_reply(
                        *fn(request.params["handle"], body(request))
                    )
                )
            )(fn)
        elif name == "agent_item_resolve":
            handler = (
                lambda fn: (
                    lambda request: serve_reply(
                        *fn(request.params["item_id"], body(request))
                    )
                )
            )(fn)
        else:
            handler = (lambda fn: lambda request: serve_reply(200, fn()))(fn)
        router.add(method, pattern, handler)
