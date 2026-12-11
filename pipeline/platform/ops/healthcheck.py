#!/usr/bin/env python3
"""The platform health probe: every surface answers on
its own port, or the verdict names the silent ones.

Surfaces and their health shapes (each surface's own):
  scheduling  GET /health        -> 200, {"status": "ok",
                                  "state_error": null, ...}
  workbench   GET /api/health    -> 200, {"ok": true, ...}
  lease panel GET /api/outbox    -> 200, {"events": [...], ...}

The attention surface is not probed here: it folded
into the workbench (attention-system fold plan), so
its health is the workbench surface's verdict on
:8902 — there is no :8797 surface to probe.

Two forms. The whole-fleet form (no argument) is the
original conjunctive verdict: exit 0 iff every surface
answers. The per-unit form (--unit <name>) probes only
the surfaces the named systemd unit serves — core
(scheduling, the coupled process),
workbench (workbench), venue (lease panel) — and its
verdict carries the unit name; it is the form the
per-unit watchdog ladders confirm against, so one
unit's outage is never read through another unit's
surfaces.

Bounded (a per-surface timeout, a small total budget),
read-only, and quiet on success beyond the verdict line.
Exit 0 iff every probed surface answers; the verdict is
one JSON object on stdout either way. Ports and hosts
come from the surfaces' own env seams where they have
them, with WORKHORSE_HEALTH_TIMEOUT_S as the probe
budget. The scheduling surface's port has one source of
truth — the scheduling live config — with SCHEDULER_PORT
as an explicit override; there is no default port here,
so a stale literal can never stand in for the config: an
unresolvable port is a down verdict naming the cause,
never a probe of a guessed port.
"""

import json
import os
import sys
import urllib.request

TIMEOUT_S = float(os.environ.get("WORKHORSE_HEALTH_TIMEOUT_S", "5"))

# Which surfaces each systemd unit serves (the serve
# split: process boundaries follow coupling). The
# whole-fleet form probes all of them.
UNIT_SURFACES = {
    "core": ("scheduling",),
    "workbench": ("workbench",),
    "venue": ("lease-panel",),
}


def _get(url):
    req = urllib.request.Request(url, method="GET")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=TIMEOUT_S) as resp:
        return resp.status, json.loads(resp.read())


def _probe(name, url, healthy):
    if url is None:
        return {"surface": name, "url": None, "ok": False,
                "error": "scheduling port unresolved: "
                         "SCHEDULER_PORT is unset and the "
                         "scheduling config carries no port"}
    try:
        status, payload = _get(url)
    except Exception as exc:  # refused, timed out, bad JSON
        return {"surface": name, "url": url, "ok": False,
                "error": f"{type(exc).__name__}: {exc}"[:200]}
    ok = status == 200 and healthy(payload)
    return {"surface": name, "url": url, "ok": ok,
            "status": status}


def _scheduler_port():
    """The scheduling surface's port: the SCHEDULER_PORT
    override when set, else the scheduling live config's
    port (the one source of truth — the same config the
    serve binds). None when neither yields a port."""
    env_port = os.environ.get("SCHEDULER_PORT")
    if env_port:
        try:
            return int(env_port)
        except ValueError:
            return None
    try:
        with open(_load_paths().SCHEDULING_CONFIG,
                  encoding="utf-8") as fh:
            config = json.load(fh)
        return int(config["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _surfaces():
    port = _scheduler_port()
    scheduling_url = (f"http://127.0.0.1:{port}/health"
                      if port is not None else None)
    return [
        ("scheduling",
         scheduling_url,
         lambda p: p.get("status") == "ok"
         and p.get("state_error") is None),
        ("workbench",
         f"http://127.0.0.1:{os.environ.get('WB_VIEWER_PORT', '8902')}"
         "/api/health",
         lambda p: p.get("ok") is True),
        ("lease-panel",
         f"http://127.0.0.1:{os.environ.get('VENUE_LEASE_UI_PORT', '8903')}"
         "/api/outbox",
         lambda p: "events" in p),
    ]


def surfaces_for(unit=None):
    """The surface definitions a probe form covers:
    one unit's surfaces, or every surface when unit is
    None (the whole-fleet form)."""
    surfaces = _surfaces()
    if unit is None:
        return surfaces
    names = UNIT_SURFACES[unit]
    return [surface for surface in surfaces
            if surface[0] in names]


import importlib.util  # noqa: E402


def _load_paths():
    """The platform paths spine, loaded by path (the
    package's standing bootstrap form)."""
    spec = importlib.util.spec_from_file_location(
        "pipeline_platform_paths",
        os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "..", "paths.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_argv():
    """The unified argv module, located through the
    paths spine and loaded by path."""
    spec = importlib.util.spec_from_file_location(
        "pipeline_platform_argv", _load_paths().ARGV)
    module = importlib.util.module_from_spec(spec)
    sys.modules["pipeline_platform_argv"] = module
    spec.loader.exec_module(module)
    return module


uargv = _load_argv()
from types import SimpleNamespace  # noqa: E402


# The declared surface, parsed by the unified argv
# module (pipeline/platform/argv.py): both value forms
# are one flag, unknown flags and surplus positionals
# refuse at exit 2, and help is generated from this
# declaration.
DECL = {
    "name": "healthcheck",
    "flags": {
        "unit": {"takes_value": True, "choices": sorted(UNIT_SURFACES), "help": 'probe only the surfaces this unit serves'},
    },
}

def _parse(argv):
    outcome = uargv.parse_only(
        DECL, sys.argv[1:] if argv is None else argv)
    if not outcome["ok"]:
        print(outcome["error"], file=sys.stderr)
        print(outcome["usage"], file=sys.stderr)
        raise SystemExit(uargv.USAGE_EXIT)
    if "help" in outcome:
        print(outcome["help"], end="")
        raise SystemExit(0)
    result = outcome["result"]
    merged = dict(result["flags"])
    merged.update(result["positionals"])
    return SimpleNamespace(
        **{key.replace("-", "_"): value
           for key, value in merged.items()})


def main(argv=None) -> int:
    args = _parse(argv)
    verdicts = [_probe(*surface)
                for surface in surfaces_for(args.unit)]
    ok = all(v["ok"] for v in verdicts)
    verdict = {"ok": ok, "surfaces": verdicts}
    if args.unit is not None:
        verdict["unit"] = args.unit
    print(json.dumps(verdict, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
