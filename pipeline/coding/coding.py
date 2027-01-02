"""Coding-agent registry core: load, validate, translate, resolve.
The registry (config/agents.json) is the single source for every
naming fact about an agent; this module reads it, validates its
shape, builds native argv, resolves models, and prices placements.
"""
import json
import shutil
import subprocess
from pathlib import Path

try:
    from . import env as env_home
except ImportError:
    import env as env_home

LEG = Path(__file__).resolve().parent
REGISTRY_PATH = LEG / "config" / "agents.json"
OVERLAY_PATH = LEG / "var" / "model-policy.json"
TRACKED_FILES = ("config/agents.json", "AGENTS.md", "coding.py",
                 "install.py", "bin/coding", "test_coding.py")
MODES = ("plan", "ask", "code", "orchestrate", "brief")
PLACEMENTS = ("venue-sealed", "venue-direct", "here")
SANDBOX_MAP = {"read-only": "read-only", "writable": "workspace-write"}


class Refusal(Exception):
    """A named refusal state; the wrapper prints it and exits nonzero."""


def load_registry(path=REGISTRY_PATH, overlay_path=OVERLAY_PATH):
    """The tracked registry carries structure and a placeholder
    only; the untracked overlay, when it stands, replaces the
    policy and the per-agent model rows with the working set."""
    reg = json.loads(Path(path).read_text(encoding="utf-8"))
    overlay_file = Path(overlay_path) if overlay_path else None
    if overlay_file is not None and overlay_file.exists():
        overlay = json.loads(overlay_file.read_text(encoding="utf-8"))
        if "model_policy" in overlay:
            reg["model_policy"] = overlay["model_policy"]
        for agent_id, rows in overlay.get("models", {}).items():
            if agent_id in reg.get("agents", {}):
                reg["agents"][agent_id]["models"] = rows
        reg["overlay"] = "loaded"
    return reg


def tracked_content_findings(tracked, overlay):
    """The leg's tracked-content ban: the literal set is drawn
    from the untracked overlay, minus the literals the tracked
    placeholder itself carries; no tracked file may carry any."""
    def literals(policy, models):
        out = set()
        for lab in policy.get("allowed_labs", []):
            out.add(lab)
        for e in policy.get("excluded_labs", []):
            out.add(e["lab"])
        for c in policy.get("conditional_labs", []):
            out.add(c["lab"])
        for rows in models.values():
            for row in rows:
                for key in ("name", "alias"):
                    if row.get(key):
                        out.add(row[key])
                if row.get("lab"):
                    out.add(row["lab"])
        return {x for x in out if len(x) >= 3}
    overlay_models = overlay.get("models", {})
    banned = literals(overlay.get("model_policy", {}), overlay_models)
    placeholder_models = {aid: a.get("models", [])
                          for aid, a in tracked.get("agents", {}).items()}
    banned -= literals(tracked.get("model_policy", {}), placeholder_models)
    findings = []
    for rel in TRACKED_FILES:
        text = (LEG / rel).read_text(encoding="utf-8")
        for literal in sorted(banned):
            if literal in text:
                findings.append(f"{rel}: carries overlay literal {literal}")
    return findings


def validate_registry(reg):
    """Return a list of shape errors; empty means the registry stands."""
    errors = []
    if reg.get("schema") != 1:
        errors.append("schema must be 1")
    if "model_policy" not in reg:
        errors.append("registry carries no model_policy")
    agents = reg.get("agents")
    if not isinstance(agents, dict) or not agents:
        return errors + ["agents must be a non-empty object"]
    for agent_id, a in agents.items():
        for field in ("display_name", "native_bin", "version", "install",
                      "capabilities", "modes", "models", "list_verbs"):
            if field not in a:
                errors.append(f"{agent_id}: missing field {field}")
        v = a.get("version", {})
        for field in ("pin", "verified_at", "verification"):
            if not v.get(field):
                errors.append(f"{agent_id}: version.{field} missing")
        prov = a.get("install", {}).get("provisioning", {})
        if not prov.get("script") or not prov.get("package_source"):
            errors.append(f"{agent_id}: install.provisioning incomplete")
        caps = a.get("capabilities", {})
        for placement in PLACEMENTS:
            surface = caps.get(placement)
            if surface is None:
                errors.append(f"{agent_id}: capabilities missing {placement}")
                continue
            if "own_tools" not in surface or "system_tools" not in surface:
                errors.append(f"{agent_id}/{placement}: surface lacks tool rows")
            if not isinstance(surface.get("concurrency"), dict) or \
                    "browser-playwright" not in surface.get("concurrency", {}):
                errors.append(f"{agent_id}/{placement}: concurrency lacks browser-playwright bound")
        modes = a.get("modes", {})
        for mode in MODES:
            row = modes.get(mode)
            if row is None:
                errors.append(f"{agent_id}: modes missing {mode}")
                continue
            if row.get("supported") and not row.get("native_argv"):
                errors.append(f"{agent_id}/{mode}: supported with empty native_argv")
            if row.get("sandbox_default") not in ("read-only", "writable"):
                errors.append(f"{agent_id}/{mode}: bad sandbox_default")
        for m in a.get("models", []):
            if m.get("resolved") and not m.get("name"):
                errors.append(f"{agent_id}: resolved model row without a name")
            if not m.get("source"):
                errors.append(f"{agent_id}: model row without a source")
            errors.extend(policy_errors(reg, agent_id, m))
        lv = a.get("list_verbs", {})
        if "models" not in lv or "worktrees" not in lv:
            errors.append(f"{agent_id}: list_verbs must declare models and worktrees")
    return errors


def plant_bin_dir():
    """The one install plant: every agent syncs down into the local
    plant directory under the user's home, the same plant form as the
    venue system's uv tool installs. No long per-tool paths are
    recorded anywhere; resolution starts here."""
    override = env_home.get("CODING_BIN_DIR")
    return Path(override) if override else Path.home() / ".local" / "bin"


def agent_bin(agent):
    """Single-source binary resolution, on the colab funnel's pattern:
    the plant first, then PATH, else a refusal naming the missing
    plant and the sync that restores it."""
    planted = plant_bin_dir() / agent["native_bin"]
    if planted.exists():
        return str(planted)
    found = shutil.which(agent["native_bin"])
    if found:
        return found
    raise Refusal(
        f"agent binary {agent['native_bin']} not planted at {planted} and "
        "not on PATH; run bin/coding sync --apply to sync it down at its "
        "registry pin")


def installed_version(agent, runner=subprocess.run):
    try:
        binary = agent_bin(agent)
    except Refusal:
        return None
    proc = runner([binary, "--version"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def sync_agents(reg, apply=False, runner=subprocess.run):
    """Sync every agent down at once, driven by the registry: verify
    each planted binary against its pin and install or repair exactly
    the missing or off-pin ones. Returns (agent_id, state) rows."""
    rows = []
    for agent_id, agent in reg["agents"].items():
        pin = agent["version"]["pin"]
        current = installed_version(agent, runner=runner)
        if current and pin in current:
            rows.append((agent_id, f"at pin {pin}"))
            continue
        command = agent["install"]["provisioning"]["command"]
        if not command:
            rows.append((agent_id, "refused: provisioning command not declared"))
            continue
        if not apply:
            rows.append((agent_id, f"would install at pin {pin}: {' '.join(command)}"))
            continue
        env = dict(env_home.mapping())
        if agent["install"]["provisioning"]["package_source"] == "npm":
            env["npm_config_prefix"] = str(plant_bin_dir().parent)
        proc = runner(command, env=env)
        if proc.returncode != 0:
            rows.append((agent_id, f"install failed rc={proc.returncode}"))
            continue
        after = installed_version(agent, runner=runner)
        rows.append((agent_id, f"installed at pin {pin}" if after and pin in after
                     else f"installed but version read does not show pin {pin}: {after}"))
    return rows


def policy_errors(reg, agent_id, row):
    """The registry's model policy, checked against every model row:
    labs in the allowed list only, excluded labs never, conditional
    labs declared but never resolved, and no premium tier."""
    policy = reg.get("model_policy")
    if policy is None:
        return [f"{agent_id}: registry carries no model_policy"]
    lab = row.get("lab")
    if not lab:
        return [f"{agent_id}: model row without a lab"]
    excluded = {e["lab"] for e in policy.get("excluded_labs", [])}
    conditional = {c["lab"] for c in policy.get("conditional_labs", [])}
    if lab in excluded:
        return [f"{agent_id}: model lab {lab} is excluded by policy"]
    if lab in conditional and row.get("resolved"):
        return [f"{agent_id}: model lab {lab} is conditional and may not stand resolved"]
    if lab not in policy.get("allowed_labs", []) and lab not in conditional:
        return [f"{agent_id}: model lab {lab} is not in the policy's allowed labs"]
    if row.get("tier") == "premium":
        return [f"{agent_id}: model row declares a premium tier"]
    return []


def get_agent(reg, agent_id):
    try:
        return reg["agents"][agent_id]
    except KeyError:
        raise Refusal(f"unknown agent: {agent_id}")


def resolve_model(agent, name_or_alias):
    """Resolve against declared rows only; list-verb reads extend the rows."""
    for row in agent.get("models", []):
        if name_or_alias in (row.get("name"), row.get("alias")):
            if not row.get("resolved"):
                raise Refusal(
                    f"model {name_or_alias} is declared unresolved for this agent; "
                    "it fires only after the agent's list-verb read resolves it")
            return row["name"]
    raise Refusal(f"model {name_or_alias} is not declared for this agent")


def build_argv(agent, mode, prompt, model=None, sandbox=None, bin_path=None):
    row = agent["modes"].get(mode)
    if row is None:
        raise Refusal(f"unknown mode: {mode}")
    if not row["supported"]:
        raise Refusal(f"mode {mode} is not supported for this agent")
    sb = sandbox or row["sandbox_default"]
    native_sb = SANDBOX_MAP.get(sb, sb) if agent["native_bin"] == "codex" else sb
    out = []
    for token in row["native_argv"]:
        if token == "{prompt}":
            out.append(prompt)
        elif token == "{model}":
            if not model:
                raise Refusal(f"mode {mode} requires a model")
            out.append(resolve_model(agent, model))
        elif token == "{sandbox}":
            out.append(native_sb)
        else:
            out.append(token)
    return [bin_path or agent["native_bin"]] + out


def check_capabilities(agent, placement, required, parallelism):
    """Price a brief's requirements against a placement's declared surface."""
    surface = agent["capabilities"].get(placement)
    if surface is None:
        raise Refusal(f"unknown placement: {placement}")
    available = set(surface["own_tools"]) | set(surface["system_tools"])
    missing = [c for c in required if c not in available]
    if missing:
        raise Refusal(
            f"placement {placement} lacks capabilities {missing}; "
            "re-route at assignment time")
    for cls, lanes in parallelism.items():
        bound = surface["concurrency"].get(cls)
        if bound is None:
            raise Refusal(f"placement {placement} declares no bound for {cls}")
        if lanes > bound:
            raise Refusal(
                f"{cls} parallelism {lanes} exceeds the {placement} bound "
                f"{bound}; re-route to a venue placement")
    return True


def list_models(agent, runner=subprocess.run):
    """Run the agent's native model list verb and normalize its rows.
    Cost rows exist only where the native catalog carries them;
    catalogs without cost return plan-included, no invented prices.
    """
    verb = agent["list_verbs"]["models"]
    argv = [agent_bin(agent)] + list(verb["argv"])
    proc = runner(argv, capture_output=True, text=True)
    if proc.returncode != 0:
        raise Refusal(f"model list verb failed: {' '.join(argv)}")
    rows = []
    if verb["format"] == "json":
        for entry in json.loads(proc.stdout).get("models", []):
            rows.append({"id": entry.get("slug"), "display_name": entry.get("display_name"),
                         "cost_class": "plan-included", "input_per_m": None,
                         "output_per_m": None})
    else:
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            model_id = line.split()[0]
            cost_class, inp, outp = "plan-included", None, None
            if verb["cost_fields"] and "/" in model_id and model_id.endswith("/free"):
                cost_class = "free"
            rows.append({"id": model_id, "display_name": line, "cost_class": cost_class,
                         "input_per_m": inp, "output_per_m": outp})
    return rows


def list_worktrees(agent, repo, runner=subprocess.run):
    """Native worktree list where the agent has one; git's list otherwise."""
    verb = agent["list_verbs"]["worktrees"]
    if verb["argv"]:
        argv = [agent_bin(agent)] + list(verb["argv"])
        proc = runner(argv, capture_output=True, text=True)
        if proc.returncode != 0:
            raise Refusal(f"worktree list verb failed: {' '.join(argv)}")
        return [ln for ln in proc.stdout.splitlines() if ln.strip()]
    proc = runner(["git", "-C", str(repo), "worktree", "list", "--porcelain"],
                  capture_output=True, text=True)
    if proc.returncode != 0:
        raise Refusal("git worktree list failed")
    return [ln.split(" ", 1)[1] for ln in proc.stdout.splitlines()
            if ln.startswith("worktree ")]
