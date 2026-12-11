"""Attention store constants: schema, vocabularies, refusals.

One slice of lib/attention (see the package docstring):
the vocabulary every other attention submodule shares —
item kinds, triage states, catalog kinds, shape/kv key
lists, the v1 schema (PRAGMA user_version 1), and the
typed refusals. Mirrors lib/registry/constants.py in form.
"""

SCHEMA_VERSION = 1

ITEM_KINDS = ("decision", "action", "defect", "approval", "fyi",
              "rule_proposal", "followup", "improvement",
              "consolidation", "performance", "push_needed")
TRIAGE_STATES = ("open", "done")

ITEM_FIELDS = ("id", "handle", "kind", "triage", "title", "need",
               "tier", "status_code", "decision", "due_at",
               "waiting_since", "source_ref", "source_url",
               "clears_at_source", "resume_note",
               "snooze_on_activity", "snooze_return_at")

# Catalog kind -> the record field that is its row id.
CATALOG_ID_FIELDS = {
    "rules": "id", "status_codes": "code", "fields": "name",
    "wait_classes": "name", "templates": "kind",
    "item_kinds": "kind", "action_rules": "id",
    "programmes": "slug",
}
CATALOG_KINDS = tuple(CATALOG_ID_FIELDS)

# Single-row shape keys (shapestore idiom, census B1):
# digest, presence, and every measure-engine snapshot.
SHAPE_KEYS = ("digest_assembly", "presence", "presence_seen",
              "capacity_snapshot", "capacity_error",
              "capacity_pass_error", "digest_prefs",
              "staffing_rows", "worktree_snapshot",
              "venue_snapshot", "goal_snapshot", "blocked_snapshot",
              "consumption_snapshot", "unlanded_snapshot",
              "lane_snapshot", "plan_snapshot", "record_snapshot",
              "digest_wb_snapshot", "continuation", "idle_watch",
              "stamp_snapshot", "sweep_actuation",
              "staffing_actuation", "freshness")

# Small dict/scalar keys carried in the kv table.
KV_KEYS = ("source_health", "tap_counts", "pings",
           "owner_directed", "card_watch", "muted", "allowlist",
           "waits", "action_log", "verifications", "armed_rows")

# Excluded per plan A2: archived with the frozen snapshot only.
EXCLUDED_KEYS = ("sends", "dispatch_failures")

SCHEMA_V1 = """
CREATE TABLE items (
  id TEXT PRIMARY KEY, handle TEXT, kind TEXT, triage TEXT,
  status_code TEXT, due_at TEXT, waiting_since TEXT,
  archived INTEGER NOT NULL DEFAULT 0, archived_at TEXT,
  version INTEGER NOT NULL DEFAULT 1, record TEXT NOT NULL
);
CREATE INDEX items_by_triage ON items (triage, archived);
CREATE INDEX items_by_handle ON items (handle, archived);
CREATE INDEX items_by_kind ON items (kind, archived);
CREATE TABLE handlers (
  handle TEXT PRIMARY KEY, retired INTEGER, record TEXT NOT NULL
);
CREATE TABLE handler_freshness (
  handle TEXT PRIMARY KEY, verdict TEXT, record TEXT NOT NULL
);
CREATE TABLE handler_status (
  handle TEXT PRIMARY KEY, record TEXT NOT NULL
);
CREATE TABLE catalogs (
  kind TEXT NOT NULL, id TEXT NOT NULL, record TEXT NOT NULL,
  PRIMARY KEY (kind, id)
);
CREATE TABLE shapes (
  name TEXT PRIMARY KEY, payload BLOB, assembled_at TEXT,
  fingerprint TEXT, stored_at TEXT
);
CREATE TABLE owner_actions (
  id TEXT PRIMARY KEY, at TEXT, handle TEXT, item_id TEXT,
  record TEXT NOT NULL
);
CREATE TABLE kv (
  key TEXT PRIMARY KEY, record TEXT NOT NULL
);
"""


class AttentionError(Exception):
    """A store operation was refused, with a reason."""


class VersionConflict(AttentionError):
    def __init__(self, subject, expected, current):
        super().__init__(
            f"{subject}: version conflict - expected "
            f"{expected}, current version is {current}")
        self.current_version = current


class MigrationError(AttentionError):
    pass
