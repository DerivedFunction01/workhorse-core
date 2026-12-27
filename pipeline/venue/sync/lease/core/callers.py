import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from . import foundation

# --- Caller attribution -------------------------------------------------------
# Local why: caller (which thread) is never a substitute for actor
# (which channel acted); machinery callers are constants so a
# missing local registry never breaks the panel or the duties.
# Mechanics: docs/lease-workflow.md.

CALLER_ENV = "VENUE_CALLER"
MACHINERY_CALLERS = (foundation.PANEL_ACTOR, foundation.GATE_DEFAULT_INFRA_ACTOR, "test", "lease")
_CALLER_PART = re.compile(r"[a-z0-9][a-z0-9-]*\Z")


def callers_path(repo: Path) -> Path:
    return repo / "config" / "callers.json"


def caller_registry(repo: Path) -> set:
    """The valid caller bases: the machinery constants plus the
    local registry's thread callers. A missing or malformed local
    file yields the machinery set alone — fail-closed for thread
    claims, never a crash."""
    names = set(MACHINERY_CALLERS)
    raw = foundation.load_json(callers_path(repo), {})
    listed = raw.get("callers") if isinstance(raw, dict) else None
    if isinstance(listed, list):
        for name in listed:
            if isinstance(name, str) and _CALLER_PART.fullmatch(name):
                names.add(name)
    return names


def validate_caller(repo: Path, raw) -> str | None:
    """Validate one raw claim: the normalized caller (base, with
    its lane suffix when carried) or None — for an absent claim,
    an unregistered base, or a malformed shape alike. Callers that
    must distinguish "no claim" from "bad claim" use
    caller_claim_error."""
    if not isinstance(raw, str) or not raw or raw != raw.strip():
        return None
    base, sep, suffix = raw.partition(":")
    if not _CALLER_PART.fullmatch(base):
        return None
    if sep and not _CALLER_PART.fullmatch(suffix):
        return None
    if base not in caller_registry(repo):
        return None
    return f"{base}:{suffix}" if sep else base


def active_caller_registry(repo: Path) -> set:
    """The registered callers marked active in the local
    registry's "active" list. Active is the owner's standing
    marking: a caller with a potential use for
    Colab even when no session is currently up — while marked
    active its work is detached-only, and the sync gate refuses
    its synchronous attaches outright (syncclaims.sync_rights).
    Markings naming unregistered callers are ignored; a missing
    or malformed list marks nobody."""
    names = set()
    raw = foundation.load_json(callers_path(repo), {})
    listed = raw.get("active") if isinstance(raw, dict) else None
    if isinstance(listed, list):
        registered = caller_registry(repo)
        for name in listed:
            if isinstance(name, str) and name in registered:
                names.add(name)
    return names


def is_active_caller(repo: Path, raw) -> bool:
    """Whether a presented caller claim belongs to an
    active-marked caller: the claim must validate, and its
    base must be marked — a lane suffix inherits its base's
    marking."""
    validated = validate_caller(repo, raw)
    if validated is None:
        return False
    return validated.partition(":")[0] in active_caller_registry(repo)


def caller_programmes(repo: Path) -> dict:
    """The registry's optional per-caller program declarations:
    the local registry's "programmes" object maps a registered
    caller base to the program its runs are reported under
    (the transport adoption report's rows). The fold lives here
    as data, never in a consumer's code. Declarations naming
    unregistered callers are ignored, a program value must
    carry the caller-name shape, and a missing or malformed
    object declares nothing."""
    out = {}
    raw = foundation.load_json(callers_path(repo), {})
    declared = raw.get("programmes") if isinstance(raw, dict) else None
    if isinstance(declared, dict):
        registered = caller_registry(repo)
        for name, programme in declared.items():
            if (isinstance(name, str) and name in registered
                    and isinstance(programme, str)
                    and _CALLER_PART.fullmatch(programme)):
                out[name] = programme
    return out


def programme_for(repo: Path, raw) -> str | None:
    """The program a caller claim's runs are reported under,
    or None when the registry declares none for its base: the
    claim is taken at its base (a lane suffix inherits its
    base's declaration, as with the active marking), and an
    absent or malformed claim declares nothing."""
    if not isinstance(raw, str) or not raw:
        return None
    return caller_programmes(repo).get(raw.partition(":")[0])


def resolve_caller(repo: Path, flag: str | None = None, env: str | None = None) -> str | None:
    """The seam's caller claim, resolved: the flag when one was
    presented, else the env value, validated. None when no claim
    was presented or the presented claim is invalid."""
    raw = flag if flag is not None else env
    return validate_caller(repo, raw)


def caller_claim_error(repo: Path, flag: str | None = None, env: str | None = None) -> str | None:
    """Why the presented claim failed, or None: no claim presented,
    or the claim validated. The wrapper seams refuse on a presented
    but invalid claim (an unregistered caller is refused at claim
    time) while an absent claim simply leaves the call
    unattributed."""
    raw = flag if flag is not None else env
    if raw is None:
        return None
    if validate_caller(repo, raw) is not None:
        return None
    return f"unregistered caller {raw!r} (registry: config/callers.json; machinery callers always valid)"


def register_caller(repo: Path, caller, programme=None) -> dict:
    """Register one thread caller in the local registry — the
    self-serve route's write verb (owner ruling, 2026-12-27):
    any thread registers its own caller through the venue
    route; registration is machinery, never a seat-held gate
    or a wait. The caller base must carry the caller-name
    shape (a lane suffix is a claim form, not a registration);
    the programme defaults to the caller itself. Idempotent:
    an already-registered caller reports its standing entry,
    and its programme moves only when a different one is
    named. The write preserves every other registry key and
    lands atomically (a sibling staging file, renamed over).
    A machinery caller needs no registration and writes
    nothing."""
    if not isinstance(caller, str) or not _CALLER_PART.fullmatch(caller or ""):
        raise ValueError(
            f"caller {caller!r} does not carry the caller-name shape ([a-z0-9][a-z0-9-]*)"
        )
    if programme is None:
        programme = caller
    if not isinstance(programme, str) or not _CALLER_PART.fullmatch(programme or ""):
        raise ValueError(
            f"programme {programme!r} does not carry the caller-name shape ([a-z0-9][a-z0-9-]*)"
        )
    if caller in MACHINERY_CALLERS:
        return {"action": "caller-registered", "caller": caller,
                "programme": programme_for(repo, caller), "already": True,
                "machinery": True}
    path = callers_path(repo)
    raw = foundation.load_json(path, {})
    if not isinstance(raw, dict):
        raw = {}
    listed = raw.get("callers")
    if not isinstance(listed, list):
        listed = []
    declared = raw.get("programmes")
    if not isinstance(declared, dict):
        declared = {}
    already = caller in listed and declared.get(caller) == programme
    if caller not in listed:
        listed = [*listed, caller]
    raw = {**raw, "callers": listed,
           "programmes": {**declared, caller: programme}}
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_name(path.name + ".staging")
    staging.write_text(json.dumps(raw, indent=2) + "\n")
    staging.replace(path)
    return {"action": "caller-registered", "caller": caller,
            "programme": programme, "already": already}


def caller_claims_path(repo: Path) -> Path:
    return foundation.var_dir(repo) / "caller-claims.jsonl"


def append_caller_claim(repo: Path, session: str, caller: str | None, seam: str) -> bool:
    """Journal one attach claim (the colab-sh seam writes these):
    who attached to which session, when, through which wrapper.
    The claims are the attribution evidence for sessions that live
    outside lease records. Best-effort like every journal here."""
    try:
        p = caller_claims_path(repo)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a") as fh:
            fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(), "session": session, "caller": caller, "seam": seam}) + "\n")
        return True
    except OSError:
        return False


def load_caller_claims(repo: Path) -> dict:
    """The latest attributed claim per session: {session: {"caller",
    "ts"}}. Claims with no caller are attach evidence only and do
    not attribute."""
    out: dict = {}
    try:
        lines = caller_claims_path(repo).read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            claim = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(claim, dict) and claim.get("session") and claim.get("caller"):
            out[claim["session"]] = {"caller": claim["caller"], "ts": claim.get("ts")}
    return out
