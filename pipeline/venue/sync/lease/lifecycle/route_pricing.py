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

The funnel leg (funnel_verdict, docs/funnel-transport.md)
prices the target's second route: the host's Tailscale
Funnel endpoint, a public ts.net name dialed through the
proxy's general route and wrapped in TLS. Its verdicts
are "established" (an SSH banner read through the funnel
stream), "refused" (every priced credential answered
407), "inconclusive" (nothing priced decided), and
"unconfigured" (the target names no funnel pin, or the
pin names no endpoint — the route does not stand for
this target, which is a configuration fact, not a fault).
"""

import base64
import sys
import os
import socket
import ssl
import urllib.parse
from pathlib import Path
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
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
    offered = (env_home.mapping() if env is None else env).get("HTTPS_PROXY", "")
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


# --- the funnel leg -------------------------------------------------
# The funnel endpoint is instance state, never tracked
# code: the target's untracked `funnel_pin` field names a
# pin file of the .local-fwd pin class whose FUNNEL_HOST /
# FUNNEL_PORT lines carry the endpoint the host side
# published (docs/funnel-transport.md, host-side setup).


def funnel_endpoint(target):
    """(host, port) of the target's funnel endpoint from
    its funnel pin, or None when the target names no
    funnel pin or the pin names no endpoint."""
    pin = target.get("funnel_pin")
    if not isinstance(pin, str) or not pin:
        return None
    host = port = None
    try:
        lines = Path(pin).read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip()
        if line.startswith("FUNNEL_HOST="):
            host = line.split("=", 1)[1].strip().strip('"').strip("'")
        elif line.startswith("FUNNEL_PORT="):
            try:
                port = int(line.split("=", 1)[1].strip())
            except ValueError:
                port = None
    if host and port:
        return host, port
    return None


def _funnel_once(candidate, endpoint):
    """One priced funnel attempt with one credential:
    CONNECT to the endpoint through the proxy at the
    candidate's own port (the general route — the funnel
    endpoint is a public destination), TLS to the
    endpoint's name on a 200, and the SSH banner behind
    it. "established" only on the banner; a 407 is
    "refused"; everything else is "inconclusive" — a
    funnel that does not answer judges the route, never
    the host behind it."""
    from . import local_venue

    host, port = endpoint
    u = urllib.parse.urlparse(candidate or "")
    if not u.username or not u.hostname or not u.port:
        return "inconclusive"
    cred = f"{u.username}:{u.password or ''}"
    try:
        remote = socket.create_connection((u.hostname, u.port), timeout=15)
    except OSError:
        return "inconclusive"
    try:
        auth = base64.b64encode(cred.encode()).decode()
        remote.sendall(
            f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            f"Proxy-Authorization: Basic {auth}\r\n\r\n".encode()
        )
        # The head is read byte-exactly: bytes past the
        # terminator belong to the TLS handshake and must
        # stay in the socket for the wrap below.
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = remote.recv(1)
            if not chunk:
                return "inconclusive"
            head += chunk
        status = head.split(b"\r\n")[0]
        if b" 407 " in status or status.endswith(b" 407"):
            return "refused"
        if b" 200 " not in status:
            return "inconclusive"
        tls = ssl.create_default_context().wrap_socket(
            remote, server_hostname=host)
        tls.settimeout(10)
        return "established" if tls.recv(64).startswith(b"SSH-") \
            else "inconclusive"
    except OSError:
        return "inconclusive"
    finally:
        try:
            remote.close()
        except OSError:
            pass


def _general_form(candidate):
    """The candidate rewritten onto the general route's
    port when it carries the tailnet port (the pin's
    stored form): the funnel endpoint is a public
    destination, which the tailnet port silently closes.
    Any other candidate stands as written."""
    from . import local_venue

    u = urllib.parse.urlparse(candidate or "")
    if u.port != local_venue._PROXY_TAILNET_PORT or not u.hostname:
        return candidate
    auth = ""
    if u.username:
        auth = u.username
        if u.password:
            auth += f":{u.password}"
        auth += "@"
    return urllib.parse.urlunparse(
        u._replace(netloc=f"{auth}{u.hostname}:{_PROXY_GENERAL_PORT}"))


def funnel_verdict(target, env=None):
    """The funnel route's verdict for one target, as this
    module's header names them. Credentials priced: the
    caller's offered value in its general form, then the
    standing pin's value in its general form — established
    on either proves the route; refused stands only when
    every priced candidate was refused."""
    from . import local_venue

    endpoint = funnel_endpoint(target)
    if endpoint is None:
        return "unconfigured"
    _cred, general = _priced_credential(local_venue, target, env)
    pin_path = local_venue._fwd_pin_path(target)
    pin_value = local_venue._pin_value(pin_path) \
        if pin_path is not None else ""
    candidates = []
    for value in (general, pin_value):
        form = _general_form(value)
        if local_venue._carries_credential(form) and form not in candidates:
            candidates.append(form)
    if not candidates:
        return "inconclusive"
    refused = True
    for candidate in candidates:
        verdict = _funnel_once(candidate, endpoint)
        if verdict == "established":
            return "established"
        if verdict != "refused":
            refused = False
    return "refused" if refused else "inconclusive"
