"""Harness, broker, and watch-target registrations
(contract 01; schema:
contracts/schemas/harness-binding.schema.json).

The registry's external-actor sections: how a consumer
outside this codebase — an agentic platform or a dumb
machine (a cron script, a webhook, a plain host) —
registers its runtime bindings as data in the one store,
and how the in-tree consumers resolve them:

- harnesses: the consumer's send transport and its author
  identity (label + role). Scheduling's delivery client
  resolves its transport here; the frontend renders its
  authorship from the label and role.
- brokers: the credential/egress profile a venue
  surrogate bridge resolves by id. A machine with no
  socket proxy registers an explicit `direct` or
  `env-passthru` broker — never an implicit fallback.
- watch_targets: the host probe paths the standing
  watches read. A watch whose target is unregistered
  skips cleanly on that host.

Fail-closed, as everywhere in this registry: a lookup
for an unregistered id returns None and the consumer
refuses cleanly. Tracked code carries no platform
default for any of these bindings. Registrations are
data in the untracked live store; the tracked fictional
seed is fixtures/harness-bindings.example.json. Lookup
is file/CLI only — this module and the seed CLI are the
whole surface; there is no HTTP discovery endpoint.
"""

from __future__ import annotations

__all__ = ["HARNESS_KINDS", "HARNESS_ROLES",
           "TRANSPORT_MODES", "BROKER_MODES",
           "validate_harness_row", "validate_broker_row",
           "validate_watch_target_row",
           "harness_for", "broker_for", "watch_target_for",
           "send_transport_for", "author_identity_for"]

HARNESS_KINDS = ("agent-platform", "dumb-machine")
HARNESS_ROLES = ("agent", "machine")
TRANSPORT_MODES = ("cli", "webhook", "stdout")
BROKER_MODES = ("unix-socket-proxy", "env-passthru",
                "direct")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value,
                                                      bool)


def _nonempty_str(value):
    return isinstance(value, str) and bool(value)


# -- validation ---------------------------------------------------

def _validate_transport(transport):
    problems = []
    if not isinstance(transport, dict):
        return ["send_transport is required"]
    mode = transport.get("mode")
    if mode not in TRANSPORT_MODES:
        problems.append("send_transport.mode must be cli, "
                        "webhook or stdout")
        return problems
    if mode == "cli":
        argv = transport.get("argv")
        if not isinstance(argv, list) or not argv \
                or not all(isinstance(x, str) for x in argv):
            problems.append("a cli transport requires a "
                            "non-empty argv of strings")
    if mode == "webhook" \
            and not _nonempty_str(transport.get("url")):
        problems.append("a webhook transport requires a url")
    credential = transport.get("credential_env")
    if credential is not None \
            and not _nonempty_str(credential):
        problems.append("credential_env must be a non-empty "
                        "string")
    return problems


def validate_harness_row(row):
    """Structural check of a stored harness row against
    the schema's shape: id, kind, author label, and role
    required; the send transport valid for its mode."""
    problems = []
    if not isinstance(row, dict):
        return ["harness row is not an object"]
    if not _nonempty_str(row.get("id")):
        problems.append("id is required")
    if row.get("kind") not in HARNESS_KINDS:
        problems.append("kind must be agent-platform or "
                        "dumb-machine")
    if not _nonempty_str(row.get("author_label")):
        problems.append("author_label is required")
    if row.get("role") not in HARNESS_ROLES:
        problems.append("role must be agent or machine")
    problems.extend(_validate_transport(
        row.get("send_transport")))
    capabilities = row.get("capabilities")
    if capabilities is not None and (
            not isinstance(capabilities, list)
            or not all(isinstance(x, str)
                       for x in capabilities)):
        problems.append("capabilities must be a list of "
                        "strings")
    return problems


def validate_broker_row(row):
    """Structural check of a stored broker row: id and
    mode required; a socket-proxy broker must name its
    auth-daemon socket and its socket environment variable, an
    env-passthru broker its environment variable; the
    optional endpoint fields, when present, of their
    types (the port a real TCP port)."""
    problems = []
    if not isinstance(row, dict):
        return ["broker row is not an object"]
    if not _nonempty_str(row.get("id")):
        problems.append("id is required")
    mode = row.get("mode")
    if mode not in BROKER_MODES:
        problems.append("mode must be unix-socket-proxy, "
                        "env-passthru or direct")
        return problems
    if mode == "unix-socket-proxy":
        if not _nonempty_str(row.get("socket_path_vm")):
            problems.append("a unix-socket-proxy broker "
                            "requires socket_path_vm")
        if not _nonempty_str(row.get("socket_env_var")):
            problems.append("a unix-socket-proxy broker "
                            "requires socket_env_var")
    if mode == "env-passthru" \
            and not _nonempty_str(row.get("socket_env_var")):
        problems.append("an env-passthru broker requires "
                        "socket_env_var")
    for key in ("socket_path_vm", "egress_proxy_host",
                "ca_bundle_vm", "socket_env_var"):
        value = row.get(key)
        if value is not None and not _nonempty_str(value):
            problems.append(f"{key} must be a non-empty "
                            "string")
    port = row.get("egress_proxy_port")
    if port is not None and (
            not _is_int(port) or not 1 <= port <= 65535):
        problems.append("egress_proxy_port must be a port "
                        "number")
    return problems


def validate_watch_target_row(row):
    """Structural check of a stored watch-target row: id
    required; the probe paths optional (a watch with no
    registered path skips on that host), strings when
    present."""
    problems = []
    if not isinstance(row, dict):
        return ["watch target row is not an object"]
    if not _nonempty_str(row.get("id")):
        problems.append("id is required")
    for key in ("flap_cgroup_path", "trash_subdir"):
        value = row.get(key)
        if value is not None and not _nonempty_str(value):
            problems.append(f"{key} must be a non-empty "
                            "string")
    return problems


# -- read-only lookups ---------------------------------------------
# The consumer surface for scheduling, venue, dispatch, and
# workrecord. Every lookup is exact-id and fail-closed: an
# unregistered id resolves to None, never to a default.

def _row_for(rows, row_id):
    if not isinstance(row_id, str) or not row_id:
        return None
    return next((r for r in rows
                 if isinstance(r, dict)
                 and r.get("id") == row_id), None)


def harness_for(registry, harness_id):
    """The harness row an id names, or None — an
    unregistered harness has no transport and no author
    identity, and its consumer refuses cleanly."""
    return _row_for(registry.harnesses(), harness_id)


def broker_for(registry, broker_id):
    """The broker profile an id names, or None — an
    unregistered broker means the surrogate bridge does
    not run, never that it falls back to a built-in
    profile."""
    return _row_for(registry.brokers(), broker_id)


def watch_target_for(registry, target_id):
    """The watch-target row an id names, or None — a
    watch with no registered target skips on that host."""
    return _row_for(registry.watch_targets(), target_id)


def send_transport_for(registry, harness_id):
    """The registered send transport for a harness, or
    None when the harness (or its transport) is
    unregistered — delivery refuses rather than guessing
    a command or endpoint."""
    row = harness_for(registry, harness_id)
    if row is None:
        return None
    transport = row.get("send_transport")
    return transport if isinstance(transport, dict) else None


def author_identity_for(registry, harness_id):
    """The author identity a harness authors under —
    {label, role} — or None when the harness is
    unregistered. The owner's own authorship is not a
    registration; it carries role owner outside this
    registry."""
    row = harness_for(registry, harness_id)
    if row is None:
        return None
    return {"label": row.get("author_label"),
            "role": row.get("role")}
