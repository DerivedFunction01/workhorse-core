"""The attention store: items, handlers, freshness, catalogs, shapes.

THE mutation path for the folded attention dataset
(plan B1). Schema version 1 (PRAGMA user_version),
stdlib sqlite3, WAL + busy_timeout, one short
BEGIN IMMEDIATE per mutation, per-row version
compare-and-swap - the lib/registry form. The CLI and
the server both call lib/; the server holds no SQL.

The one-time migration entry point (migrate.py) is
deliberately NOT re-exported here: no serving path
imports it.
"""
from .catalogs import (get_catalog_row, get_programme, list_catalog,
                       list_programmes, put_catalog_row, put_programme,
                       replace_catalog, seed_rows, status_codes)
from .posting import post_item, resolve_item
from .constants import (CATALOG_KINDS, ITEM_FIELDS, ITEM_KINDS,
                        KV_KEYS, SCHEMA_VERSION, SHAPE_KEYS,
                        TRIAGE_STATES, AttentionError, MigrationError,
                        VersionConflict)
from .handlers import (get_handler, get_handler_freshness,
                       get_handler_status, list_handler_freshness,
                       list_handler_status, list_handlers, put_handler,
                       put_handler_freshness, put_handler_status)
from .items import (archive_item, get_item, list_items, settle_item,
                    upsert_item)
from .shapes import (append_owner_action, get_kv, get_shape, list_kv,
                     list_owner_actions, list_shape_names, put_kv,
                     put_shape)
from .store import connect, connect_readonly

__all__ = ["CATALOG_KINDS", "ITEM_FIELDS", "ITEM_KINDS", "KV_KEYS",
           "SCHEMA_VERSION", "SHAPE_KEYS", "TRIAGE_STATES",
           "AttentionError", "MigrationError", "VersionConflict",
           "append_owner_action", "archive_item", "connect",
           "connect_readonly", "get_catalog_row", "get_handler",
           "get_handler_freshness", "get_handler_status", "get_item",
           "get_kv", "get_programme", "get_shape", "list_catalog",
           "list_handler_freshness", "list_handler_status",
           "list_handlers", "list_items", "list_kv",
           "list_owner_actions", "list_programmes", "list_shape_names",
           "post_item", "put_catalog_row", "put_handler",
           "put_handler_freshness", "put_handler_status", "put_kv",
           "put_programme", "put_shape", "replace_catalog",
           "resolve_item", "seed_rows", "settle_item", "status_codes",
           "upsert_item"]
