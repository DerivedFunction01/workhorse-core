#!/usr/bin/env python3
"""The supervised-unit registry: descriptors under
registry.d/ are the unit set of record for the platform's
survival machinery. Every consumer (health probe, VM boot
check, watchdog ladder, bootstrap, keeper doctor) reads
the set from here, so adding or removing a service is a
data edit — one new descriptor file — never a code edit.

A descriptor is stdlib JSON with no host literals: the
tokens {ROOT}, {PYTHON}, {HOME} and {VAR} inside its
strings resolve at run time from the caller's location
and environment, exactly like the unit render values in
install-units.sh. `units-spec.json` stays the systemd
render set of record; a descriptor with a systemd form
names the spec entries it claims, and the test suite
fails when the two disagree in either direction.
"""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
import importlib.util as _env_importlib
_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_platform_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "env.py"))
env = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

OPS_DIR = Path(__file__).resolve().parent
REGISTRY_DIR = OPS_DIR / "registry.d"
SPEC_PATH = OPS_DIR / "units-spec.json"

KINDS = ("service", "poller", "dep")
COMMON_FIELDS = {"id", "kind", "enabled", "order", "requires", "note"}
UNIT_FIELDS = COMMON_FIELDS | {
    "command", "cwd", "env_file", "log", "health", "surfaces",
    "ports", "restart", "ladder", "systemd", "poll_interval_s"}
DEP_FIELDS = COMMON_FIELDS | {"check", "install", "human"}
EXPECT_KINDS = ("status-ok", "ok-true", "events")
TOKEN_RE = re.compile(r"\{([A-Z_]+)\}")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(desc, spec_outs=None):
    """Problems with one descriptor, as strings. When
    spec_outs (the units-spec.json output names) is
    given, claimed systemd entries must exist in it."""
    problems = []
    if not isinstance(desc, dict):
        return ["descriptor is not a JSON object"]
    kind = desc.get("kind")
    allowed = DEP_FIELDS if kind == "dep" else UNIT_FIELDS
    for key in sorted(set(desc) - allowed):
        problems.append(f"unknown field: {key}")
    if kind not in KINDS:
        problems.append(f"kind is not one of {KINDS}: {kind!r}")
        return problems
    if not isinstance(desc.get("id"), str) or not desc["id"]:
        problems.append("id is missing or not a string")
    if not isinstance(desc.get("enabled"), bool):
        problems.append("enabled is not a boolean")
    if not _is_int(desc.get("order")):
        problems.append("order is not an integer")
    requires = desc.get("requires", [])
    if not isinstance(requires, list) or not all(
            isinstance(item, str) for item in requires):
        problems.append("requires is not a list of ids")
    if kind == "dep":
        for field in ("check", "install"):
            value = desc.get(field)
            if not isinstance(value, list) or not all(
                    isinstance(item, str) for item in value):
                problems.append(f"{field} is not an argv list")
        if not isinstance(desc.get("human"), bool):
            problems.append("human is not a boolean")
        return problems
    if "poll_interval_s" in desc and (
            not _is_int(desc["poll_interval_s"])
            or desc["poll_interval_s"] <= 0):
        problems.append("poll_interval_s is not a positive count")
    command = desc.get("command")
    if not isinstance(command, list) or not command or not all(
            isinstance(item, str) for item in command):
        problems.append("command is not a non-empty argv list")
    restart = desc.get("restart") or {}
    if restart.get("policy") not in ("always", "on-failure"):
        problems.append("restart.policy is not always|on-failure")
    for field in ("backoff_s", "burst", "interval_s"):
        if not _is_int(restart.get(field)) or restart[field] < 0:
            problems.append(f"restart.{field} is not a count")
    ladder = desc.get("ladder") or {}
    for field in ("episode_s", "down_streak", "restore_window_s",
                  "fresh_window_s"):
        if not _is_int(ladder.get(field)) or ladder[field] < 0:
            problems.append(f"ladder.{field} is not a count")
    health = desc.get("health") or {}
    if "probe" in health:
        if health["probe"] != "healthcheck" or not health.get("unit"):
            problems.append("health probe form names no unit")
    elif "http" in health:
        if health.get("expect") not in ("status-ok", "ok-true", "200"):
            problems.append("health http expect is not a known form")
    else:
        problems.append("health names neither a probe nor an http form")
    for surface in desc.get("surfaces", []):
        if surface.get("expect") not in EXPECT_KINDS:
            problems.append(
                f"surface {surface.get('name')!r} expect is unknown")
        port = surface.get("port") or {}
        if not (_is_int(port.get("default")) or "from" in port
                or "env" in port):
            problems.append(
                f"surface {surface.get('name')!r} port is unresolved")
    systemd = desc.get("systemd") or {}
    units = systemd.get("units", [])
    if not isinstance(units, list) or not all(
            isinstance(item, str) for item in units):
        problems.append("systemd.units is not a list of names")
    elif spec_outs is not None:
        for name in units:
            if name not in spec_outs:
                problems.append(
                    f"systemd.units names no spec entry: {name}")
    return problems


def _registry_dir(root):
    root = Path(root)
    if (root / "registry.d").is_dir():
        return root / "registry.d"
    return root / "pipeline" / "platform" / "ops" / "registry.d"


def load(root):
    """Every descriptor under the registry, keyed by id.
    `root` is the ops directory or the repo root."""
    registry = {}
    for path in sorted(_registry_dir(root).glob("*.json")):
        with open(path, encoding="utf-8") as fh:
            desc = json.load(fh)
        registry[desc["id"]] = desc
    return registry


def validate_registry(root):
    """Cross-descriptor problems: filename/id agreement,
    dangling or cyclic requires, and the two-way
    cross-check against units-spec.json."""
    problems = []
    registry_dir = _registry_dir(root)
    registry = {}
    for path in sorted(registry_dir.glob("*.json")):
        with open(path, encoding="utf-8") as fh:
            desc = json.load(fh)
        if desc.get("id") != path.stem:
            problems.append(
                f"{path.name}: id {desc.get('id')!r} != filename")
        registry[desc.get("id")] = desc
    spec_outs = None
    spec_path = registry_dir.parent / "units-spec.json"
    if spec_path.is_file():
        with open(spec_path, encoding="utf-8") as fh:
            spec_outs = [entry["out"] for entry in json.load(fh)]
    claimed = {}
    for desc in registry.values():
        problems.extend(
            f"{desc.get('id')}: {problem}"
            for problem in validate(desc, spec_outs))
        for name in (desc.get("systemd") or {}).get("units", []):
            if name in claimed:
                problems.append(
                    f"spec entry {name} claimed by both "
                    f"{claimed[name]} and {desc.get('id')}")
            claimed[name] = desc.get("id")
        for dep in desc.get("requires", []):
            if dep not in registry:
                problems.append(
                    f"{desc.get('id')}: requires unknown id {dep}")
    if spec_outs is not None:
        for name in spec_outs:
            if name not in claimed:
                problems.append(
                    f"spec entry {name} is claimed by no descriptor")
    visiting, done = set(), set()

    def visit(node, trail):
        if node in done:
            return
        if node in visiting:
            problems.append(f"requires cycle: {' -> '.join(trail)}")
            return
        visiting.add(node)
        for dep in registry.get(node, {}).get("requires", []):
            if dep in registry:
                visit(dep, trail + [dep])
        visiting.discard(node)
        done.add(node)

    for node in registry:
        visit(node, [node])
    return problems


def runtime_values(root):
    """The token values for this host, derived the way
    install-units.sh derives its render values."""
    root = Path(root)
    if (root / "registry.d").is_dir():
        repo = root.parents[2]
    else:
        repo = root
    python = "/usr/bin/python3" if os.path.exists(
        "/usr/bin/python3") else "python3"
    return {
        "ROOT": str(repo),
        "PYTHON": python,
        "HOME": env.get("HOME", ""),
        "VAR": str(repo / "pipeline" / "platform" / "var"),
    }


def resolve(desc, values):
    """A copy of the descriptor with every {TOKEN} in its
    strings replaced from `values`."""
    def walk(value):
        if isinstance(value, str):
            return TOKEN_RE.sub(
                lambda match: values.get(match.group(1),
                                         match.group(0)), value)
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        return value

    return walk(desc)


def registry_sha(root):
    """sha256 over the canonical form of the raw
    (unresolved) descriptor set."""
    registry = load(root)
    canonical = json.dumps(registry, sort_keys=True,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _field(desc, dotted):
    value = desc
    for part in dotted.split("."):
        if isinstance(value, dict):
            value = value[part]
        elif isinstance(value, list):
            value = value[int(part)]
        else:
            raise KeyError(dotted)
    return value


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: unitreg.py list|get|command|surfaces|sha",
              file=sys.stderr)
        return 2
    root = OPS_DIR
    command, rest = argv[0], argv[1:]
    if command == "sha":
        print(registry_sha(root))
        return 0
    registry = load(root)
    if command == "list":
        kind = None
        if "--kind" in rest:
            kind = rest[rest.index("--kind") + 1]
        for desc in sorted(registry.values(),
                           key=lambda item: item["order"]):
            if kind is None or desc["kind"] == kind:
                print(desc["id"])
        return 0
    if command == "dump" and rest:
        desc = registry.get(rest[0])
        if desc is None:
            print(f"unitreg: unknown id {rest[0]}", file=sys.stderr)
            return 1
        print(json.dumps(resolve(desc, runtime_values(root)),
                         sort_keys=True))
        return 0
    if command in ("get", "getr", "command", "surfaces") and rest:
        desc = registry.get(rest[0])
        if desc is None:
            print(f"unitreg: unknown id {rest[0]}", file=sys.stderr)
            return 1
        if command == "getr":
            desc = resolve(desc, runtime_values(root))
            command = "get"
        if command == "command":
            resolved = resolve(desc, runtime_values(root))
            for token in resolved.get("command", []):
                print(token)
            return 0
        if command == "surfaces":
            for surface in desc.get("surfaces", []):
                port = surface.get("port") or {}
                if "from" in port:
                    port_text = "config"
                elif "env" in port and env.get(port["env"]):
                    port_text = env.require(port["env"])
                else:
                    port_text = str(port.get("default", ""))
                print(f"{surface['name']} {port_text} "
                      f"{surface['path']}")
            return 0
        value = _field(desc, rest[1])
        if isinstance(value, (dict, list)):
            print(json.dumps(value, sort_keys=True))
        else:
            print(value)
        return 0
    print(f"unitreg: unknown command {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
