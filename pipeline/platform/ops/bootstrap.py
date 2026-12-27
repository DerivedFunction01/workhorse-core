#!/usr/bin/env python3
"""The keeper bootstrap: the single entry point every
keeper fire runs. It reads the unit registry
(registry.d/ through unitreg.py), installs any missing
dependency in registry order, records a boot change,
and starts every enabled service and poller through the
host's actuator, running the watchdog ladder per unit.

Contract:
  * single flight — an flock on var/bootstrap.lock; a
    concurrent run stands down silently (exit 0);
  * silent when it acted on nothing (exit 0); otherwise
    one JSON report object on stdout, with exactly the
    keys ok, boot_id, boot_changed, actuator, acted,
    escalations, needs_human, registry_sha, manifest_sha;
  * --report always prints the report; --setup detects
    the host's actuator once and writes the live config
    (var/config/platform.json, var/config/host.json —
    the harness from --harness or the tracked binding
    that declares the keeper driver, and the skill
    destination the installer defaults to for it) and
    provisions the scheduling live config from its
    shipped example when absent;
    --wake also runs the status sweep's wake pass;
  * exits: 0 healthy or restored, 1 escalation (a ladder
    run escalated), 2 usage, 3 a human dep is missing —
    no script ever creates a human dep.

Two deps are host-shaped and handled here rather than
by argv: ssh-key (its presence is read from the key
folder var/config/host.json names; a new key is a human
step) and ssh-config (regenerated from that folder —
ssh.github.com on port 443 — when missing). The keeper
skill install (dep keeper-skill) runs through
tools/install_skills.py when that tool carries harness
skills; its destination is host.json's skill folder.
"""

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_platform_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)

OPS_DIR = Path(__file__).resolve().parent
ROOT = OPS_DIR.parents[2]
VAR_DIR = ROOT / "pipeline" / "platform" / "var"
CONFIG_DIR = VAR_DIR / "config"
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
    "name": "bootstrap",
    "flags": {
        "setup": {"help": "run the setup pass, then report"},
        "report": {"help": "print the pass result as JSON"},
        "wake": {"help": "run the wake pass"},
        "owner-tz": {"takes_value": True,
                     "help": "the owner's timezone for the setup pass"},
        "harness": {"takes_value": True,
                    "help": "the host's harness id for the setup pass"},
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


def _manifest_sha(root):
    try:
        import keeper_manifest
        return keeper_manifest.manifest_sha(root)
    except Exception:
        return ""

REPORT_KEYS = ("ok", "boot_id", "boot_changed", "actuator",
               "acted", "escalations", "needs_human",
               "registry_sha", "manifest_sha")

SSH_CONFIG = """\
Host github.com
    HostName ssh.github.com
    Port 443
    User git
    IdentityFile {key_path}
    IdentitiesOnly yes
"""


def _run(argv, **kwargs):
    return subprocess.run(argv, capture_output=True,
                          text=True, timeout=600, **kwargs)


def detect_actuator():
    """process when systemd is not running on this host
    (no systemctl, or it reports offline), else systemd."""
    systemctl = _which("systemctl")
    if systemctl is None:
        return "process"
    proc = _run([systemctl, "is-system-running"])
    state = (proc.stdout or "").strip()
    if state == "offline":
        return "process"
    if not state and proc.returncode != 0:
        return "process"
    return "systemd"


def _which(name):
    for entry in env_home.get("PATH", "").split(os.pathsep):
        candidate = Path(entry) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def read_config(name):
    try:
        with open(CONFIG_DIR / name, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def live_actuator():
    env = env_home.get("WORKHORSE_ACTUATOR")
    if env:
        return env
    return read_config("platform.json").get("actuator", "systemd")


def boot_id():
    source = Path(env_home.get(
        "WORKHORSE_BOOT_ID_FILE",
        "/proc/sys/kernel/random/boot_id"))
    try:
        return source.read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"


class Actuator:
    """The bash actuator verbs, driven as one-liners."""

    def __init__(self, name, ops=OPS_DIR):
        self.name = name
        self.script = Path(ops) / "actuators" / f"{name}.sh"

    def call(self, verb, unit):
        proc = _run(["bash", "-c",
                     f'. "{self.script}"\n{verb} "$1"',
                     "actuator", unit])
        return proc.returncode == 0


class Bootstrap:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.ops = self.root / "pipeline" / "platform" / "ops"
        self.var = self.root / "pipeline" / "platform" / "var"
        self.registry = unitreg.load(self.ops)
        self.values = unitreg.runtime_values(self.ops)
        self.actuator_name = live_actuator()
        self.actuator = Actuator(self.actuator_name, self.ops)
        self.acted = []
        self.escalations = []
        self.needs_human = []

    # -- dependencies ------------------------------------
    def dep_present(self, desc):
        if desc["id"] == "ssh-key":
            return self._ssh_key_present()
        if desc["id"] == "keeper-skill":
            return self._skill_present()
        check = desc.get("check") or []
        if not check:
            return True
        resolved = unitreg.resolve(desc, self.values)
        return _run(resolved["check"]).returncode == 0

    def dep_install(self, desc):
        if desc["id"] == "ssh-config":
            return self._write_ssh_config()
        if desc["id"] == "keeper-skill":
            return self._install_skill()
        resolved = unitreg.resolve(desc, self.values)
        install = resolved.get("install") or []
        if not install:
            return False
        return _run(install).returncode == 0

    def _host(self):
        try:
            with open(self.var / "config" / "host.json",
                      encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def _ssh_key_present(self):
        folder = self._host().get("key_folder")
        if not folder:
            return False
        return (Path(folder) / "id_ed25519").is_file()

    def _write_ssh_config(self):
        folder = self._host().get("key_folder")
        if not folder:
            return False
        ssh_dir = Path(self.values["HOME"]) / ".ssh"
        ssh_dir.mkdir(parents=True, exist_ok=True)
        config = ssh_dir / "config"
        config.write_text(
            SSH_CONFIG.format(key_path=f"{folder}/id_ed25519"),
            encoding="utf-8")
        return config.is_file()

    def _skill_dest(self):
        return self._host().get("skill_dest")

    def _skill_present(self):
        dest = self._skill_dest()
        if not dest:
            return False
        # The installer's output shape for the --dest
        # form bootstrap drives: the destination is the
        # skills folder itself, and each skill lands at
        # <dest>/<skill>/SKILL.md.
        return (Path(dest) / "workhorse-keeper-setup"
                / "SKILL.md").is_file()

    def _install_skill(self):
        dest = self._skill_dest()
        harness = self._host().get("harness", "")
        tool = self.root / "tools" / "install_skills.py"
        if not dest or not harness or not tool.is_file():
            return False
        proc = _run([sys.executable, str(tool), "--harness",
                     harness, "--dest", dest])
        return proc.returncode == 0 and self._skill_present()

    # -- the run ------------------------------------------
    def run(self, wake=False):
        self.var.mkdir(parents=True, exist_ok=True)
        deps = sorted(
            (d for d in self.registry.values()
             if d["kind"] == "dep" and d["enabled"]),
            key=lambda d: d["order"])
        blocked = set()
        for desc in deps:
            if self.dep_present(desc):
                continue
            if desc.get("human"):
                self.needs_human.append(desc["id"])
                blocked.add(desc["id"])
                continue
            if self.dep_install(desc):
                self.acted.append(f"dep:{desc['id']}")
            else:
                self.escalations.append(f"dep:{desc['id']}")
                blocked.add(desc["id"])
        current_boot = boot_id()
        boot_file = self.var / "boot-id"
        recorded = ""
        if boot_file.is_file():
            recorded = boot_file.read_text(
                encoding="utf-8").strip()
        boot_changed = bool(recorded) and recorded != current_boot
        if recorded != current_boot:
            self.var.mkdir(parents=True, exist_ok=True)
            boot_file.write_text(current_boot + "\n",
                                 encoding="utf-8")
            if boot_changed:
                self.acted.append("boot:recorded")
        units = sorted(
            (d for d in self.registry.values()
             if d["kind"] in ("service", "poller")
             and d["enabled"]),
            key=lambda d: d["order"])
        for desc in units:
            if blocked & set(desc.get("requires", [])):
                continue
            unit = desc["id"]
            if self.actuator.call("act_active", unit):
                continue
            if self.actuator.call("act_start", unit):
                self.acted.append(f"start:{unit}")
            proc = _run(
                ["bash", str(self.ops / "watchdog.sh")],
                env={**env_home.mapping(), "CORE_UNIT": unit,
                     "WORKHORSE_ACTUATOR": self.actuator_name})
            if proc.returncode != 0:
                self.escalations.append(unit)
        if wake:
            # The wake pass publishes this run's outcome
            # through the status sweep: the sweep records
            # bootstrap's own exit class as the escalation
            # fact, so the stall watch sees it. (The
            # sweep's --wake form is the standalone entry
            # that runs bootstrap; bootstrap itself drives
            # the --from-bootstrap form, never --wake.)
            sweep = self.ops / "status_sweep.py"
            if sweep.is_file():
                code = 3 if self.needs_human else \
                    1 if self.escalations else 0
                proc = _run([sys.executable, str(sweep),
                             "--from-bootstrap", str(code)])
                if proc.returncode != 0:
                    self.escalations.append("status-sweep")
        ok = not self.escalations and not self.needs_human
        return {
            "ok": ok,
            "boot_id": current_boot,
            "boot_changed": boot_changed,
            "actuator": self.actuator_name,
            "acted": self.acted,
            "escalations": self.escalations,
            "needs_human": self.needs_human,
            "registry_sha": unitreg.registry_sha(self.ops),
            "manifest_sha": _manifest_sha(self.root),
        }


def _discover_harness(root=ROOT):
    """The host's harness, read from the tracked
    bindings the way the keeper setup tool discovers
    its subjects: a binding that declares the
    keeper.driver capability with its keeper tree
    standing. Exactly one such harness names the
    host's; none or several is a host fact setup does
    not guess — the --harness flag states it."""
    found = []
    harness_dir = Path(root) / "harness"
    if not harness_dir.is_dir():
        return ""
    for binding_path in sorted(
            harness_dir.glob("*/binding.json")):
        try:
            binding = json.loads(
                binding_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if "keeper.driver" not in binding.get(
                "capabilities", {}):
            continue
        if (binding_path.parent / "keeper").is_dir():
            found.append(binding.get("id")
                         or binding_path.parent.name)
    return found[0] if len(found) == 1 else ""


def _provision_scheduling_config(root=ROOT):
    """Core's live config, provisioned from the shipped
    example when absent: the serve refuses without it,
    and setup is the pass that makes a fresh box
    startable. An existing config is the host's own
    state and is never overwritten."""
    config = Path(root) / "pipeline" / "scheduling" \
        / "config.json"
    example = Path(root) / "pipeline" / "scheduling" \
        / "config.example.json"
    if not config.is_file() and example.is_file():
        config.write_bytes(example.read_bytes())
    return config.is_file()


def setup(owner_tz=None, harness=None):
    """Detect the host once and write the live config.
    Ordinary runs never re-detect."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    actuator = detect_actuator()
    platform = read_config("platform.json")
    platform["actuator"] = actuator
    with open(CONFIG_DIR / "platform.json", "w",
              encoding="utf-8") as fh:
        json.dump(platform, fh, indent=2)
        fh.write("\n")
    host = read_config("host.json")
    host.setdefault("key_folder", "")
    if harness:
        host["harness"] = harness
    if not host.get("harness"):
        host["harness"] = _discover_harness()
    if not host.get("skill_dest") and host.get("harness"):
        # The skill installer's own default destination
        # for the harness, in this repo's untracked var
        # home — the value the install would use if
        # host.json named none.
        host["skill_dest"] = str(
            VAR_DIR / "harness" / host["harness"] / "skills")
    host.setdefault("skill_dest", "")
    host.setdefault("harness", "")
    if owner_tz:
        host["owner_tz"] = owner_tz
    with open(CONFIG_DIR / "host.json", "w",
              encoding="utf-8") as fh:
        json.dump(host, fh, indent=2)
        fh.write("\n")
    _provision_scheduling_config()
    return actuator


def main(argv=None, root=None):
    args, _verb, rc = _parse(argv)
    if args is None:
        return rc
    root = Path(root) if root is not None else ROOT
    report = args.report
    wake = args.wake
    owner_tz = args.owner_tz
    if args.setup:
        setup(owner_tz, getattr(args, "harness", None))
        report = True
    var_dir = root / "pipeline" / "platform" / "var"
    var_dir.mkdir(parents=True, exist_ok=True)
    lock_path = var_dir / "bootstrap.lock"
    with open(lock_path, "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0  # a concurrent run owns this pass
        result = Bootstrap(root=root).run(wake=wake)
    if report or result["acted"] or result["escalations"] \
            or result["needs_human"]:
        print(json.dumps(result, sort_keys=True))
    if result["needs_human"]:
        return 3
    if result["escalations"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
