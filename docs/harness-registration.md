# Harness registration

How a harness registers its runtime bindings in this
repo's pipeline registry. This content is supreme-only:
the registry store, contract 01, and the binding fixture
and schema it cites exist only in this repo, so it stands
in a local doc rather than in the synced harness files
(`harness/`), which carry the platform binding reference
in canonical form.

## Registering with the registry

A harness's runtime bindings — how it receives
deliveries, what author label its content renders under,
which broker profile and watch targets its host uses —
are not configuration of the harness's own. They are
registrations: data rows in the one registry store
(`pipeline/registry/var/registry.json`, untracked),
resolved fail-closed by exact id. The canonical
mechanism is contract 01's "Harness, broker, and
watch-target registrations" section in
`contracts/01-caller-routing-registry.md`; the tracked
fictional seed, with the row shapes, is
`contracts/fixtures/harness-bindings.example.json`
(schema: `contracts/schemas/harness-binding.schema.json`).
Lookup is file/CLI only — there is no HTTP discovery
endpoint — and an unregistered id resolves to nothing:
the consumer refuses cleanly, and no tracked code
carries a platform default to fall back to.

An agentic platform registers a `harnesses` row: its
`id`, `kind: agent-platform`, the `author_label` and
`role: agent` its authored content renders under, and
a `send_transport` — `cli` with the `argv` of its chat
client, or `webhook` with a `url`. A transport's
`credential_env` names the environment variable
carrying the credential; the value itself is never
stored.

A dumb machine — a cron script, a webhook, a plain
host — registers the same way, with
`kind: dumb-machine` and `role: machine`: a `webhook`
or `stdout` send transport (`stdout` needs no chat
daemon at all; the machine consumes delivery records
directly), plus the rows its host needs — a `brokers`
row naming its credential/egress profile
(`unix-socket-proxy`, `env-passthru`, or an explicit
`direct` when it has no socket proxy) and a
`watch_targets` row carrying its host probe paths. It
has no capability table; the registration is the whole
binding.

## The binding's two halves

The Muse binding below is one example `agent-platform`
binding. Its registry registration is a `harnesses` row
of the fixture's `example-agent` shape — a `cli`
transport carrying the client's send argv — and the
table is the tool half of that same binding: where a
generic file names a capability, a Muse agent uses:

Beside it, the fixture's `cron-hook` is the
dumb-machine example: no tool table at all, just a
`harnesses` row — `kind: dumb-machine`,
`role: machine`, a `webhook` transport at its delivery
URL. That row is its entire binding.

Another harness's tool table is a table of the same
shape, kept with that harness's own configuration, not
in this repo's generic files. Its runtime bindings, by
contrast, are registrations in the registry store,
exactly as above — never literals in tracked code.

## Connectors

Whichever harness is running, it first registers in
the pipeline registry: its identity, author label, and
send transport are data rows in the registry store,
resolved fail-closed by exact id. The canonical
mechanism is contract 01's registration section
(`contracts/01-caller-routing-registry.md`); the
tracked fictional seed is
`contracts/fixtures/harness-bindings.example.json`. An
agentic platform registers as an `agent-platform`
harness and discovers connectors as below; a dumb
machine registers a `webhook` or CLI send transport
instead and consumes delivery records directly, with
no connector discovery at all.
