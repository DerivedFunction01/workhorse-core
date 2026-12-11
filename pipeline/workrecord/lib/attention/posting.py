"""Attention item posting: the direct writers' seam.

One slice of lib/attention: the in-process item writes
the scheduling-side watchers make (local-test-watch's
defect poster, the derivative-watcher's item poster).
Before the fold these writers constructed the retired
file store over attention-state.json and ran the
attention package's ingest over the whole state dict;
here the same ingest validation runs over a state view
assembled from this store in parts, and only the one
resulting item row is written back — the dedupe is the
ingest's own, keyed on handle + source_ref, so a re-post
updates the one item and reopens it if it was triaged
done, exactly as the file-store form did.

The ingest import is lazy and rides the pipeline path
seam, as the migration's attstore discipline does: the
store package itself imports nothing from the legacy
package at module load.
"""
import sys
from datetime import datetime

from ..paths import PIPELINE_ROOT
from .catalogs import list_catalog
from .handlers import list_handlers
from .items import list_items, upsert_item
from .shapes import get_kv


def _ingest():
    if str(PIPELINE_ROOT) not in sys.path:
        sys.path.insert(0, str(PIPELINE_ROOT))
    from attention.services.writes import ingest

    return ingest


def _jsonable(value):
    """Datetimes ride as ISO strings in stored records
    (the store's pinned convention, census B1)."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _jsonable(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_jsonable(val) for val in value]
    return value


def assemble_ingest_state(db_path) -> dict:
    """The state view the ingest validates over: the
    handler register, the live and archived items (the
    dedupe scans all of them), the kind/status
    catalogs, and the allowlist/muted kv rows."""
    state = {
        "handlers": list_handlers(db_path),
        "items": [
            {k: v for k, v in item.items()
             if k not in ("archived", "archived_at", "version")}
            for item in list_items(db_path, include_archived=True)
        ],
        "item_kinds": list_catalog(db_path, "item_kinds"),
        "status_codes": list_catalog(db_path, "status_codes"),
        "allowlist": get_kv(db_path, "allowlist") or [],
        "muted": get_kv(db_path, "muted") or [],
    }
    return _decode(state)


def _looks_like_datetime(value: str) -> bool:
    return len(value) >= 19 and value[4] == "-" and value[10] == "T"


def _decode(value):
    """Restore datetimes from ISO strings for the
    ingest's arithmetic — the attstore load heuristic,
    replicated at this seam only (the store's own reads
    stay decode-free, census B1)."""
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


def post_item(db_path, payload, now) -> dict:
    """One ingest-validated upsert into the store: the
    payload form and the handle + source_ref dedupe are
    the ingest's, unchanged. Returns the stored item."""
    ingest = _ingest()
    state = assemble_ingest_state(db_path)
    item = ingest.upsert_item(state, payload, now)
    return upsert_item(db_path, _jsonable(item))


def resolve_item(db_path, item_id) -> bool:
    """Mark one item done through the ingest's resolve
    (the disposition verb's second half): True when the
    item stood in the store, False when it did not —
    never an exception for a missing item."""
    ingest = _ingest()
    state = assemble_ingest_state(db_path)
    try:
        item = ingest.resolve_item(state, item_id, {"resolution": "done"})
    except Exception:
        return False
    upsert_item(db_path, _jsonable(item))
    return True
