"""The work register (work-register plan §2): a
database-backed register of program work in the
workrecord family, on the attention store's pattern.

One writer path (lib/register/items.py) over one
SQLite store (lib/register/store.py): validated state
transitions, an atomic claim compare-and-swap, an
append-only audit events table, and autoinit — the
service creates/migrates the store on start, and a
program's register space auto-creates on first
discovery or first write under it. The server holds
no SQL; it serves this lib through
server/register_api.py.
"""
from .items import (OPEN_STATES, STATES, TERMINAL_STATES, TRANSITIONS,
                    checkpoint, claim, create_item, ensure_programme,
                    get_item, list_events, list_items, list_programmes,
                    transition)
from .store import SCHEMA_VERSION, RegisterError, connect, connect_readonly

__all__ = ["OPEN_STATES", "SCHEMA_VERSION", "STATES", "TERMINAL_STATES",
           "TRANSITIONS", "RegisterError", "checkpoint", "claim",
           "connect", "connect_readonly", "create_item",
           "ensure_programme", "get_item", "list_events", "list_items",
           "list_programmes", "transition"]
