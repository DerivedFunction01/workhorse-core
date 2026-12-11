"""Register API: the work register's endpoint surface
(work-register plan §2/§4 S1).

The register rides the workbench service on the
attention fold's pattern: all store access goes
through lib/register — this module holds no SQL — and
the writer's typed refusals (RegisterError) cross the
seam as ApiError with their status intact (400 invalid
write, 404 missing row, 409 state conflict).

- GET  /api/v1/register/programmes
- POST /api/v1/register/programmes          {slug}
- GET  /api/v1/register/items?program=&state=
- GET  /api/v1/register/items/{id}
- GET  /api/v1/register/items/{id}/events
- POST /api/v1/register/items               {program, title, ...}
- POST /api/v1/register/items/{id}/claim    {lane, checkpoint_due}
- POST /api/v1/register/items/{id}/checkpoint {checkpoint_due, note}
- POST /api/v1/register/items/{id}/transition {to, citation, ...}

Every write body carries `actor` — the caller the
audit events attribute the write to (the lane CLI's
caller name rides it, S2). Autoinit (plan §2.5) is the
store's own connect: init_store() runs at mount, so a
service start creates/migrates the DB with no manual
step, and a program's space auto-creates on its
first discovery POST or first item write.
"""

from lib import register as reg

from . import config as cfgmod
from .common import CFG, ApiError

REG_DB = cfgmod.register_store_path(CFG)

ROUTES = (
    ("GET", "/api/v1/register/programmes", "programmes"),
    ("POST", "/api/v1/register/programmes", "ensure_programme"),
    ("GET", "/api/v1/register/items", "items"),
    ("GET", "/api/v1/register/items/{id}", "item_detail"),
    ("GET", "/api/v1/register/items/{id}/events", "item_events"),
    ("POST", "/api/v1/register/items", "create_item"),
    ("POST", "/api/v1/register/items/{id}/claim", "claim_item"),
    ("POST", "/api/v1/register/items/{id}/checkpoint",
     "checkpoint_item"),
    ("POST", "/api/v1/register/items/{id}/transition",
     "transition_item"),
)


def init_store(db_path=None):
    """Boot autoinit (plan §2.5): open the store once at
    mount so the DB and schema exist from service start,
    empty and queryable, before any request arrives."""
    conn = reg.connect(db_path or REG_DB, create=True)
    conn.close()


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except reg.RegisterError as exc:
        raise ApiError(exc.status, exc.message) from exc


def programmes(db_path=None):
    return {"programmes": _guard(
        reg.list_programmes, db_path or REG_DB)}


def ensure_programme(payload, db_path=None):
    row = _guard(reg.ensure_programme, db_path or REG_DB,
                 payload.get("slug"), payload.get("actor") or "")
    return 201, {"programme": row}


def items(query, db_path=None):
    rows = _guard(reg.list_items, db_path or REG_DB,
                  programme=query.get("programme") or None,
                  state=query.get("state") or None)
    return {"items": rows}


def item_detail(item_id, db_path=None):
    return {"item": _guard(reg.get_item, db_path or REG_DB, item_id)}


def item_events(item_id, db_path=None):
    return {"events": _guard(
        reg.list_events, db_path or REG_DB, item_id)}


def create_item(payload, db_path=None):
    item = _guard(reg.create_item, db_path or REG_DB, payload,
                  payload.get("actor") or "")
    return 201, {"item": item}


def claim_item(item_id, payload, db_path=None):
    item = _guard(reg.claim, db_path or REG_DB, item_id,
                  payload.get("lane"),
                  payload.get("actor") or "",
                  payload.get("checkpoint_due"))
    return {"item": item}


def checkpoint_item(item_id, payload, db_path=None):
    item = _guard(reg.checkpoint, db_path or REG_DB, item_id,
                  payload.get("actor") or "",
                  payload.get("checkpoint_due"),
                  payload.get("note"))
    return {"item": item}


def transition_item(item_id, payload, db_path=None):
    item = _guard(reg.transition, db_path or REG_DB, item_id,
                  payload.get("to"), payload.get("actor") or "",
                  payload.get("citation"),
                  payload.get("evidence_ref"),
                  payload.get("detail"))
    return {"item": item}


def mount(router, *, reply, body):
    """Register the register's routes on the workbench
    router and run boot autoinit — the route list of
    record is ROUTES above. Handlers take the request
    alone, except the payload writes, which take the
    decoded body (and their path id)."""
    init_store()

    def serve_reply(status, payload):
        return reply(status, payload)

    for method, pattern, name in ROUTES:
        fn = globals()[name]
        if name in ("item_detail", "item_events"):
            handler = (lambda fn: lambda request: serve_reply(
                200, fn(request.params["id"])))(fn)
        elif name == "items":
            handler = (lambda fn: lambda request: serve_reply(
                200, fn(request.query)))(fn)
        elif name in ("ensure_programme", "create_item"):
            handler = (lambda fn: lambda request: serve_reply(
                *fn(body(request))))(fn)
        elif name in ("claim_item", "checkpoint_item",
                      "transition_item"):
            handler = (lambda fn: lambda request: serve_reply(
                200, fn(request.params["id"], body(request))))(fn)
        else:
            handler = (lambda fn: lambda request: serve_reply(
                200, fn()))(fn)
        router.add(method, pattern, handler)
