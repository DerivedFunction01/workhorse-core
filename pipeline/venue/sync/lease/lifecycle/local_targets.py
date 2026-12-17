"""Local target resolution: which configured machine a
local shape, pin, or default names. Reads the untracked
lease config at run time — tracked code names no standing
target id. Split from local_venue along the resolution
seam; local_venue re-exports every name here."""

from pathlib import Path

from ..core import catalog, foundation

VENUE = "local"


def default_target(repo: Path):
    """(target id, target) of the fleet's primary local machine:
    the target the default local shape binds, else any shape's
    binding, else the venue's only target. The name is read from
    the untracked lease config at run time — tracked code names
    no standing target id. (None, None) when nothing resolves."""
    _shape, tid, target = shape_target(repo, VENUE)
    if target is not None:
        return tid, target
    try:
        shapes = catalog.catalog_shapes(repo, venue=VENUE).values()
    except ValueError:
        shapes = ()
    for shape in shapes:
        tid, target = resolve_target(repo, shape)
        if target is not None:
            return tid, target
    return resolve_target(repo)


def default_session(repo: Path) -> str:
    """The primary local machine's session name, derived from
    the untracked lease config (see default_target)."""
    _tid, target = default_target(repo)
    return (target or {}).get("session") or ""


def _is_target(obj) -> bool:
    return isinstance(obj, dict) and bool(obj.get("host")) and bool(obj.get("user"))


def local_targets(repo: Path) -> dict:
    """Every configured local target, by id: the venue_targets
    block's local entry as a single target (id "local") or as a
    map of target id -> target, one entry per machine."""
    cfg = foundation.load_config(repo)
    targets = cfg.get("venue_targets")
    block = targets.get(VENUE) if isinstance(targets, dict) else None
    if _is_target(block):
        return {VENUE: block}
    if isinstance(block, dict):
        return {tid: t for tid, t in block.items() if isinstance(tid, str) and tid and _is_target(t)}
    return {}


def venue_target(repo: Path, target_id: str | None = None) -> dict | None:
    """One local target by id; with no id, the venue's only
    target — None when several are configured and the caller
    named none (an ambiguous target is never guessed)."""
    targets = local_targets(repo)
    if target_id is not None:
        return targets.get(target_id)
    if len(targets) == 1:
        return next(iter(targets.values()))
    return targets.get(VENUE)


def resolve_target(repo: Path, shape: dict | None = None, target_id: str | None = None):
    """(target id, target) for a dispatch: an explicit id wins,
    then the shape's `target` binding, then the venue's only
    target. Either element is None when unresolved."""
    targets = local_targets(repo)
    tid = target_id or (shape.get("target") if isinstance(shape, dict) else None)
    if isinstance(tid, str) and tid in targets:
        return tid, targets[tid]
    if len(targets) == 1:
        only = next(iter(targets))
        return only, targets[only]
    if VENUE in targets:
        return VENUE, targets[VENUE]
    return None, None


def shape_target(repo: Path, shape_id: str):
    """(shape, target id, target) for one catalog shape id:
    the shape entry plus the target it binds."""
    try:
        shape = catalog.catalog_shapes(repo, venue=VENUE).get(shape_id)
    except ValueError:
        shape = None
    if shape is None:
        return None, None, None
    tid, target = resolve_target(repo, shape)
    return shape, tid, target
