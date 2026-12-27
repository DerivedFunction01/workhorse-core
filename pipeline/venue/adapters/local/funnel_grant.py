#!/usr/bin/env python3
"""funnel_grant: the funnel route's enable act.

Applies the tailnet policy grant the funnel route needs
(docs/funnel-transport.md, setup step 1) through the
Tailscale API, never a console edit. The script reads the
live policy file, verifies or inserts the nodeAttrs
funnel grant scoped to the venue host nodes, writes it
back only when absent, and verifies by read-back:

  GET  /api/v2/tailnet/-/acl            (Accept: application/hujson)
  POST /api/v2/tailnet/-/acl/validate   (the candidate, whole)
  POST /api/v2/tailnet/-/acl            (If-Match: the GET's ETag)
  GET  /api/v2/tailnet/-/acl            (the read-back verify)

The policy grammar prices nodeAttrs targets as
addresses: a bare node name, and its full DNS name
alike, read "invalid address" at the validator. The
script therefore resolves the configured node names to
their tailnet IPv4 addresses through the devices read
(GET /api/v2/tailnet/-/devices) on every run, and the
grant stands or is inserted by address; a re-enrolled
node's new address reads absent and re-applies, so the
scope follows the nodes rather than their old
addresses.

Idempotent: a grant already standing is a verify-only
run. The write preserves the policy's own bytes outside
the inserted block (the file is HuJSON — comments and
trailing commas are the owner's text, not noise), and a
candidate that does not survive the validate call is
never written.

The verdict is one JSON line on stdout, recorded at
var/funnel-grant-last.json like any venue act's face:
{"grant": "standing" | "applied" | "absent" |
"unconfigured" | "error", ...}. Exit codes: 0 standing
or applied, 2 absent or unconfigured on a check run,
3 an error (its stage named), 64 usage.

Configuration is untracked instance state, of the pin
class: the environment, else the pin file named by
TAILSCALE_API_PIN, else ${HOME}/.tailscale-api.env.
Lines: TAILSCALE_API_KEY=<the credential>
and FUNNEL_GRANT_NODES=<node,node> (the venue host
nodes' tailnet names, from docs/funnel-transport.md).
The credential is an owner-side setup item, created once
in the console and held as env/config in the venue
machinery's own terms (an untracked, mode-600 env file
of the transport pins' class, or an environment
variable) so the script works with or without any one
harness around it; it is never printed, never logged,
and never carried in tracked text. The grant's node
names are likewise instance state: tracked code carries
no node names, so a run without them configured refuses
by name.

Run form: a shell whose egress answers (the API is a
public endpoint; the standing agent shell's proxy is the
priced path). --check (the default) prices only;
--apply is the enable act.
"""

import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

_API_BASE = "https://api.tailscale.com/api/v2"
_STATE_PATH = Path(__file__).resolve().parents[2] / "var" / "funnel-grant-last.json"
_DEFAULT_PIN = Path.home() / ".tailscale-api.env"

GRANT_ATTR = "funnel"


def _load_platform_argv():
    """The unified argument parser (pipeline/platform/argv.py),
    loaded by path: this script runs standalone, with no
    package context."""
    path = Path(__file__).resolve().parents[3] / "platform" / "argv.py"
    spec = importlib.util.spec_from_file_location("platform_argv", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_argv = _load_platform_argv()

DECLARATION = {
    "name": "funnel_grant",
    "summary": "Apply the funnel route's tailnet policy grant "
               "through the Tailscale API: verify or insert the "
               "nodeAttrs funnel grant, write only when absent, "
               "verify by read-back.",
    "flags": {
        "check": {"help": "price only: report standing / absent / "
                          "unconfigured and write nothing (the "
                          "default)"},
        "apply": {"help": "the enable act: validate and write the "
                          "grant when absent, then verify by "
                          "read-back"},
    },
}


# --- configuration ----------------------------------------------------


def _pin_values():
    """KEY=value lines from the configured pin file (the
    environment's TAILSCALE_API_PIN, else the default pin
    beside the caller's home). Absent file: no values."""
    pin = Path(env.get("TAILSCALE_API_PIN") or _DEFAULT_PIN)
    values = {}
    try:
        lines = pin.read_text().splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _config():
    """(api_key, nodes) from the environment first, then
    the pin: the environment is the caller's offered
    value, the pin the standing plant."""
    pin = _pin_values()
    key = env.get("TAILSCALE_API_KEY") or pin.get("TAILSCALE_API_KEY", "")
    nodes_raw = env.get("FUNNEL_GRANT_NODES") or pin.get("FUNNEL_GRANT_NODES", "")
    nodes = [n.strip() for n in nodes_raw.split(",") if n.strip()]
    return key, nodes


# --- HuJSON -------------------------------------------------------------
# The policy file is HuJSON: JSON plus // and /* */
# comments and trailing commas. Parsing rides a
# string-aware transform to strict JSON; writing rides a
# textual insertion that leaves every other byte alone.


def _strip_comments(text):
    out = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _strip_trailing_commas(text):
    out = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1  # the comma is trailing: drop it
            else:
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def parse_policy(text):
    """The policy as a dict, from its HuJSON text. Raises
    ValueError on a file that does not parse even after
    the transform — the script never writes to a policy
    it cannot read."""
    return json.loads(_strip_trailing_commas(_strip_comments(text)))


def grant_stands(policy, nodes):
    """Whether a nodeAttrs entry already grants the
    funnel attribute to every named node (its target may
    name more: a standing grant is verified, never
    narrowed by this act)."""
    attrs = policy.get("nodeAttrs") if isinstance(policy, dict) else None
    if not isinstance(attrs, list):
        return False
    wanted = set(nodes)
    for entry in attrs:
        if not isinstance(entry, dict):
            continue
        attr = entry.get("attr") or []
        target = entry.get("target") or []
        if GRANT_ATTR in attr and wanted.issubset(set(target)):
            return True
    return False


def _grant_entry_text(nodes):
    targets = ", ".join(json.dumps(name) for name in nodes)
    return '{"target": [%s], "attr": ["%s"]}' % (targets, GRANT_ATTR)


def _top_level_value_span(text, key):
    """(start, end) offsets of the top-level key's value
    in the HuJSON text, string- and comment-aware, or
    None when the key does not stand at the top level.
    Depth counts braces and brackets outside strings."""
    i, n = 0, len(text)
    depth = 0
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if ch == '"':
            # A string at depth 1 followed by a colon is a
            # key; match it against the wanted key.
            j = i + 1
            buf = []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                else:
                    buf.append(text[j])
                    j += 1
            k = j + 1
            while k < n and text[k] in " \t\r\n":
                k += 1
            if depth == 1 and k < n and text[k] == ":" and "".join(buf) == key:
                start = k + 1
                while start < n and text[start] in " \t\r\n":
                    start += 1
                return start, _value_end(text, start)
            in_str = True
            i += 1
            continue
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        i += 1
    return None


def _value_end(text, start):
    """The offset just past the JSON value at start
    (string-, comment-, and nesting-aware)."""
    i, n = start, len(text)
    if i >= n:
        return n
    if text[i] == '"':
        i += 1
        while i < n:
            if text[i] == "\\":
                i += 2
                continue
            if text[i] == '"':
                return i + 1
            i += 1
        return n
    if text[i] in "{[":
        depth = 0
        in_str = False
        while i < n:
            ch = text[i]
            if in_str:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
                i += 1
                continue
            if ch == "/" and i + 1 < n and text[i + 1] == "/":
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if ch == "/" and i + 1 < n and text[i + 1] == "*":
                i += 2
                while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                    i += 1
                i += 2
                continue
            if ch == '"':
                in_str = True
            elif ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        return n
    # A scalar: runs to the next comma or closer.
    while i < n and text[i] not in ",}] \t\r\n":
        i += 1
    return i


def insert_grant(text, nodes):
    """The policy text with the funnel grant inserted,
    every other byte preserved. With a standing nodeAttrs
    array the entry joins it; without one, a nodeAttrs
    key opens the document. The result is re-parsed
    before it is returned: an insertion that does not
    parse is an error, never a write."""
    entry = _grant_entry_text(nodes)
    span = _top_level_value_span(text, "nodeAttrs")
    if span is not None:
        start, end = span
        inner = text[start:end]
        stripped = inner.strip()
        if not (stripped.startswith("[") and stripped.endswith("]")):
            raise ValueError("nodeAttrs stands but is not an array")
        bracket = text.index("[", start)
        body = stripped[1:-1].strip()
        insertion = "\n\t\t%s,\n\t" % entry if body else "\n\t\t%s\n\t" % entry
        new_text = text[:bracket + 1] + insertion + text[bracket + 1:]
    else:
        brace = text.index("{")
        block = '\n\t"nodeAttrs": [\n\t\t%s,\n\t],\n' % entry
        new_text = text[:brace + 1] + block + text[brace + 1:]
    if not grant_stands(parse_policy(new_text), nodes):
        raise ValueError("the inserted policy does not carry the grant")
    return new_text


# --- the API ------------------------------------------------------------


def _api(key, method, path, body=None, headers=None):
    """One API call: (status, response headers, text).
    The credential rides the Authorization header only;
    the default opener honors the shell's proxy, which is
    the priced egress to the public API. HTTP errors are
    answers, not exceptions: their status and body are
    the caller's evidence."""
    url = _API_BASE + path
    data = body.encode() if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + key)
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, dict(resp.headers.items()), \
                resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items() or {}), \
            exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        raise ConnectionError(str(exc.reason)) from exc


def _get_policy(key):
    status, headers, text = _api(
        key, "GET", "/tailnet/-/acl",
        headers={"Accept": "application/hujson"})
    if status != 200:
        raise RuntimeError("read: the policy read answered %d" % status)
    for name, value in headers.items():
        if name.lower() == "etag":
            return value, text
    return None, text


def _resolve_addresses(key, nodes):
    """Each configured node's tailnet IPv4 address, from
    the devices read: a node matches by its hostname, its
    full DNS name, or that name's first label. A name no
    device carries is a resolve error, named: the script
    never guesses an address."""
    status, _h, text = _api(key, "GET", "/tailnet/-/devices")
    if status != 200:
        raise RuntimeError("resolve: the devices read answered %d" % status)
    devices = json.loads(text).get("devices") or []
    addresses = []
    for node in nodes:
        found = None
        for device in devices:
            names = {device.get("hostname") or "",
                     device.get("name") or "",
                     (device.get("name") or "").split(".")[0]}
            if node in names:
                for addr in device.get("addresses") or []:
                    if addr.count(".") == 3 and ":" not in addr:
                        found = addr
                        break
            if found:
                break
        if not found:
            raise RuntimeError(
                "resolve: no device named %s stands on the tailnet" % node)
        addresses.append(found)
    return addresses


def _record(verdict):
    """The verdict's record: stdout for the caller, the
    var face for the record. A failed record write is
    named in the verdict, never hidden."""
    try:
        _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _STATE_PATH.write_text(json.dumps(verdict, indent=2) + "\n")
        verdict["recorded"] = True
    except OSError:
        verdict["recorded"] = False
    print(json.dumps(verdict))
    return verdict


def main(argv):
    try:
        parsed = _argv.parse(DECLARATION, argv)
    except _argv.UsageError as exc:
        print(str(exc), file=sys.stderr)
        print(_argv.help_text(DECLARATION), file=sys.stderr, end="")
        return _argv.USAGE_EXIT
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    apply_mode = bool(parsed["flags"].get("apply"))
    key, nodes = _config()
    if not nodes:
        _record({"grant": "unconfigured",
                 "detail": "FUNNEL_GRANT_NODES names no nodes: the venue "
                           "host nodes are instance state, planted in "
                           "the pin (docs/funnel-transport.md)"})
        return 2
    if not key:
        _record({"grant": "unconfigured", "nodes": nodes,
                 "detail": "no API credential stands in the environment "
                           "or the pin: it is an owner-side setup item, "
                           "created once in the console and held in the "
                           "vault class"})
        return 2
    try:
        addrs = _resolve_addresses(key, nodes)
    except (ConnectionError, RuntimeError, ValueError) as exc:
        _record({"grant": "error", "stage": "resolve", "nodes": nodes,
                 "detail": str(exc)})
        return 3
    try:
        etag, text = _get_policy(key)
        policy = parse_policy(text)
    except (ConnectionError, RuntimeError, ValueError) as exc:
        _record({"grant": "error", "stage": "read", "nodes": nodes,
                 "detail": str(exc)})
        return 3
    if grant_stands(policy, addrs):
        _record({"grant": "standing", "nodes": nodes,
                 "addresses": addrs, "etag": etag})
        return 0
    if not apply_mode:
        _record({"grant": "absent", "nodes": nodes, "addresses": addrs,
                 "etag": etag,
                 "detail": "the grant does not stand; --apply writes it"})
        return 2
    try:
        candidate = insert_grant(text, addrs)
    except ValueError as exc:
        _record({"grant": "error", "stage": "insert", "nodes": nodes,
                 "detail": str(exc)})
        return 3
    try:
        status, _h, body = _api(
            key, "POST", "/tailnet/-/acl/validate", body=candidate,
            headers={"Content-Type": "application/hujson"})
        message = None
        try:
            parsed_body = json.loads(body) if body.strip() else {}
            if isinstance(parsed_body, dict):
                message = parsed_body.get("message")
        except ValueError:
            message = None
        if status != 200 or message:
            _record({"grant": "error", "stage": "validate", "nodes": nodes,
                     "detail": "the validate call answered %d: %s"
                               % (status, (message or body[:200]))})
            return 3
        headers = {"Content-Type": "application/hujson"}
        if etag:
            headers["If-Match"] = etag
        status, _h, body = _api(
            key, "POST", "/tailnet/-/acl", body=candidate, headers=headers)
        if status == 412:
            _record({"grant": "error", "stage": "conflict", "nodes": nodes,
                     "detail": "the policy changed under the write "
                               "(ETag mismatch); re-run to re-price it"})
            return 3
        if status != 200:
            _record({"grant": "error", "stage": "write", "nodes": nodes,
                     "detail": "the write answered %d: %s"
                               % (status, body[:200])})
            return 3
        _etag2, text2 = _get_policy(key)
        if not grant_stands(parse_policy(text2), addrs):
            _record({"grant": "error", "stage": "verify", "nodes": nodes,
                     "detail": "the write answered 200 but the read-back "
                               "does not carry the grant"})
            return 3
    except (ConnectionError, RuntimeError, ValueError) as exc:
        _record({"grant": "error", "stage": "write", "nodes": nodes,
                 "detail": str(exc)})
        return 3
    _record({"grant": "applied", "nodes": nodes, "addresses": addrs})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
