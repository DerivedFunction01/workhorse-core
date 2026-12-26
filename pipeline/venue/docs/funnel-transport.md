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

### Step 1 (owner-side): the tailnet policy grant

Funnel is disabled by the tailnet policy until the
policy grants the `funnel` node attribute. The grant is
an act on the tailnet's Access controls page, performed
by the tailnet's owner; it is recorded here as a setup
step whoever performs it. The console offers an "Add
Funnel to policy" act; the default block it inserts
grants every member, so the standing form is the same
block with its target scoped to exactly the venue host
nodes:

```json
"nodeAttrs": [
  {
    "target": ["hp-envy-ubuntu", "msi"],
    "attr": ["funnel"],
  },
],
```

Node names in a target are the nodes' tailnet names.
The same console surface carries the two prerequisites
the grant assumes, checked in the same act: MagicDNS
enabled and HTTPS certificates enabled (both on the
console's DNS page). No other tailnet change is part of
this route: the endpoint nodes already stand Connected
under the standing policy.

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

run inside the venue's WSL distro, where the node
lives. `--bg` makes the publication a standing
configuration of the node's daemon, not a foreground
process. The leg logs one line per pass,
`FUNNEL state=up port=10000 name=<node>.<tailnet>.ts.net`
(or `state=republished` with the CLI's answer when it
had to act); the name on that line is the endpoint step
3 plants. The config keys are `FUNNEL` (off by
default), `FUNNEL_PORT`, and `FUNNEL_BACKEND`, all in
host-trim.conf.example. A publication the policy has
not granted fails in the status read and is re-acted on
the next pass, never latched.

### Step 3 (VM-side): the pin and the target fields

The endpoint is instance state, planted untracked like
the standing pins:

- The funnel pin file, beside the target's `.local-fwd`
  pin (for local-aux, `~/.local-funnel-local-aux.env`),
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
