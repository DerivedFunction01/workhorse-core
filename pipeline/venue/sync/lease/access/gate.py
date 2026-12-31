import json
import sys
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ..core import foundation, catalog
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
def shape_class(shape: dict) -> str:
    """A catalog entry's shape class: "gpu" / "tpu" for accelerator
    shapes (an accelerator is its own class even with high_mem),
    else "high_ram" for a high-memory CPU shape, else "standard"."""
    if shape.get("gpu"):
        return "gpu"
    if shape.get("tpu"):
        return "tpu"
    return "high_ram" if shape.get("high_mem") else "standard"


def session_gate_policy(repo: Path) -> dict:
    """The effective session_gate policy: config/lease.json's block
    over the built-in defaults. The defaults enforce — an absent or
    partial block never opens access."""
    raw = foundation.load_config(repo).get("session_gate")
    if not isinstance(raw, dict):
        raw = {}

    def str_list(key, default):
        value = raw.get(key)
        if isinstance(value, list) and value and all(isinstance(v, str) and v for v in value):
            return list(value)
        return list(default)

    infra = raw.get("infra_actor")
    return {
        "enabled": bool(raw.get("enabled", True)),
        "agent_classes": str_list("agent_classes", foundation.GATE_DEFAULT_AGENT_CLASSES),
        "standard_work_classes": str_list("standard_work_classes", ()),
        "bypass_actors": str_list("bypass_actors", foundation.GATE_DEFAULT_BYPASS_ACTORS),
        "infra_actor": infra if isinstance(infra, str) and infra else foundation.GATE_DEFAULT_INFRA_ACTOR,
    }


def work_allowed(policy: dict, work_class: str | None, cls: str) -> bool:
    """Whether the work-type allowance admits this shape:
    the standard class only, for a declared work class the
    policy names (thread-bound / light compute — work that
    """
    if cls != "standard":
        return False
    if not isinstance(work_class, str) or not work_class:
        return False
    return work_class in policy.get("standard_work_classes", [])


def gate_journal_path(repo: Path) -> Path:
    return foundation.var_dir(repo) / "session-gate-journal.jsonl"


def append_gate_journal(repo: Path, event: dict) -> bool:
    """Append one gate event (a refusal, a bypass or infra
    admission, a shape mismatch) to var/session-gate-journal.jsonl.
    Best-effort like the grant ledger — a failed journal write
    """
    try:
        p = gate_journal_path(repo)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a") as fh:
            fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(), **event}) + "\n")
        return True
    except OSError:
        return False


def check_session_admission(repo: Path, shape_id: str, via: str | None = None, shape: dict | None = None, caller: str | None = None, standing: bool = False, work_class: str | None = None) -> dict:
    """Admission verdict for creating a session of `shape_id`
    (pure: no journaling, no colab calls). The verdict names the
    shape, its class, the actor evidence, and the basis:
    """
    if shape is None:
        shape = catalog.catalog_shapes(repo).get(shape_id) or {}
    policy = session_gate_policy(repo)
    cls = shape_class(shape)
    env = env_home.get(foundation.ACTOR_ENV_CLAIM) or None
    verdict = {"allowed": False, "shape": shape_id, "shape_class": cls, "via": via, "env_actor": env, "bypass": False, "caller": caller, "work_class": work_class}
    if not policy["enabled"]:
        return {**verdict, "allowed": True, "basis": "disabled"}
    if cls in policy["agent_classes"]:
        return {**verdict, "allowed": True, "basis": "agent-allowed"}
    if work_allowed(policy, work_class, cls):
        return {**verdict, "allowed": True, "basis": "work-allowed"}
    if env is not None and env in policy["bypass_actors"] and (env != foundation.PANEL_ACTOR or via == foundation.PANEL_ACTOR):
        return {**verdict, "allowed": True, "basis": "bypass", "bypass": True}
    if via is not None and via == policy["infra_actor"] and standing:
        return {**verdict, "allowed": True, "basis": "infra"}
    return {**verdict, "basis": "refused", "action": "shape-refused", "actor": via or env or "agent", "agent_classes": policy["agent_classes"]}


def enforce_session_admission(repo: Path, shape_id: str, via: str | None = None, shape: dict | None = None, seam: str = "acquire", caller: str | None = None, creation: bool = True, duty: bool = False, standing: bool = False, work_class: str | None = None) -> dict | None:
    """check_session_admission plus journaling, for the creation
    seams: a refusal returns the verdict (action shape-refused) for
    the caller to surface; an admission returns None, journaling
    """
    verdict = check_session_admission(repo, shape_id, via=via, shape=shape, caller=caller, standing=standing, work_class=work_class)
    if not verdict["allowed"]:
        append_gate_journal(repo, {"kind": "shape-refused", "seam": seam, "shape": shape_id, "shape_class": verdict["shape_class"], "via": via, "env_actor": verdict["env_actor"], "caller": caller, "agent_classes": verdict.get("agent_classes")})
        return verdict
    if verdict["basis"] in ("bypass", "infra"):
        append_gate_journal(repo, {"kind": f"shape-{verdict['basis']}", "seam": seam, "shape": shape_id, "shape_class": verdict["shape_class"], "via": via, "env_actor": verdict["env_actor"], "caller": caller})
        return None
    if creation and not duty and verdict["basis"] in ("agent-allowed", "work-allowed") and not _actor_privileged(repo, via, verdict, standing=standing):
        append_gate_journal(repo, {"kind": "caller-start-refused", "seam": seam, "shape": shape_id, "shape_class": verdict["shape_class"], "via": via, "env_actor": verdict["env_actor"], "caller": caller})
        return {**verdict, "allowed": False, "basis": "agent-creation-denied", "action": "caller-start-refused", "actor": via or verdict["env_actor"] or "agent"}
    return None


def _actor_privileged(repo: Path, via: str | None, verdict: dict, standing: bool = False) -> bool:
    """Whether the presenting actor carries creation authority
    independent of the shape class. The shape verdict's basis
    cannot answer this: an agent-allowed shape admits on basis
    """
    policy = session_gate_policy(repo)
    env = verdict.get("env_actor")
    if env is not None and env in policy.get("bypass_actors", []) and (env != foundation.PANEL_ACTOR or via == foundation.PANEL_ACTOR):
        return True
    return via is not None and via == policy.get("infra_actor") and standing


def renewal_admission(repo: Path, shape_id: str | None, shape: dict, work_class: str | None = None) -> dict:
    """Admission for a renewal re-creation: no actor bypass applies
    (a renewal is the system's continuation of an existing window,
    never a panel or probe act) and standing records never reach
    """
    policy = session_gate_policy(repo)
    cls = shape_class(shape)
    allowed = (
        not policy["enabled"]
        or cls in policy["agent_classes"]
        or work_allowed(policy, work_class, cls)
    )
    return {"allowed": allowed, "shape": shape_id, "shape_class": cls, "agent_classes": policy["agent_classes"], "work_class": work_class}
