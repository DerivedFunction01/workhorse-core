#!/usr/bin/env python3
"""Storage watch: free-space tripwire for the home filesystem
and /tmp.

Reads available space on both filesystems on a short cadence
and stays silent while space is healthy. When free space crosses
below a threshold it emits exactly one report for that crossing:
one at the low threshold, and one more if the episode deepens to
the critical threshold. Crossing state lives in this job's state
file (the vm-restart-detector's episode discipline): a continuing
low episode does not re-report, de-escalation is silent, and a
recovery back above the low threshold re-arms the episode so a
later drop reports again. The first run adopts the current levels
as the baseline, silently.

Warnings carry the diagnosis: on a crossing run only, a shallow
du over the known stores (the repo tree and the home caches by
default; a deployment names its own stores through the env
seam below) lists the top consumers, bounded by a hard
timeout; when the du cannot complete, the warning says so
instead of guessing.

Thresholds are byte counts on free space. The home filesystem
uses the owner's figures (low 50 GB, critical 45 GB — retuned
because the app has locked the owner out at ~42 GB free
twice, so both tiers now precede that cutoff; the earlier
25/10 GB tiers sat below it and could
never warn in time). Those figures are the compiled defaults:
the entry's config block (contract 09) carries the same tiers
as its live-tunable knobs, and at fire time the engine sets
STORAGE_WATCH_HOME_LOW_GB / STORAGE_WATCH_HOME_CRIT_GB to the
saved values — when either variable is present it governs
(that tier, in GB), and when it is absent the compiled
constant governs, byte-for-byte the behavior this script has
always had. /tmp is a
small tmpfs where gigabyte thresholds are meaningless, so it
carries megabyte thresholds of the same shape (low 128 MB,
critical 32 MB — a full /tmp fails fleet test runs outright).

Exit codes: 0 = checked (silent, or one crossing report);
3 = a filesystem could not be read at all — a distinct outcome
the entry declares, so a platform change is loud rather than
silently never firing.

Seams (env): STORAGE_WATCH_STATE_DIR, STORAGE_WATCH_HOME_PATH,
STORAGE_WATCH_TMP_PATH, STORAGE_WATCH_STORES (pathsep-separated,
replaces the derived store list), STORAGE_WATCH_DU_TIMEOUT_SECS,
STORAGE_WATCH_HOME_LOW_GB / STORAGE_WATCH_HOME_CRIT_GB (the home
tiers in GB, set by the engine from the entry's config block at
fire time; absent or unparseable → the compiled constants),
STORAGE_WATCH_FREE_BYTES (the free-space reading in bytes,
reported for every filesystem this run; absent or unparseable
→ the real disk_usage reading — the fixture form of the one
input the tiers are compared against).
Paths derive from this script's own location; nothing is
hardcoded to this machine.

Register leg: the per-owner holdings register in
the state dir (register.json) is re-measured every run — a
register that is not re-measured rots (a stale baseline
can stand while two rows grow past 20 GB between them, so
the growth rule can never fire). A row measured more than
1 GB above its recorded figure reports as an owning-thread
defect; measured rows are written back with their new figure
in the same run. A row that cannot be measured this run keeps
its recorded figure and stays silent.

Trash leg: the recoverable trash has no other
watcher — cleanup waves "deleted" through it for zero relief
while gigabytes accumulated awaiting expiry. While the home
filesystem is below its low tier, the leg purges the CONTENTS
of trash entries older than 7 days (each entry's files/
subtree; the entry shell and its .trashinfo metadata are
retained, so the trash stays restorable as a record) and
reports what it reclaimed. STORAGE_WATCH_TRASH_DIR names the
trash root; absent, the pipeline registry's watch target
(WATCH_TARGET_ID, contract 01) names the trash_subdir under
the per-user trash store, and with neither registered the
leg skips cleanly on that host.
"""

import glob as _glob
import importlib.util as _importlib_util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
_env_spec = _importlib_util.spec_from_file_location(
    "pipeline_scheduling_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = _importlib_util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

_here = os.path.dirname(os.path.abspath(__file__))
_paths_spec = _importlib_util.spec_from_file_location(
    "ops_paths",
    next(_p for _p in (os.path.join(os.path.dirname(_here), "paths.py"),
                       os.path.join(_here, "paths.py"))
         if os.path.isfile(_p)))
paths = _importlib_util.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(paths)

GB = 1024 ** 3
MB = 1024 ** 2

HOME_LOW = 50 * GB
HOME_CRIT = 45 * GB
TMP_LOW = 128 * MB
TMP_CRIT = 32 * MB

HOME_LOW_ENV = "STORAGE_WATCH_HOME_LOW_GB"
HOME_CRIT_ENV = "STORAGE_WATCH_HOME_CRIT_GB"
FREE_BYTES_ENV = "STORAGE_WATCH_FREE_BYTES"
TRASH_DIR_ENV = "STORAGE_WATCH_TRASH_DIR"

LEVEL_NAMES = {1: "LOW", 2: "CRITICAL"}

REGISTER_GROWTH_BYTES = 1 * GB
TRASH_PURGE_AGE_S = 7 * 24 * 3600


def home_tier_bytes(env_name: str, default: int) -> int:
    """One home tier: the environment's GB figure when the
    variable is present and parseable, else the compiled
    constant — an absent variable changes nothing."""
    raw = env.get(env_name)
    if raw is None or raw.strip() == "":
        return default
    try:
        gb = float(raw)
    except ValueError:
        return default
    if gb <= 0:
        return default
    return int(gb * GB)


def free_bytes(path: str) -> int:
    """One filesystem's free space: the environment's byte
    figure when the fixture variable is present and
    parseable, else the real disk_usage reading — an absent
    variable changes nothing, and a failed real reading
    raises exactly as disk_usage does."""
    raw = env.get(FREE_BYTES_ENV)
    if raw is not None and raw.strip() != "":
        try:
            nbytes = int(raw)
        except ValueError:
            nbytes = -1
        if nbytes >= 0:
            return nbytes
    return shutil.disk_usage(path).free


def gb_label(nbytes: int) -> str:
    """The threshold label for a home tier: whole GB renders
    as the compiled labels always have (``50 GB``), a
    fractional tier with one decimal."""
    if nbytes % GB == 0:
        return f"{nbytes // GB} GB"
    return f"{nbytes / GB:.1f} GB"


def level_for(free: int, low: int, crit: int) -> int:
    """0 healthy, 1 below low, 2 below critical."""
    if free < crit:
        return 2
    if free < low:
        return 1
    return 0


def fmt_bytes(n: int) -> str:
    if n >= GB:
        return f"{n / GB:.1f} GB"
    if n >= MB:
        return f"{n / MB:.0f} MB"
    return f"{n / 1024:.0f} KB"


def default_stores(repo_root: str) -> list[str]:
    """The generic defaults: this repo's own tree and the home
    caches. A deployment's other stores are its own layout —
    they arrive through the STORAGE_WATCH_STORES seam, never
    as literals here."""
    home = os.path.expanduser("~")
    return [
        repo_root,
        os.path.join(home, ".cache"),
        os.path.join(home, ".local", "share", "uv"),
    ]


def top_stores(stores: list[str], timeout: int, limit: int = 8) -> list[str]:
    existing = [s for s in stores if os.path.isdir(s)]
    if not existing:
        return ["  top stores: none of the known stores exist"]
    try:
        out = subprocess.run(
            ["du", "-s", "-B1", *existing],
            capture_output=True, text=True, timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ["  top stores: unavailable (du did not complete)"]
    rows = []
    for line in out.stdout.splitlines():
        size, _, path = line.partition("\t")
        if size.strip().isdigit():
            rows.append((int(size), path))
    rows.sort(reverse=True)
    if not rows:
        return ["  top stores: unavailable (du reported nothing)"]
    return [
        f"  {path} — {fmt_bytes(size)}" for size, path in rows[:limit]
    ]


def resolve_row_paths(row_path: str, repo_root: str) -> list[str]:
    """A register row's measure targets: ~ expands, a glob
    row expands to its files, a bare relative path resolves
    against the repo root, then against the venue subtree
    the register's relative rows were written from."""
    expanded = os.path.expanduser(row_path)
    if any(ch in expanded for ch in "*?["):
        parent = os.path.dirname(expanded)
        if not os.path.isabs(parent):
            parent = os.path.join(repo_root, parent)
        pattern = os.path.join(parent, os.path.basename(expanded))
        found: set[str] = set()
        for variant in {pattern, pattern.replace("(.gz)", ".gz"), pattern.replace("(.gz)", "")}:
            found.update(p for p in _glob.glob(variant) if os.path.isfile(p))
        return sorted(found)
    if os.path.isabs(expanded):
        return [expanded] if os.path.exists(expanded) else []
    for base in (repo_root, os.path.join(repo_root, "pipeline", "venue")):
        candidate = os.path.join(base, expanded)
        if os.path.exists(candidate):
            return [candidate]
    return []


def measure_paths(paths: list[str], timeout: int) -> dict[str, int]:
    """du -s over every target in one call; a timeout or a
    failed run measures nothing (the caller keeps the
    recorded figures — suppression never rides a failed
    read)."""
    if not paths:
        return {}
    try:
        out = subprocess.run(
            ["du", "-s", "-B1", *paths],
            capture_output=True, text=True, timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return {}
    sizes: dict[str, int] = {}
    for line in out.stdout.splitlines():
        size, _, path = line.partition("\t")
        if size.strip().isdigit():
            sizes[path] = int(size)
    return sizes


def register_pass(state_dir: str, repo_root: str, timeout: int) -> list[str]:
    """Re-measure the holdings register; report any row
    grown more than the growth bound above its recorded
    figure as an owning-thread defect, and write the new
    figures back in the same run."""
    register_file = os.path.join(state_dir, "register.json")
    try:
        with open(register_file) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    rows = data.get("rows") or []
    targets: dict[int, list[str]] = {}
    all_paths: list[str] = []
    for idx, row in enumerate(rows):
        found = resolve_row_paths(str(row.get("path", "")), repo_root)
        if found:
            targets[idx] = found
            all_paths.extend(found)
    sizes = measure_paths(sorted(set(all_paths)), timeout)
    if not sizes:
        return []
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines: list[str] = []
    changed = False
    for idx, found in targets.items():
        if not all(p in sizes for p in found):
            continue
        measured = sum(sizes[p] for p in found)
        row = rows[idx]
        recorded = row.get("bytes_gb")
        if isinstance(recorded, (int, float)) and measured - int(recorded * GB) > REGISTER_GROWTH_BYTES:
            lines.append(
                f"STORAGE REGISTER GROWTH: {row.get('path')} grew "
                f"{fmt_bytes(measured - int(recorded * GB))} since its last measure "
                f"({recorded} GB -> {measured / GB:.2f} GB) — owning-thread defect: "
                f"{row.get('owner', 'unnamed owner')}"
            )
        row["bytes_gb"] = round(measured / GB, 2)
        row["measured_at"] = now_iso
        changed = True
    if changed:
        data["measured_at"] = now_iso
        paths.staged_write(
            register_file, (json.dumps(data, indent=4) + "\n").encode("utf-8"))
    return lines


def trash_purge(trash_dir: str, now: datetime) -> tuple[int, int]:
    """Purge the contents of trash entries older than the
    purge age: the entry's files/ subtree is emptied, the
    entry shell and its .trashinfo are retained. Returns
    (entries purged, bytes reclaimed); an entry already
    empty is not counted, so a continuing episode does not
    re-report."""
    if not os.path.isdir(trash_dir):
        return (0, 0)
    purged = 0
    reclaimed = 0
    for name in sorted(os.listdir(trash_dir)):
        entry = os.path.join(trash_dir, name)
        if not os.path.isdir(entry):
            continue
        try:
            stamp = datetime.strptime(name[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            stamp = datetime.fromtimestamp(os.path.getmtime(entry), tz=timezone.utc)
        if (now - stamp).total_seconds() <= TRASH_PURGE_AGE_S:
            continue
        files_dir = os.path.join(entry, "files")
        if not os.path.isdir(files_dir):
            continue
        size = 0
        held = False
        for root, _dirs, files in os.walk(files_dir):
            for fname in files:
                held = True
                try:
                    size += os.path.getsize(os.path.join(root, fname))
                except OSError:
                    pass
        if not held:
            continue
        for child in os.listdir(files_dir):
            child_path = os.path.join(files_dir, child)
            try:
                if os.path.isdir(child_path) and not os.path.islink(child_path):
                    shutil.rmtree(child_path)
                else:
                    os.unlink(child_path)
            except OSError:
                continue
        purged += 1
        reclaimed += size
    return (purged, reclaimed)


def _load_bindings(pipeline_root: str):
    """The registry bindings module, loaded by path — the
    standing by-path load form: bindings.py is import-free
    by design, so no package import (and no sys.path
    insertion) is needed to read it."""
    spec = _importlib_util.spec_from_file_location(
        "pipeline_registry_bindings",
        os.path.join(pipeline_root, "registry", "bindings.py"))
    module = _importlib_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _WatchTargetView:
    """The one registry surface watch_target_for reads:
    the watch_targets rows of the live store, or none
    when the store does not stand or does not parse."""

    def __init__(self, rows):
        self._rows = rows

    def watch_targets(self):
        return self._rows


def _registered_watch_target(target_id: str, repo_root: str):
    """The watch-target row an id names in the pipeline
    registry's live store, read directly under the
    registry's fail-closed discipline: the store path is
    the PIPELINE_REGISTRY_STORE override when set (a
    relative value anchors at the registry package),
    else <pipeline_root>/registry/var/registry.json,
    the pipeline root derived from repo_root. A missing
    or malformed store, a watch_targets section of the
    wrong type (store._clean treats it as empty), or an
    unregistered id resolves to None."""
    try:
        pipeline_root = os.path.dirname(repo_root)
        store_path = env.get("PIPELINE_REGISTRY_STORE")
        if store_path:
            if not os.path.isabs(store_path):
                store_path = os.path.join(
                    pipeline_root, "registry", store_path)
        else:
            store_path = os.path.join(
                pipeline_root, "registry", "var", "registry.json")
        with open(store_path, encoding="utf-8") as fh:
            data = json.load(fh)
        rows = data.get("watch_targets") \
            if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return None
        bindings = _load_bindings(pipeline_root)
        return bindings.watch_target_for(
            _WatchTargetView(rows), target_id)
    except Exception:  # noqa: BLE001 - any load failure skips
        return None


def _registered_trash_dir(repo_root: str) -> str | None:
    """The trash root from the pipeline registry's
    watch_targets section (contract 01): the watch target
    named by WATCH_TARGET_ID carries the deployment's
    trash_subdir under the per-user trash store. An unset
    id, an absent registry, or a target with no trash_subdir
    resolves to None — the trash leg skips cleanly on that
    host; tracked code carries no default trash subdir."""
    target_id = env.get("WATCH_TARGET_ID") or ""
    if not target_id:
        return None
    row = _registered_watch_target(target_id, repo_root)
    if row is None:
        return None
    subdir = row.get("trash_subdir") or None
    if subdir is None:
        return None
    return os.path.join(os.path.expanduser("~"), ".local",
                        "share", "Trash", subdir)


def main() -> int:
    repo_root = paths.REPO_ROOT
    state_dir = env.get(
        "STORAGE_WATCH_STATE_DIR",
        os.path.join(repo_root, "state", "storage-watch"),
    )
    state_file = os.path.join(state_dir, "levels.json")
    home_path = env.get("STORAGE_WATCH_HOME_PATH", os.path.expanduser("~"))
    tmp_path = env.get("STORAGE_WATCH_TMP_PATH", "/tmp")

    home_low = home_tier_bytes(HOME_LOW_ENV, HOME_LOW)
    home_crit = home_tier_bytes(HOME_CRIT_ENV, HOME_CRIT)
    filesystems = [
        ("home", home_path, home_low, home_crit,
         gb_label(home_low), gb_label(home_crit)),
        ("/tmp", tmp_path, TMP_LOW, TMP_CRIT, "128 MB", "32 MB"),
    ]
    current: dict[str, int] = {}
    frees: dict[str, int] = {}
    for name, path, low, crit, _low_label, _crit_label in filesystems:
        try:
            frees[name] = free_bytes(path)
        except OSError as exc:
            print(f"storage-watch: cannot read free space for {name} ({path}): {exc}")
            return 3
        current[name] = level_for(frees[name], low, crit)

    recorded: dict[str, int] | None = None
    try:
        with open(state_file) as fh:
            data = json.load(fh)
        recorded = {name: int(data.get(name, 0)) for name, *_ in filesystems}
    except (OSError, ValueError):
        recorded = None

    os.makedirs(state_dir, exist_ok=True)
    paths.staged_write(
        state_file, (json.dumps(current) + "\n").encode("utf-8"))

    du_timeout = int(env.get("STORAGE_WATCH_DU_TIMEOUT_SECS", "90"))
    for line in register_pass(state_dir, repo_root, du_timeout):
        print(line)
    if current["home"] >= 1:
        trash_dir = env.get(TRASH_DIR_ENV) \
            or _registered_trash_dir(repo_root)
        if trash_dir is not None:
            purged, reclaimed = trash_purge(
                trash_dir, datetime.now(timezone.utc))
            if purged:
                print(
                    f"STORAGE TRASH PURGE: purged the contents of {purged} "
                    f"trash entries older than 7 days ({fmt_bytes(reclaimed)} "
                    f"reclaimed) — entry metadata retained"
                )

    if recorded is None:
        return 0  # baseline adoption is silent (detector discipline)

    crossed = [
        (name, low_label, crit_label)
        for name, _path, _low, _crit, low_label, crit_label in filesystems
        if current[name] > recorded[name]
    ]
    if not crossed:
        return 0

    stores_env = env.get("STORAGE_WATCH_STORES")
    if stores_env is not None:
        stores = [s for s in stores_env.split(os.pathsep) if s]
    else:
        stores = default_stores(repo_root)

    for name, low_label, crit_label in crossed:
        level = current[name]
        threshold = crit_label if level == 2 else low_label
        print(
            f"STORAGE {LEVEL_NAMES[level]}: {name} filesystem free "
            f"{fmt_bytes(frees[name])} — below the {threshold} "
            f"{LEVEL_NAMES[level].lower()} threshold"
        )
    print("top consuming stores (du, shallow):")
    for line in top_stores(stores, du_timeout):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
