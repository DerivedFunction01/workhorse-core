#!/usr/bin/env python3
"""The zero-token stall watch's box-side sweep (keeper
bootstrap GB-9, in the addendum's form). Each pass is a
plain script — no agent tokens: it collects the box's
progress facts into status.json (heartbeat_at; per-unit
last_progress_at and active; todo counts; needs_agent
plus a reason), and publishes the file when the
status-publish binding is enabled in the untracked
keeper state (var/keeper/publish.json names the target
repo checkout generically — the live path is setup
state, never tracked data). A server-side event_source
routine polls the published file and wakes an agent
only on a stale heartbeat or a needs_agent transition;
this sweep is what keeps that file honest.

Modes:
  (default)          one collect + write + publish pass
  --from-bootstrap N record bootstrap's exit N as an
                     escalation in this pass (bootstrap
                     --wake drives this form)
  --wake             run bootstrap.py, then a pass that
                     records its exit the same way

needs_agent rules, all file facts: an enabled unit
whose supervisor pidfile is missing under the process
actuator (unit-down), a unit log stale beyond
--stale-s (unit-stale), a flag file at
var/keeper/needs-agent.json carrying a reason (a
conflict another pass could not resolve), or a
bootstrap exit of 1 or 3 recorded for this pass.
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_platform_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

OPS_DIR = Path(__file__).resolve().parent
ROOT = OPS_DIR.parents[2]
VAR_DIR = ROOT / "pipeline" / "platform" / "var"
KEEPER_DIR = VAR_DIR / "keeper"

sys.path.insert(0, str(OPS_DIR))
import unitreg  # noqa: E402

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
    "name": "status_sweep",
    "flags": {
        "stale-s": {"takes_value": True,
                    "help": "the staleness bound in seconds"},
        "from-bootstrap": {"takes_value": True,
                           "help": "run the pass with this bootstrap "
                                   "exit code"},
        "wake": {"help": "run bootstrap first, then the pass"},
    },
}


def _parse(argv):
    """Parse through the unified argv module: returns
    (args, verb, None) on success, (None, None,
    exit_code) after printing the refusal or the
    help."""
    outcome = uargv.parse_only(
        DECL, sys.argv[1:] if argv is None else argv)
    if not outcome["ok"]:
        print(outcome["error"], file=sys.stderr)
        print(outcome["usage"], file=sys.stderr)
        return None, None, uargv.USAGE_EXIT
    if "help" in outcome:
        print(outcome["help"], end="")
        return None, None, 0
    result = outcome["result"]
    merged = dict(result["flags"])
    merged.update(result["positionals"])
    args = SimpleNamespace(
        **{key.replace("-", "_"): value
           for key, value in merged.items()})
    return args, result["verb"], None

DEFAULT_STALE_S = 900


def _iso(epoch):
    return datetime.fromtimestamp(
        epoch, tz=timezone.utc).isoformat()


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def collect(root, stale_s=DEFAULT_STALE_S, bootstrap_exit=None,
            now=None):
    root = Path(root)
    ops = root / "pipeline" / "platform" / "ops"
    var = root / "pipeline" / "platform" / "var"
    values = unitreg.runtime_values(ops)
    registry = unitreg.load(ops)
    now = time.time() if now is None else now
    platform = _read_json(var / "config" / "platform.json") or {}
    actuator = env.get(
        "WORKHORSE_ACTUATOR", platform.get("actuator", "systemd"))
    reasons = []
    units = {}
    for desc in sorted(registry.values(),
                       key=lambda item: item["order"]):
        if desc["kind"] not in ("service", "poller") \
                or not desc["enabled"]:
            continue
        resolved = unitreg.resolve(desc, values)
        log = resolved.get("log")
        progress = None
        if log and Path(log).is_file():
            progress = Path(log).stat().st_mtime
        active = None
        if actuator == "process":
            pidfile = var / "proc" / f"{desc['id']}.pid"
            active = pidfile.is_file()
            if not active and desc["kind"] == "service":
                reasons.append(f"unit-down:{desc['id']}")
        if progress is not None and now - progress > stale_s \
                and desc["kind"] == "service":
            reasons.append(f"unit-stale:{desc['id']}")
        units[desc["id"]] = {
            "last_progress_at": _iso(progress)
            if progress is not None else None,
            "active": active,
        }
    todos = {"total": 0, "by_status": {}}
    for candidate in (var / "todos.json",
                      root / "pipeline" / "workbench" / "var"
                      / "todos.json"):
        data = _read_json(candidate)
        if isinstance(data, list):
            todos["total"] = len(data)
            for item in data:
                status = str(item.get("status", "unknown"))
                todos["by_status"][status] = \
                    todos["by_status"].get(status, 0) + 1
            break
        if isinstance(data, dict) and "counts" in data:
            todos = {"total": data["counts"].get("total", 0),
                     "by_status": data["counts"]}
            break
    flag = _read_json(var / "keeper" / "needs-agent.json")
    if isinstance(flag, dict) and flag.get("reason"):
        reasons.append(str(flag["reason"]))
    if bootstrap_exit in (1, 3):
        reasons.append(f"bootstrap-exit-{bootstrap_exit}")
    return {
        "heartbeat_at": _iso(now),
        "units": units,
        "todos": todos,
        "needs_agent": bool(reasons),
        "needs_agent_reason": "; ".join(reasons) or None,
    }


def publish(root, status):
    """Publish status.json through the untracked binding.
    Returns a word: disabled, unconfigured, published, or
    failed. The binding (var/keeper/publish.json) names
    the target repo checkout and remote; it is enabled
    only when setup enabled it."""
    root = Path(root)
    keeper = root / "pipeline" / "platform" / "var" / "keeper"
    config = _read_json(keeper / "publish.json")
    local = keeper / "status.json"
    local.parent.mkdir(parents=True, exist_ok=True)
    with open(local, "w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=2)
        fh.write("\n")
    if not config:
        marker = keeper / ".missing-state-logged"
        if not marker.exists():
            print("status-sweep: no publish binding recorded; "
                  "status written locally only", file=sys.stderr)
            marker.write_text("logged\n", encoding="utf-8")
        return "unconfigured"
    if not config.get("enabled"):
        return "disabled"
    repo = Path(config.get("repo", ""))
    if not repo.is_dir():
        return "failed"
    target = repo / "status.json"
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(status, fh, indent=2)
        fh.write("\n")
    branch = config.get("branch", "main")
    remote = config.get("remote", "origin")
    for argv in (["git", "-C", str(repo), "add", "status.json"],
                 ["git", "-C", str(repo), "commit", "-q", "-m",
                  "status"],
                 ["git", "-C", str(repo), "push", "-q", remote,
                  branch]):
        proc = subprocess.run(argv, capture_output=True,
                              text=True, timeout=120)
        if proc.returncode != 0:
            if "nothing to commit" in (proc.stdout + proc.stderr):
                continue
            return "failed"
    return "published"


def run_pass(root, stale_s=DEFAULT_STALE_S, bootstrap_exit=None):
    status = collect(root, stale_s=stale_s,
                     bootstrap_exit=bootstrap_exit)
    outcome = publish(root, status)
    return status, outcome


def main(argv=None):
    args, _verb, rc = _parse(argv)
    if args is None:
        return rc
    stale_s = (int(args.stale_s)
               if args.stale_s is not None else DEFAULT_STALE_S)
    if args.from_bootstrap is not None:
        code = int(args.from_bootstrap)
        _, outcome = run_pass(ROOT, stale_s, bootstrap_exit=code)
        return 0 if outcome != "failed" else 1
    if args.wake:
        proc = subprocess.run(
            [sys.executable, str(OPS_DIR / "bootstrap.py")],
            capture_output=True, text=True, timeout=900)
        _, outcome = run_pass(ROOT, stale_s,
                              bootstrap_exit=proc.returncode)
        return 0 if outcome != "failed" else 1
    _, outcome = run_pass(ROOT, stale_s)
    return 0 if outcome != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
