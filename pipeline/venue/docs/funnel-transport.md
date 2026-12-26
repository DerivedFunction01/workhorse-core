# Funnel transport: the local venues' second route

Status: option B stands documented and built. It is not a
live route until the enablement proof at the end of this
document lands; until then it is an option with its setup
priced, and no placement may count it as capacity.

## The route

A local venue's primary route is the runtime proxy's
tailnet leg: the VM-side forwarder CONNECTs to the
target's tailnet address on the proxy's tailnet port, and
SSH rides the tunnel. That leg is the proxy's, not the
venue's: when it closes, it closes for every tailnet
destination at once while the hosts stand up behind it,
and no venue-side or host-side act reaches it.

The funnel route is the same venue SSH endpoint reached
from the host's own network position instead. The host
node publishes the endpoint through Tailscale Funnel at
its public name, `<node>.<tailnet>.ts.net`, as a
TLS-terminated TCP listener. The VM dials that name
through the proxy's general route (a public destination,
which that route serves), wraps the stream in TLS to the
name, and SSH rides inside. The venue behind the route
is unchanged: the same container, the same sshd, the
same key.

## How it carries traffic

The failover walks the diagnosis in its own order, the
way the manual troubleshooting walks it:

1. The primary route is priced first (route-check's
   standing read; the forwarder's proxy attempts).
2. On failure the leg is classified before anything is
   concluded (route_pricing.classify_route: pin
   freshness, the credential against the public control,
   forwarder liveness).
3. The connection fails over to the route that answers:
   the forwarder retries the same credentials through
   the funnel endpoint inside the connection that
   discovered the primary route's failure.
4. The verdict names the pricing route: route-check
   carries `route=funnel` when the funnel leg validated
   the placement, and the forwarder's state surface
   records each route's outcomes apart.
5. A funnel read that does not establish judges the
   route, never the host. No surface records a host as
   down from a funnel failure, as with any route failure.

ensure_transport covers the funnel route without a form
of its own: its bar is the SSH banner through the
target's port, which reads on whichever route carried
it, and the forwarder is the one process keeping both
routes up.

## Setup

Three steps, in order. Steps 2 and 3 are inert until
step 1 stands.

### Step 1: the tailnet policy grant (scripted)

Funnel is disabled by the tailnet policy until the
policy grants the `funnel` node attribute. The grant is
applied by the venue machinery's own script,
`pipeline/venue/adapters/local/funnel_grant.py`, never
by a console edit. The script reads the live policy
through the Tailscale API (GET
`/api/v2/tailnet/-/acl`, HuJSON), verifies or inserts
the grant block below, validates the candidate whole
(POST `/acl/validate`), writes it only when absent
under the read's ETag (POST `/acl` with If-Match), and
verifies by read-back. It is idempotent, preserves the
policy's own bytes outside the inserted block, and
records its verdict at `var/funnel-grant-last.json`:
standing, applied, absent, unconfigured, or error with
its stage. `--check` prices; `--apply` is the enable
act, run from a shell whose egress answers.

The grant block, scoped to exactly the venue host
nodes (the console's default block grants every member;
this route's grant does not):

```json
"nodeAttrs": [
  {
    "target": ["<venue host node address>", "<venue host node address>"],
    "attr": ["funnel"],
  },
],
```

The target's two slots are the venue host nodes'
tailnet IPv4 addresses, and no others. The policy
grammar prices targets as addresses: a bare node name,
and its full DNS name alike, read "invalid address" at
the validator (priced against the live validator when
the script first ran), so the script resolves the
nodes the pin's FUNNEL_GRANT_NODES names to their
addresses through the devices read on every run, and
the grant stands or is inserted by address. A
re-enrolled node's new address reads absent and
re-applies, so the scope follows the nodes. The names
and addresses themselves are instance state and stand
in the pin and the fleet's own records, never in
tracked text.
The script's prerequisite is an API credential: an API
key, or an OAuth client carrying the policy_file scope,
created once by the owner in the console (Settings,
Keys) and held as env/config in the venue machinery's
own terms: the `TAILSCALE_API_KEY` environment variable,
or an untracked pin file (mode 600, the transport pins'
class) carrying `TAILSCALE_API_KEY=`. The script reads
the environment first and the pin second (the pin named
by `TAILSCALE_API_PIN`, default `${HOME}/.tailscale-api.env`;
on this estate the pin stands at
`${WS}/.keys/tailscale-api.env`), and no harness's
credential store is part of the form. The node names
ride `FUNNEL_GRANT_NODES`, its value the two names
comma-joined, from the environment or a line in the
same pin. Renewal is a
standing setup item: the console's keys expire at 90
days, so the standing key's replacement is created the
same way and the pin's value replaced before the key
lapses; the key's own expiry stands in the pin's
record, not in this doc.
The credential and the node names are instance state:
neither stands in tracked text, and the script refuses
by name when either is unconfigured. The console
surface also carries the two settings the grant
assumes, checked once when the credential is created:
MagicDNS enabled and HTTPS certificates enabled (both
on the console's DNS page). No other tailnet change is
part of this route: the endpoint nodes already stand
Connected under the standing policy.

Fallback, named rather than defaulted to: if the API
route ever refuses the act, the fallback form is the
node's own CLI enable flow, `tailscale funnel` inside
the distro, which drives the policy update through
Tailscale's own approval rather than a hand edit. A
manual edit of the policy file is never the form.

Until the script's first verified run lands, the grant
stands priced and scripted, not applied.

### Step 2 (host-side): the publication

The host-trim loop keeps the publication standing, in
the estate's one-script form: with `FUNNEL=on` in
host-trim.conf, every pass whose stack face reads up
runs the loop's funnel leg, which prices the standing
publication from the node's own funnel status and
re-issues it when it does not stand:

```
tailscale funnel --bg --tls-terminated-tcp=10000 tcp://127.0.0.1:22
```

run wherever the node lives. On the template's form
the node lives in the stack's sidecar container
(`agent-tailscale`, sharing its network namespace
with the workspace service, so the backend loopback
is the workspace sshd), and the command runs as
`docker exec agent-tailscale tailscale funnel ...`
inside the stack's distro.
`--bg` makes the publication a standing
configuration of the node's daemon, not a foreground
process. Where the node carries its CLI is resolved
by the leg on every pass, not assumed, in the manual
diagnosis's order: the sidecar container first, then
the stack's distro and every other user distro, each
probed at the standard install locations, a login
shell's PATH, the running daemon's own directory
(the CLI ships beside tailscaled), the service's
exec line, and a bounded find. A pass that resolves
nowhere logs the probe's findings (the container
mark, per-distro marks, the service exec path, the
daemon path) on its FUNNEL line and retries on the
next pass. The leg logs one line per pass,
`FUNNEL state=up port=10000 name=<node>.<tailnet>.ts.net`
(or `state=republished` with the CLI's answer when it
had to act); the name on that line is the endpoint step
3 plants. A pass whose publication stands also logs one
`FUNNEL-DIAG` line — the daemon's backend state, the
backend SSH endpoint's answer inside the shared
network namespace, and the node's latest
funnel/serve/cert log note — because a publication can
stand in the daemon's configuration while its data
path does not, and the diagnosis walks those faces in
that order. The config keys are `FUNNEL` (off by
default), `FUNNEL_PORT`, and `FUNNEL_BACKEND`, all in
host-trim.conf.example. A publication the policy has
not granted fails in the status read and is re-acted on
the next pass, never latched.

### Step 3 (VM-side): the pin and the target fields

The endpoint is instance state, planted untracked like
the standing pins:

- The funnel pin file, beside the target's `.local-fwd`
  pin (for local-aux, `${HOME}/.local-funnel-local-aux.env`),
  mode 600, carrying two lines: `FUNNEL_HOST=<node>.<tailnet>.ts.net`
  (the name from step 2's FUNNEL line) and
  `FUNNEL_PORT=10000`.
- The target's entry in `pipeline/venue/config/lease.json`
  gains `"funnel_pin": "<the pin's path>"`, and its
  `start` argv gains the pin as the forwarder's fifth
  positional, after the listen port:
  `local_compute_fwd.py <tailnet-ip> 22 <.local-fwd pin> <listen port> <funnel pin>`.

The forwarder re-reads the funnel pin on every attempt,
so a corrected endpoint takes effect with no restart.
route_pricing.funnel_verdict prices the leg from the
same pin.

## The dial form

Both VM-side callers (the forwarder's funnel attempt and
route_pricing's pricing leg) use exactly this form:

1. Take a standing proxy credential (the caller's offered
   value, else the pin's) in its general form: the
   credential rewritten onto the proxy's general port
   when it carries the tailnet port, because the tailnet
   port silently closes public destinations.
2. CONNECT `<funnel-host>:<funnel-port>` through the
   proxy at that port. A 407 is the credential's refusal,
   as on any route.
3. On the 200, wrap the socket in TLS with the funnel
   host as the server name, verified against the public
   trust store. The CONNECT head is read byte-exactly
   first, so no TLS byte is consumed as leftover.
4. SSH over the wrapped stream.

## route-check verdicts for this leg

route-check prices the funnel leg live for a local
target carrying a funnel pin and reports it on the
verdict line:

- `route=funnel` on an OK the funnel leg priced: a
  placement whose standing faces read STALE or UNKNOWN
  validates OK when funnel_verdict reads established,
  with the primary route's class named beside it. BUSY
  and REFUSED are venue-side facts (live trees, pid
  headroom) and are never upgraded by a route read.
- `funnel=established` beside an OK the standing faces
  already carried: the second route stands as failover
  capacity.
- `funnel=refused`, `funnel=inconclusive`, or
  `funnel=unconfigured` beside a STALE or UNKNOWN: the
  leg's own face, priced and named, never merged into
  the venue's verdict.

funnel_verdict's vocabulary: established (an SSH banner
read through the funnel stream), refused (every priced
credential answered 407), inconclusive (nothing priced
decided), unconfigured (no funnel pin, or the pin names
no endpoint: a configuration fact, not a fault).

## Constraints, priced in

- Public listener ports: Funnel admits only 443, 8443,
  and 10000. The standing pick is 10000, the port least
  likely to meet another publication on the node.
- Every public connection is TLS. The venue's sshd
  presents no certificate, so the publication's form is
  TLS-terminated TCP: the node's daemon terminates the
  TLS and hands plain TCP to sshd. The raw-TCP form
  (which expects the backend to present the certificate)
  is not usable for SSH.
- Funnel is a low-traffic form by the vendor's pricing,
  with non-configurable bandwidth limits. It carries SSH
  control traffic and the runner's standing payloads;
  bulk transfer prices against it, and the primary route
  stays preferred whenever it answers, so the funnel
  route is a failover, not a load share.
- A first publication's public name can take minutes to
  propagate. The enablement proof prices that wait; a
  funnel read taken inside it reads inconclusive, which
  judges nothing.

## Security statement

Under this route the venue SSH endpoint stands at a
public name: anyone on the internet can open a TCP
connection to it. The gate is SSH key auth, unchanged
from the primary route: the runner's key pair is the
only admitted credential, and the endpoint behind the
name is the same container sshd. The public leg is TLS
to the node's own daemon; the relays forward ciphertext.
The policy grant that admits the route is scoped to the
venue host nodes only (step 1), so no other node on the
tailnet can publish a funnel under this route's grant.

## Write-off behavior

The funnel route changes no settle semantics. A run
whose evidence stops advancing is judged by the standing
evidence rules on its venue type's clock, on whichever
route carried it; a route failure during a run is a
transport reading in the run's record, and the
collection and write-off machinery read venue-side
faces, not routes. A placement that validated through
the funnel route fires through the forwarder, whose
per-connection failover keeps the run's channel on
whichever route answers at that moment.

## Enablement gate

This route counts as enabled only on the standing
failover proof:

1. route-check for local-aux reads OK with
   `route=funnel` while the proxy tailnet leg still
   reads STALE, and
2. one real venue act (a venue-trim dispatch or a
   trivial venue-run) completes over the funnel route.

Until both land, this document records the route as an
option with its setup priced, and the proof's outcome
updates this section when it is taken.
