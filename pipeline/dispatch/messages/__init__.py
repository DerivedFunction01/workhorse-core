"""The message store (workbench repo-home spec §5), homed in the pipeline dispatch substrate (plan §4.5, step S6). Messages live in a SQLite database owned by the workbench service, in its state directory, never inside a project repo and never in a project registry (the owner's ruling, repo-home spec D4); projects are referenced by slug only. The store carries its own `user_version` lineage, independent of the registry schema: adopting the service needs no registry migration to receive messages.
Same store discipline as the work-record registry: WAL plus busy_timeout on every connection, one short BEGIN IMMEDIATE per mutation, append-only `message_events` audit (a purged message's rows are deleted; its event rows remain); every function takes an explicit db path so tests run on temp files; stdlib only. State machine (spec §5.2), enforced here as the only path: draft -> sent -> acknowledged -> done -> archived -> purged. Side exits draft -> purged and done -> purged happen only through the manual purge controls (spec §5.4); the cleanup pass (cleanup()) drives draft -> purged, done -> archived, archived -> purged on the §5.3 schedule, plus orphan and cap archiving. Sent-but-unacknowledged messages are never purged by anything automatic.
Watcher core (spec §15.1): every transition into `sent` also writes one row to the `outbox` table in the same transaction as the state change, so an event can never exist without its state change or vice versa. Consumers poll list_outbox(after=<id>) and keep their own checkpoints; the cleanup pass prunes outbox rows once they age past the archived horizon. The server's notify checkpoint (meta key `notify_checkpoint`) is read and written through the helpers here so no SQL lives outside this package. Annotations (spec §12): an annotation is a message whose anchor is a selection, a text passage in a plan (anchor_type `text`) or a component in a mockup exhibit (anchor_type `component`); the selection payload rides in the nullable `selection` JSON column (schema v3): quote plus surrounding context for text, the deterministic manifest component id for components. Raw offsets are refused at create: quote plus context is the anchor, re-located at read time by lib/derived/annotations.py (never stored back).
The module is a package (800-line cap split): constants and policy, the store, selection validation, the lifecycle, and outbox plus cleanup live in the submodules; this __init__ re-exports the public surface so `import dispatch.messages` is the one import every consumer uses."""

from .constants import (AGENT_AUTHOR_ENV, ANCHOR_TYPES,
                        AUTHORS, CONTEXT_CAP, DEFAULT_POLICY,
                        OFFSET_KEYS, QUOTE_CAP,
                        SCHEMA_V1, SCHEMA_V2, SCHEMA_V3,
                        SCHEMA_VERSION, STATES,
                        TRANSITIONS, MessageError, legal_authors)
from .store import _event, connect, message_dict
from .lifecycle import (_outbox, archive_message,
                        counts_by_state, create_message,
                        events_for, fetch_unacked,
                        get_message, list_messages,
                        mark_done, purge_message,
                        send_message, update_draft)
from .cleanup import (cleanup, list_outbox,
                       notify_checkpoint, purge_archived,
                       purge_drafts,
                       set_notify_checkpoint, store_stats)
