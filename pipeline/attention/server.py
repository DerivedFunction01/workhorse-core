"""The serving shell on the platform serving core; it owns no logic, the services carry
every derivation. One lock around the whole cycle: no response is readable before its
save lands. The store path is explicit or the process refuses to start:
ATTENTION_DATA unset or fileless raises; no fallback."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from attention.capacity import _capacity_loop
from attention.errors import AppError, NotFound, problem_details
from attention.infra.attstore import _Encoder
from attention.infra.store import JsonFileStore, Store
from attention.services import programmes
from attention.services.dispatch import dispatch
from attention.services.measure import continuation
from attention.services.reads import derive, digest, model
from attention.services.waits import (
    action_rules,
    actions,
    engine,
    facts,
)
from attention.services.writes import freshness, ingest, writes
from attention.settings import Settings

PACKAGE_ROOT = Path(__file__).resolve().parent

# Security baseline (docs/fundamentals.md): set once here,
# at the shell, so every route inherits them.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def _load_core():
    spec = importlib.util.spec_from_file_location(
        "platform_serving", PACKAGE_ROOT.parent / "platform" / "serving.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


serving = _load_core()


class StoreBindingError(ValueError):
    """The explicit store binding is absent or names no
    file: a startup refusal, never a default."""


def make_store(settings: Settings) -> Store:
    if settings.data_path is None:
        raise StoreBindingError(
            "ATTENTION_DATA is not set — the attention "
            "surface binds its migrated store explicitly "
            "or not at all"
        )
    if not settings.data_path.is_file():
        raise StoreBindingError(
            f"ATTENTION_DATA names no file: "
            f"{settings.data_path} — the migrated store "
            f"is not in place"
        )
    return JsonFileStore(settings.data_path)


def _jsonable(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _jsonable(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_jsonable(val) for val in value]
    return value


def wait_view(wait: dict) -> dict:
    return _jsonable(
        {
            "wait_id": wait["id"],
            "handle": wait["handle"],
            "posted_by": wait.get("posted_by"),
            "wait_class": wait["wait_class"],
            "summary": wait["summary"],
            "decision": wait["decision"],
            "rule_id": wait["rule_id"],
            "owner_note": wait.get("owner_note"),
            "posted_at": wait["posted_at"],
            "decided_at": wait["decided_at"],
        }
    )


class _EpochStore:
    """The store, counting its saves: every write path lands through save_state, so the
    count is the invalidation signal the digest worker watches (an unseen save means
    the fingerprinted state may have moved). Loads do not advance it."""

    def __init__(self, inner: Store) -> None:
        self._inner = inner
        self.epoch = 0

    def load_state(self) -> dict:
        return self._inner.load_state()

    def save_state(self, state: dict) -> None:
        self._inner.save_state(state)
        self.epoch += 1


# The assembly's own keys: the record, and the staffing measure's first-seen memory
# (sole writer: the assembly, build_staffing). Neither is a fingerprint input: changes
# originate in an assembly, never in a write path it reacts to.
_ASSEMBLY_KEYS = ("digest_assembly", "staffing_rows")


def digest_fingerprint(state: dict) -> str:
    """The fingerprint: the canonical serialization of the state minus the assembly's
    own keys, hashed. Total by construction: every other key's writer moves it.
    External inputs move no state key; the maximum-age refresh bounds their lag."""
    view = {k: v for k, v in state.items() if k not in _ASSEMBLY_KEYS}
    blob = json.dumps(view, cls=_Encoder, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def assemble_digest(
    state: dict,
    settings: Settings,
    now: datetime,
    push_facts: dict | None = None,
) -> dict:
    """One assembly over a working copy: push facts derived once, payload from the
    route's builder, both normalized for storage. The one mutation (staffing memory)
    lands on the copy; the caller merges it back. `push_facts` is the test seam."""
    if push_facts is None:
        push_facts = facts.derive_push_facts(state, now)
    payload = digest.build_digest(state, settings, now, push_facts)
    return {
        "fingerprint": digest_fingerprint(state),
        "assembled_at": _jsonable(now),
        "push_facts": _jsonable(push_facts),
        "payload": _jsonable(payload),
    }


def _push_facts(state: dict, now: datetime) -> dict:
    """The push facts the read routes serve: the assembly's stored derivation when one
    has landed (facts measured at assembly time, as their verified_at says), derived
    live only before the first assembly."""
    record = state.get("digest_assembly") or {}
    stored = record.get("push_facts")
    if stored is not None:
        return stored
    return facts.derive_push_facts(state, now)


def build_mount(settings: Settings, store: Store):
    """This surface's mount and workers; returns (mount, workers). One lock is shared by
    the request cycle and the loops. The store is wrapped in the save-counting seam
    first, so every save advances the epoch the digest worker invalidates on."""
    store = _EpochStore(store)
    lock = threading.Lock()
    r = serving.Router()

    def decorate(reply, request):
        for name, value in SECURITY_HEADERS.items():
            reply.headers[name] = value
        origin = request.headers.get("Origin")
        if origin:
            reply.headers["Access-Control-Allow-Origin"] = origin
            reply.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            reply.headers["Access-Control-Allow-Headers"] = "Content-Type"
        return reply

    def pre_route(request):
        if request.method == "OPTIONS":
            return serving.Reply(204, b"", "text/plain")
        return None

    def error_mapper(exc):
        if isinstance(exc, AppError):
            correlation_id = uuid.uuid4().hex
            payload = problem_details(
                exc.code,
                exc.status,
                exc.message,
                correlation_id,
                getattr(exc, "field_errors", None),
            )
            return serving.Reply(
                exc.status,
                json.dumps(payload).encode("utf-8"),
                "application/problem+json",
                headers={"X-Correlation-Id": correlation_id},
            )
        return None

    def not_found(request):
        # The pinned shell's no-route answer is a problem,
        # in the surface's own error language.
        raise NotFound("No such route.")

    mount = serving.Mount(
        "attention",
        r,
        prepare_payload=_jsonable,
        dumps=lambda payload: json.dumps(payload),
        error_mapper=error_mapper,
        decorate=decorate,
        pre_route=pre_route,
        not_found=not_found,
    )

    def cycle(handler):
        """The dispatch cycle: under the one lock, load, evaluate waits and action
        rules, dispatch, save when anything moved. The save sits in a finally: a
        raising handler still lands the evaluation's moves."""

        def wrapped(request):
            with lock:
                now = datetime.now().astimezone()
                state = store.load_state()
                decided = engine.evaluate_waits(state, settings, now)
                acted = action_rules.evaluate_action_rules(state, settings, now)
                dirty = bool(decided) or bool(acted)
                try:
                    status, payload, handler_dirty = handler(state, now, request)
                except Exception:
                    if dirty:
                        store.save_state(state)
                    raise
                if dirty or handler_dirty:
                    store.save_state(state)
                return mount.json_reply(status, payload)

        return wrapped

    def body(request) -> dict:
        if not request.body:
            return {}
        try:
            data = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as err:
            from attention.errors import Validation

            raise Validation("body must be JSON", []) from err
        return data if isinstance(data, dict) else {}

    # -- routes (the pinned table, in its order) -----------
    def health(state, now, request):
        return (
            200,
            {
                "status": "ok",
                "contract": "api/1",
                "environment": settings.environment,
                "last_stackdump_at": None,
            },
            False,
        )

    def glance(state, now, request):
        push_facts = _push_facts(state, now)
        return 200, model.build_glance(state, settings, now, push_facts), False

    def today(state, now, request):
        push_facts = _push_facts(state, now)
        return 200, model.build_today(state, settings, now, push_facts), False

    def digest_route(state, now, request):
        record = state.get("digest_assembly") or {}
        if record.get("payload"):
            return 200, record["payload"], False
        push_facts = facts.derive_push_facts(state, now)
        return 200, digest.build_digest(state, settings, now, push_facts), False

    def rules(state, now, request):
        return (
            200,
            {
                "contract": "api/1",
                "rules": [model.rule_view(r, state) for r in state["rules"]],
            },
            False,
        )

    def registries(state, now, request):
        return 200, model.build_registries(state, now), False

    def programmes_route(state, now, request):
        return (
            200,
            {
                "contract": "api/1",
                "programmes": programmes.declarations(state),
            },
            False,
        )

    def sends(state, now, request):
        return 200, model.build_sends(state, now=now), False

    def sends_undispatched(state, now, request):
        return (
            200,
            {
                "contract": "api/1",
                "sends": [
                    model.send_view(s, now) for s in dispatch.undispatched(state, now)
                ],
            },
            False,
        )

    def send_claim(state, now, request):
        send = dispatch.claim(
            state, request.params["send_id"], body(request), settings, now
        )
        return 200, model.send_view(send, now), True

    def send_ack(state, now, request):
        send = dispatch.ack(state, request.params["send_id"], body(request), now)
        return 200, model.send_view(send, now), True

    def send_suppress(state, now, request):
        send = dispatch.suppress(state, request.params["send_id"], body(request), now)
        return 200, model.send_view(send, now), True

    def handler_view(state, now, request):
        handle = request.params["handle"]
        derived = derive.derive_for(state, settings, handle, now)
        push_facts = _push_facts(state, now)
        view = model.build_handler(state, settings, now, handle, derived, push_facts)
        if view is None:
            raise NotFound("No such handler.")
        return 200, view, False

    def wait_get(state, now, request):
        return 200, wait_view(ingest.get_wait(state, request.params["wait_id"])), False

    def presence(state, now, request):
        writes.set_presence(state, body(request))
        engine.evaluate_waits(state, settings, now)
        return 200, model.presence_view(state, now), True

    def item_action(state, now, request):
        item = actions.apply_item_action(
            state, settings, request.params["item_id"], body(request), now
        )
        return 200, model.item_view(item, state, now, settings), True

    def handler_action(state, now, request):
        result = actions.apply_handler_action(
            state, settings, request.params["handle"], body(request), now
        )
        return 200, result, True

    def handler_unmute(state, now, request):
        result = writes.unmute_type(state, request.params["handle"], body(request))
        return 200, result, True

    def handler_mute(state, now, request):
        result = writes.mute_type(state, request.params["handle"], body(request))
        return 200, result, True

    def digest_prefs(state, now, request):
        result = writes.set_digest_prefs(state, body(request))
        return 200, {"contract": "api/1", "digest_prefs": result}, True

    def rule_add(state, now, request):
        rule = writes.add_rule(state, body(request))
        engine.evaluate_waits(state, settings, now)
        # The response is the served rule view — labels
        # composed here, the one home (AC-13).
        return 201, model.rule_view(rule, state), True

    def rule_preview(state, now, request):
        data = body(request)
        would = engine.preview_rule(state, data.get("rule") or {}, settings, now)
        return 200, {"contract": "api/1", "would_fire": would}, False

    def vocab_add(write_fn):
        def route(state, now, request):
            return 201, write_fn(state, body(request)), True

        return route

    def handler_register(state, now, request):
        return 201, writes.register_handler(state, body(request)), True

    def programme_upsert(state, now, request):
        return 201, writes.upsert_programme(state, body(request)), True

    def item_upsert(state, now, request):
        item = ingest.upsert_item(state, body(request), now)
        return 201, model.item_view(item, state, now, settings), True

    def item_resolve(state, now, request):
        item = ingest.resolve_item(state, request.params["item_id"], body(request))
        return 200, model.item_view(item, state, now, settings), True

    def wait_post(state, now, request):
        wait = ingest.post_wait(state, body(request), now)
        engine.evaluate_waits(state, settings, now)
        return 201, wait_view(wait), True

    def dispatch_failure(state, now, request):
        result = writes.record_dispatch_failure(state, body(request), now)
        return 201, result, True

    def verification(state, now, request):
        result = writes.record_verification(state, body(request), now)
        return 201, result, True

    def handler_freshness(state, now, request):
        result = freshness.record_freshness(
            state, request.params["handle"], body(request), now
        )
        return 201, result, True

    def health_reply(request):
        """Health stands outside the cycle: its payload is constants, and liveness must
        not queue behind the cycle's lock and state load, or a slow cycle reads as a
        dead server. Wait evaluation stays with the state routes and loops."""
        status, payload, _dirty = health(None, None, request)
        return mount.json_reply(status, payload)

    r.add("GET", "/health", health_reply)
    r.add("GET", "/api/v1/glance", cycle(glance))
    r.add("GET", "/api/v1/today", cycle(today))
    r.add("GET", "/api/v1/digest", cycle(digest_route))
    r.add("GET", "/api/v1/rules", cycle(rules))
    r.add("GET", "/api/v1/registries", cycle(registries))
    r.add("GET", "/api/v1/programmes", cycle(programmes_route))
    r.add("GET", "/api/v1/sends", cycle(sends))
    r.add("GET", "/api/v1/sends/undispatched", cycle(sends_undispatched))
    r.add("POST", "/api/v1/sends/{send_id}/claim", cycle(send_claim))
    r.add("POST", "/api/v1/sends/{send_id}/ack", cycle(send_ack))
    r.add("POST", "/api/v1/sends/{send_id}/suppress", cycle(send_suppress))
    r.add("GET", "/api/v1/handlers/{handle}", cycle(handler_view))
    r.add("GET", "/api/v1/agent/waits/{wait_id}", cycle(wait_get))
    r.add("POST", "/api/v1/presence", cycle(presence))
    r.add("POST", "/api/v1/items/{item_id}/action", cycle(item_action))
    r.add("POST", "/api/v1/handlers/{handle}/action", cycle(handler_action))
    r.add("POST", "/api/v1/handlers/{handle}/freshness", cycle(handler_freshness))
    r.add("POST", "/api/v1/handlers/{handle}/unmute", cycle(handler_unmute))
    r.add("POST", "/api/v1/handlers/{handle}/mute", cycle(handler_mute))
    r.add("POST", "/api/v1/digest/prefs", cycle(digest_prefs))
    r.add("POST", "/api/v1/rules", cycle(rule_add))
    r.add("POST", "/api/v1/rules/preview", cycle(rule_preview))
    r.add(
        "POST", "/api/v1/vocab/status-codes", cycle(vocab_add(writes.add_status_code))
    )
    r.add("POST", "/api/v1/vocab/fields", cycle(vocab_add(writes.add_field)))
    r.add("POST", "/api/v1/vocab/classes", cycle(vocab_add(writes.add_wait_class)))
    r.add("POST", "/api/v1/vocab/templates", cycle(vocab_add(writes.add_template)))
    r.add("POST", "/api/v1/vocab/kinds", cycle(vocab_add(writes.add_item_kind)))
    r.add("POST", "/api/v1/handlers", cycle(handler_register))
    r.add("POST", "/api/v1/programmes", cycle(programme_upsert))
    r.add("POST", "/api/v1/agent/items", cycle(item_upsert))
    r.add("POST", "/api/v1/agent/items/{item_id}/resolve", cycle(item_resolve))
    r.add("POST", "/api/v1/agent/waits", cycle(wait_post))
    r.add("POST", "/api/v1/agent/dispatch-failures", cycle(dispatch_failure))
    r.add("POST", "/api/v1/agent/verifications", cycle(verification))

    workers = {
        "attention-tick": lambda stop: _tick_loop(stop, store, settings, lock),
        "attention-capacity": lambda stop: _capacity_loop(stop, store, settings, lock),
        "attention-digest": lambda stop: _digest_loop(stop, store, settings, lock),
    }
    return mount, workers


def _tick_pass(store: Store, settings: Settings, lock) -> None:
    """One evaluation tick (the pinned loop's body): time- based triggers
    cannot fire from request traffic alone, so the engine also runs on
    a clock. A failed pass is contained here, it never kills the serve."""
    try:
        now = datetime.now().astimezone()
        with lock:
            state = store.load_state()
            expired = False
            presence = state["presence"]
            expires = presence.get("expires_at")
            if presence["mode"] != "active" and expires is not None and expires <= now:
                presence["mode"] = "active"
                presence["expires_at"] = None
                expired = True
            # The attention fold: the tick mints no shadow items from wb/scheduler
            # records (wb is the record of truth), and dispatch is retired: sends are
            # born settled in the waits engine, so nothing is claimed or enqueued.
            armed = programmes.ingest_armed(state, settings.armed_dir, now)
            cleared = facts.clear_resolved(state, now)
            fired = engine.evaluate_waits(state, settings, now)
            lapsed = engine.evaluate_expiry(state, now)
            acted = action_rules.evaluate_action_rules(state, settings, now)
            pinged = continuation.run_pass(state, settings, now)
            if fired or lapsed or acted or expired or cleared or armed or pinged:
                store.save_state(state)
    except Exception:
        pass  # a failed tick never kills the serve


def _tick_loop(stop, store: Store, settings: Settings, lock) -> None:
    while not stop.wait(60):
        _tick_pass(store, settings, lock)


def _digest_pass(
    store: Store, settings: Settings, lock, now: datetime | None = None
) -> bool:
    """One assembly pass: a fingerprint mismatch or old age recomputes it (load and
    build outside the request lock), merging record and memory back under the lock.
    True when a new assembly landed; a failed pass never kills the serve."""
    try:
        now = now or datetime.now().astimezone()
        working = store.load_state()
        record = working.get("digest_assembly") or {}
        fresh = record.get("fingerprint") == digest_fingerprint(working)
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
            and (now - assembled_at).total_seconds() < settings.digest_max_age_s
        ):
            return False
        record = assemble_digest(working, settings, now)
        with lock:
            current = store.load_state()
            current["digest_assembly"] = record
            current["staffing_rows"] = working.get("staffing_rows", {})
            store.save_state(current)
        return True
    except Exception:
        return False


def _digest_loop(stop, store: _EpochStore, settings: Settings, lock) -> None:
    """The digest worker: a pass whenever an unseen save lands (via the save epoch), and
    at least every maximum-age interval for inputs moving no state key (run records,
    git facts, the clock). Between passes it only compares the epoch."""
    seen_epoch: int | None = None
    last_pass: datetime | None = None
    while not stop.is_set():
        now = datetime.now().astimezone()
        due = (
            seen_epoch is None
            or store.epoch != seen_epoch
            or last_pass is None
            or (now - last_pass).total_seconds() >= settings.digest_max_age_s
        )
        if due:
            _digest_pass(store, settings, lock, now)
            seen_epoch = store.epoch
            last_pass = now
        stop.wait(settings.digest_poll_s)


def main() -> int:
    """The standalone entry: the same refusal, mount, and
    workers the one process uses."""
    settings = Settings.from_env()
    try:
        store = make_store(settings)
    except StoreBindingError as exc:
        print(f"attention: {exc}")
        return 2
    mount, workers = build_mount(settings, store)
    listener = serving.Listener(mount, settings.host, settings.port)
    print(f"owner-attention on http://{settings.host}:{settings.port}")
    return serving.serve([listener], workers=workers)


if __name__ == "__main__":
    raise SystemExit(main())
