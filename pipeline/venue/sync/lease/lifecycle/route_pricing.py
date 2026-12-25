"""Route fault classification for forwarder targets.

A dark tunnel has three different faults behind one face,
and each carries a different act:

- "credential-refused": a CONNECT was answered 407 — the
  proxy rejects the credential itself. The cure is a fresh
  credential (refresh_pin's stocking, once a live shell
  offers one); no host act speaks to it.
- "destination-closed": the tailnet route establishes to
  at least one destination — a peer, or the target's own
  CONNECT with its banner dark — but not to the target's
  service. The fault is at the destination side: the
  venue/host acts apply.
- "proxy-tailnet-leg": no tailnet destination establishes
  while the same credential establishes on the general
  route (the public control). The fault is the proxy's
  tailnet leg, which no venue-side or host-side act
  reaches; placements hold and the leg's return is the
  cure.
- "unknown": nothing priced establishes or refuses —
  no classification is claimed.

classify_route prices a forwarder target's route from the
caller's own faces: the tunnel banner, the CONNECT
verdicts on the target's destination and any peer
destinations, and the public control. It reads no state
and changes none; the verdicts are the calling moment's,
never a standing claim about the venue.
"""

import os
import urllib.parse

# The public control destination: a public host the proxy's
# general route serves, priced when every tailnet verdict is
# inconclusive. It judges the credential only — established
# there proves the credential alive and the tailnet leg the
# fault; a 407 there is the same definite death as on any
# route; inconclusive there judges nothing.
PUBLIC_CONTROL_DEST = ("api.github.com", 443)


# The proxy family's general-route port: the tailnet
# route's sibling. A candidate addressed to the tailnet
# port is the rewritten (pin) form of a credential whose
# general-route form rides this port — the pin stores only
# the rewritten form, and a caller without the shell's
# offered value (the scheduler's shells carry none) prices
# the credential through it.
_PROXY_GENERAL_PORT = 3128


def _verdict_on(local_venue, candidate, port):
    try:
        return local_venue._connect_verdict(
            candidate, PUBLIC_CONTROL_DEST, port=port)
    except TypeError:
        try:
            return local_venue._connect_verdict(candidate, PUBLIC_CONTROL_DEST)
        except Exception:
            return "inconclusive"
    except Exception:
        return "inconclusive"


def public_control_verdict(candidate):
    """The candidate's verdict against the public control,
    ridden on the candidate's own (general-route) port. A
    candidate addressed to the tailnet port — the pin's
    rewritten form — is also priced on the general port:
    established or refused on either route decides (a 407
    is the credential's death on any route), inconclusive
    on both judges nothing. A candidate naming no port
    cannot be priced and reads inconclusive."""
    from . import local_venue

    u = urllib.parse.urlparse(candidate or "")
    if not u.username or not u.hostname or not u.port:
        return "inconclusive"
    verdict = _verdict_on(local_venue, candidate, u.port)
    if verdict != "inconclusive" or u.port != local_venue._PROXY_TAILNET_PORT:
        return verdict
    return _verdict_on(local_venue, candidate, _PROXY_GENERAL_PORT)


def _priced_credential(local_venue, target, env):
    """(route-priced credential, general-route value): the
    freshest credentialed value to price with — the
    caller's offered credential rewritten onto the
    target's route, else the standing pin's value. The
    general-route value is the same credential in its
    unrewritten form, the form the public control prices."""
    offered = (os.environ if env is None else env).get("HTTPS_PROXY", "")
    dest = local_venue._fwd_dest(target)
    if offered and dest is not None:
        candidate = local_venue._route_candidate(
            offered, dest, target.get("overlay_network"))
        if local_venue._carries_credential(candidate):
            return candidate, offered
    pin = local_venue._fwd_pin_path(target)
    value = local_venue._pin_value(pin) if pin is not None else ""
    return value, value


def classify_route(target, peer_dests=(), env=None):
    """The route fault class for one forwarder target, as
    this module's header names them. A target with no
    forwarder destination classifies "unknown": the
    classification prices forwarder routes only."""
    from . import local_venue

    dest = local_venue._fwd_dest(target)
    if dest is None:
        return "unknown"
    if local_venue._tunnel_banner_ok(target):
        return "ok"
    cred, general = _priced_credential(local_venue, target, env)
    if not local_venue._carries_credential(cred):
        return "unknown"
    verdict = local_venue._connect_verdict(cred, dest)
    if verdict == "refused":
        return "credential-refused"
    if verdict == "established":
        # The CONNECT establishes and no banner answers:
        # the route is whole, the destination's service
        # side is dark.
        return "destination-closed"
    for peer in peer_dests:
        peer_verdict = local_venue._connect_verdict(cred, tuple(peer))
        if peer_verdict == "refused":
            return "credential-refused"
        if peer_verdict == "established":
            return "destination-closed"
    public = public_control_verdict(general)
    if public == "refused":
        return "credential-refused"
    if public == "established":
        return "proxy-tailnet-leg"
    return "unknown"
