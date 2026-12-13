#!/usr/bin/env python3
"""The keeper setup tool: it makes the agent's half of
applying the routine manifest mechanical. The manifest
(harness/<id>/keeper/routines.json) declares the
routines; this tool validates it, plans the routines-
tool actions against the recorded setup state
(pipeline/platform/var/keeper/state.json, untracked),
compares a live routine against the declaration, and
doctors a finished setup. It names no harness in code:
the harness id is an argument, and every value it
records (routine ids, URLs, the owner zone) is setup
state, never tracked data.

The routine set is the addendum's: a stall-watch
event_source routine (the main wake — zero tokens while
the published status file is fresh and clear) and a
scheduled keeper that is only a daily backstop.
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

OPS_DIR = Path(__file__).resolve().parent
ROOT = OPS_DIR.parents[2]
VAR_DIR = ROOT / "pipeline" / "platform" / "var"
KEEPER_STATE = VAR_DIR / "keeper"

sys.path.insert(0, str(OPS_DIR))
import keeper_manifest  # noqa: E402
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
# are one flag, unknown flags, unknown verbs and
# surplus positionals refuse at exit 2, and help is
# generated from this declaration.
DECL = {
    "name": "keeper_setup",
    "flags": {
        "harness": {"takes_value": True, "required": True,
                    "help": "the harness id whose keeper is set up"},
    },
    "verbs": {
        "validate": {},
        "plan": {"flags": {
            "owner-tz": {"takes_value": True, "default": "UTC",
                         "help": "the owner's timezone"}}},
        "compare": {"flags": {
            "key": {"takes_value": True, "required": True,
                    "help": "the routine key to compare"}}},
        "record": {"flags": {
            "key": {"takes_value": True, "required": True,
                    "help": "the routine key to record"},
            "id": {"takes_value": True, "required": True,
                   "help": "the routine id to record"},
            "url": {"takes_value": True,
                    "help": "the routine url to record"}}},
        "secret": {},
        "test-wake": {},
        "fingerprint": {},
        "doctor": {},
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


# -- cron zone conversion --------------------------------
def _expand(field, low, high):
    values = set()
    for part in field.split(","):
        if part == "*":
            values.update(range(low, high + 1))
        elif part.startswith("*/"):
            step = int(part[2:])
            values.update(range(low, high + 1, step))
        elif "-" in part:
            start, end = part.split("-", 1)
            values.update(range(int(start), int(end) + 1))
        else:
            values.add(int(part))
    return sorted(values)


def convert_cron(cron, from_zone, to_zone, on_date):
    """A schedule trigger's cron re-expressed in another
    zone for the given date. Exact for daily and weekly
    forms (the forms the manifest uses); any other form
    is returned unchanged and the caller must not treat
    the result as converted."""
    fields = cron.split()
    if len(fields) != 5:
        return cron, False
    minute_f, hour_f, dom, month, dow = fields
    if month != "*" or (dom != "*" and dow != "*"):
        return cron, False
    try:
        minutes = _expand(minute_f, 0, 59)
        hours = _expand(hour_f, 0, 23)
        dows = _expand(dow, 0, 7) if dow != "*" else None
    except ValueError:
        return cron, False
    if len(minutes) != 1 or len(hours) != 1:
        return cron, False
    source = ZoneInfo(from_zone)
    target = ZoneInfo(to_zone)
    moment = datetime.combine(
        on_date, time(hours[0], minutes[0]),
        tzinfo=source).astimezone(target)
    new_dow = dow
    if dows is not None:
        # cron dow: 0 or 7 is Sunday; datetime weekday:
        # Monday is 0. Shift by the day delta.
        delta = (moment.date() - on_date).days
        shifted = sorted({(day + delta) % 7 for day in dows})
        new_dow = ",".join(str(day) for day in shifted)
    return (f"{moment.minute} {moment.hour} {dom} {month} "
            f"{new_dow}"), True


# -- setup state ------------------------------------------
def state_path(root):
    return Path(root) / "pipeline" / "platform" / "var" \
        / "keeper" / "state.json"


def load_state(root):
    try:
        with open(state_path(root), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"routines": {}}


def save_state(root, state):
    path = state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
        fh.write("\n")
    os.chmod(path, 0o600)


def secret_path(root):
    return Path(root) / "pipeline" / "platform" / "var" \
        / "keeper" / "webhook.secret"


# -- the tool ----------------------------------------------
class KeeperSetup:
    def __init__(self, root, harness):
        self.root = Path(root)
        self.harness = harness
        self.manifest = keeper_manifest.load_manifest(
            self.root, harness)

    def routine_args(self, routine, owner_tz, on_date=None):
        """The exact routines-tool arguments for one
        routine: the manifest form, with the schedule
        converted to the owner zone and the prompt's
        <root> substituted from the live checkout."""
        on_date = on_date or date.today()
        trigger = dict(routine["trigger"])
        if trigger.get("kind") == "schedule":
            converted, exact = convert_cron(
                trigger["cron"], trigger.get("zone", "UTC"),
                owner_tz, on_date)
            trigger = {**trigger, "cron": converted,
                       "zone": owner_tz,
                       "cron_utc": routine["trigger"]["cron"],
                       "converted_exactly": exact}
        prompt = keeper_manifest.prompt_text(
            self.root, self.harness, routine).replace(
                "<root>", str(self.root))
        return {
            "name": f"workhorse:{routine['key']}",
            "key": routine["key"],
            "trigger": trigger,
            "prompt": prompt,
            "deliverTo": routine["deliverTo"],
        }

    def applied_form(self, routine, owner_tz):
        args = self.routine_args(routine, owner_tz)
        return {"trigger": args["trigger"],
                "prompt_sha256": keeper_manifest.prompt_sha(
                    self.root, self.harness, routine)}

    def plan(self, owner_tz):
        state = load_state(self.root)
        if owner_tz:
            state["owner_tz"] = owner_tz
        actions = []
        for routine in self.manifest.get("routines", []):
            key = routine["key"]
            recorded = state.get("routines", {}).get(key)
            args = self.routine_args(
                routine, owner_tz or "UTC")
            if recorded is None:
                actions.append({"key": key, "action": "create",
                                "args": args})
            elif recorded.get("applied") != self.applied_form(
                    routine, owner_tz or "UTC"):
                actions.append({"key": key, "action": "update",
                                "id": recorded.get("id"),
                                "args": args})
            else:
                actions.append({"key": key, "action": "none",
                                "id": recorded.get("id")})
        return actions

    def compare(self, key, incoming):
        """Drift lines for a live routine read: the
        declared fields only — account-specific fields
        (ids, URLs, timestamps) are ignored by design."""
        routine = self._routine(key)
        state = load_state(self.root)
        owner_tz = state.get("owner_tz", "UTC")
        expected = self.routine_args(routine, owner_tz)
        drift = []
        for field in ("name", "deliverTo"):
            if incoming.get(field) != expected[field]:
                drift.append(
                    f"{key}: {field} is {incoming.get(field)!r}, "
                    f"declared {expected[field]!r}")
        if incoming.get("trigger") != expected["trigger"]:
            drift.append(f"{key}: trigger differs from the "
                         f"declaration")
        prompt = incoming.get("prompt")
        if prompt is not None and prompt != expected["prompt"]:
            drift.append(f"{key}: prompt differs from the "
                         f"declaration")
        return drift

    def record(self, key, routine_id, url=None, owner_tz=None):
        state = load_state(self.root)
        tz = owner_tz or state.get("owner_tz", "UTC")
        routine = self._routine(key)
        entry = {"id": routine_id,
                 "applied": self.applied_form(routine, tz)}
        if url:
            entry["url"] = url
        state.setdefault("routines", {})[key] = entry
        if owner_tz:
            state["owner_tz"] = owner_tz
        save_state(self.root, state)

    def ensure_secret(self):
        path = secret_path(self.root)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_hex(32) + "\n",
                            encoding="utf-8")
            os.chmod(path, 0o600)
        return path

    def test_wake(self):
        path = self.ensure_secret()
        secret = path.read_text(encoding="utf-8").strip()
        payload = {"kind": "test", "needs_agent": True,
                   "reason": "test-wake"}
        body = json.dumps(payload, sort_keys=True).encode()
        signature = hmac.new(secret.encode(), body,
                             hashlib.sha256).hexdigest()
        return {"payload": payload, "signature": signature}

    def doctor(self):
        drift = []
        ops = self.root / "pipeline" / "platform" / "ops"
        problems = unitreg.validate_registry(ops)
        drift.extend(f"registry: {problem}"
                     for problem in problems)
        platform = {}
        try:
            with open(self.root / "pipeline" / "platform" / "var"
                      / "config" / "platform.json",
                      encoding="utf-8") as fh:
                platform = json.load(fh)
        except (OSError, ValueError):
            drift.append("platform.json: not set up")
        declared = self.manifest.get("keeper_actuator")
        if platform.get("actuator") != declared:
            drift.append(
                f"actuator: live {platform.get('actuator')!r} "
                f"!= declared {declared!r}")
        state = load_state(self.root)
        owner_tz = state.get("owner_tz", "UTC")
        for routine in self.manifest.get("routines", []):
            key = routine["key"]
            recorded = state.get("routines", {}).get(key)
            if recorded is None:
                drift.append(f"routine {key}: not recorded")
            elif recorded.get("applied") != self.applied_form(
                    routine, owner_tz):
                drift.append(
                    f"routine {key}: applied form drifted "
                    f"from the declaration")
        return drift

    def fingerprint(self):
        return keeper_manifest.behavior_fingerprint(
            self.root, self.harness)

    def _routine(self, key):
        for routine in self.manifest.get("routines", []):
            if routine["key"] == key:
                return routine
        raise KeyError(key)


def main(argv=None):
    args, command, rc = _parse(argv)
    if args is None:
        return rc
    tool = KeeperSetup(ROOT, args.harness)
    if command == "validate":
        problems = unitreg.validate_registry(
            ROOT / "pipeline" / "platform" / "ops")
        for routine in tool.manifest.get("routines", []):
            keeper_manifest.prompt_sha(ROOT, harness, routine)
        if problems:
            print("\n".join(problems))
            return 1
        print("ok")
        return 0
    if command == "plan":
        owner_tz = args.owner_tz
        state = load_state(ROOT)
        if state.get("owner_tz") != owner_tz:
            state["owner_tz"] = owner_tz
            save_state(ROOT, state)
        print(json.dumps(tool.plan(owner_tz), indent=2))
        return 0
    if command == "compare":
        key = args.key
        incoming = json.load(sys.stdin)
        drift = tool.compare(key, incoming)
        if drift:
            print("\n".join(drift))
        return 0
    if command == "record":
        tool.record(args.key, args.id, args.url)
        return 0
    if command == "secret":
        print(tool.ensure_secret())
        return 0
    if command == "test-wake":
        print(json.dumps(tool.test_wake(), indent=2))
        return 0
    if command == "fingerprint":
        print(tool.fingerprint())
        return 0
    if command == "doctor":
        drift = tool.doctor()
        print(tool.fingerprint())
        if drift:
            print("\n".join(drift))
            return 1
        return 0
    raise AssertionError(f"unhandled verb {command}")


if __name__ == "__main__":
    raise SystemExit(main())
