"""One-time migration: frozen attention-state.json -> attention.db.

Run once at cutover:
  python3 -m workrecord.lib.attention.migrate --source <frozen.json> --db <attention.db>

This is a one-time tool, not a live code path: nothing in
any serving path may import it, and it is deleted or
moved to the archive with the frozen file after the run.
Behaviour (census B1, Migration): refuse a non-empty
target; read the source exactly once; apply the attstore
empty_state merge + backfill discipline when the legacy
attstore is importable (else a plain merge over the same
top-level defaults); split items open->archived=0 /
done->archived=1; skip sends + dispatch_failures and
report their counts as archived-not-carried; verify
per-table counts and the digest fingerprint, and on any
mismatch abort with the DB removed.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from .catalogs import replace_catalog
from .constants import (CATALOG_ID_FIELDS, EXCLUDED_KEYS, KV_KEYS,
                        SHAPE_KEYS, MigrationError)
from .handlers import put_handler, put_handler_freshness, put_handler_status
from .items import upsert_item
from .shapes import append_owner_action, put_kv, put_shape
from .store import connect

_TABLES = ("items", "handlers", "handler_freshness", "handler_status",
           "catalogs", "shapes", "owner_actions", "kv")


def _is_nonempty(db_path) -> bool:
    db_path = Path(db_path)
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return False
    try:
        conn = connect(db_path)
    except Exception:
        return True
    try:
        for table in _TABLES:
            try:
                n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except Exception:
                continue
            if n:
                return True
        return False
    finally:
        conn.close()


def _remove_db(db_path):
    for suffix in ("", "-wal", "-shm"):
        try:
            Path(f"{db_path}{suffix}").unlink()
        except OSError:
            pass


def _apply_attstore_discipline(raw: dict) -> dict:
    """empty_state() merge + backfill() via the legacy
    attstore when importable; a plain merge otherwise
    (synthetic fixtures in tests carry no seed need)."""
    try:
        from ..paths import PIPELINE_ROOT as repo_pipeline
        if str(repo_pipeline) not in sys.path:
            sys.path.insert(0, str(repo_pipeline))
        # Loaded by path, not imported: this one-time tool
        # must not become a serving-path dependency on the
        # legacy package (import-isolation).
        import importlib.util
        attstore_path = repo_pipeline / "attention" / "infra" / "attstore.py"
        spec = importlib.util.spec_from_file_location("attstore_migration_source", attstore_path)
        attstore = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(attstore)
        merged = attstore.empty_state()
        # empty_state carries datetime-free JSON shapes; the
        # raw source rides as parsed (ISO strings stay strings).
        merged.update(raw)
        return attstore.backfill(merged)
    except Exception:
        merged = {"handlers": [], "items": [], "handler_status": {},
                  "handler_freshness": {}, "programmes": [],
                  "owner_actions": []}
        merged.update(raw)
        return merged


def _fingerprint(payload) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def migrate(source_path, db_path) -> dict:
    source_path, db_path = Path(source_path), Path(db_path)
    if _is_nonempty(db_path):
        raise MigrationError(f"refusing to migrate into a non-empty target: {db_path}")
    with open(source_path, encoding="utf-8") as fh:
        raw = json.load(fh)  # the source is read exactly once
    state = _apply_attstore_discipline(raw)
    excluded = {k: len(state.get(k) or []) for k in EXCLUDED_KEYS}
    try:
        _write_all(state, db_path)
        counts = _verify(state, db_path)
    except Exception:
        _remove_db(db_path)
        raise
    return {"db": str(db_path), "counts": counts,
            "archived_not_carried": excluded}


def _write_all(state, db_path):
    conn = connect(db_path, create=True)
    conn.close()
    for item in state.get("items") or []:
        upsert_item(db_path, item)
    for handler in state.get("handlers") or []:
        put_handler(db_path, handler)
    for handle, rec in (state.get("handler_freshness") or {}).items():
        put_handler_freshness(db_path, handle, rec)
    for handle, rec in (state.get("handler_status") or {}).items():
        put_handler_status(db_path, handle, rec)
    for kind in CATALOG_ID_FIELDS:
        rows = state.get("programmes") if kind == "programmes" else state.get(kind)
        if rows:
            replace_catalog(db_path, kind, rows)
    for action in state.get("owner_actions") or []:
        if action.get("id"):
            append_owner_action(db_path, action)
    for name in SHAPE_KEYS:
        if name in state and state.get(name) is not None:
            payload = state[name]
            fp = payload.get("fingerprint") if isinstance(payload, dict) else None
            at = payload.get("assembled_at") if isinstance(payload, dict) else None
            put_shape(db_path, name, payload, assembled_at=at, fingerprint=fp)
    # presence_seen is a scalar shape row as well.
    if state.get("presence_seen") is not None:
        put_shape(db_path, "presence_seen", state["presence_seen"])
    for key in KV_KEYS:
        if key in state and state.get(key) is not None:
            put_kv(db_path, key, state[key])


def _counts(db_path) -> dict:
    conn = connect(db_path)
    try:
        out = {}
        for table in _TABLES:
            out[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        out["items_open"] = conn.execute("SELECT COUNT(*) FROM items WHERE archived=0").fetchone()[0]
        out["items_archived"] = conn.execute("SELECT COUNT(*) FROM items WHERE archived=1").fetchone()[0]
        return out
    finally:
        conn.close()


def _verify(state, db_path) -> dict:
    counts = _counts(db_path)
    items = state.get("items") or []
    expected = {
        "items": len(items),
        "items_open": sum(1 for i in items if i.get("triage") != "done"),
        "items_archived": sum(1 for i in items if i.get("triage") == "done"),
        "handlers": len(state.get("handlers") or []),
        "handler_freshness": len(state.get("handler_freshness") or {}),
        "handler_status": len(state.get("handler_status") or {}),
        "owner_actions": sum(1 for a in (state.get("owner_actions") or []) if a.get("id")),
    }
    for key, want in expected.items():
        if counts[key] != want:
            raise MigrationError(f"count mismatch for {key}: wrote {counts[key]}, source has {want}")
    digest = state.get("digest_assembly")
    if isinstance(digest, dict) and digest.get("fingerprint"):
        conn = connect(db_path)
        try:
            row = conn.execute("SELECT fingerprint FROM shapes WHERE name='digest_assembly'").fetchone()
        finally:
            conn.close()
        if row is None or row[0] != digest["fingerprint"]:
            raise MigrationError("digest fingerprint mismatch after migration")
        counts["digest_fingerprint"] = digest["fingerprint"]
    counts["shapes_fingerprint"] = _fingerprint({k: state.get(k) for k in SHAPE_KEYS if k in state})
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="attention-migrate")
    parser.add_argument("--source", required=True)
    parser.add_argument("--db", required=True)
    args = parser.parse_args(argv)
    report = migrate(args.source, args.db)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
