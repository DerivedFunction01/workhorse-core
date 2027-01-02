"""Coding-agent registry core: load, validate, translate, resolve.

The registry (config/agents.json) is the single source for every naming
fact about an agent. This module reads it, validates its shape, turns a
uniform mode invocation into the agent's native argv, resolves model
names against the agent's own list-verb output, and prices capability
and concurrency requirements against a placement's declared surface.
"""
import json
import subprocess
from pathlib import Path

LEG = Path(__file__).resolve().parent
REGISTRY_PATH = LEG / "config" / "agents.json"
MODES = ("plan", "ask", "code", "orchestrate", "brief")
PLACEMENTS = ("venue-sealed", "venue-direct", "here")
SANDBOX_MAP = {"read-only": "read-only", "writable": "workspace-write"}


class Refusal(Exception):
    """A named refusal state; the wrapper prints it and exits nonzero."""


def load_registry(path=REGISTRY_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate_registry(reg):
    """Return a list of shape errors; empty means the registry stands."""
    errors = []
    if reg.get("schema") != 1:
        errors.append("schema must be 1")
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
        lv = a.get("list_verbs", {})
        if "models" not in lv or "worktrees" not in lv:
            errors.append(f"{agent_id}: list_verbs must declare models and worktrees")
    return errors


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


def build_argv(agent, mode, prompt, model=None, sandbox=None):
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
    return [agent["native_bin"]] + out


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

    Cost rows exist only where the native catalog carries them; a price
    of 0 reads as the free class. Agents whose catalog carries no cost
    return cost_class plan-included with no invented prices.
    """
    verb = agent["list_verbs"]["models"]
    argv = [agent["native_bin"]] + list(verb["argv"])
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
        argv = [agent["native_bin"]] + list(verb["argv"])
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
