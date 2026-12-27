#!/usr/bin/env python3
"""Price the .artifacts data routes for a job and choose per class.

For every class: generator classification, bytes, its driver where one
exists, and all three priced routes — (1) transfer the artifact itself,
(2) transfer the driver and regenerate, (3) regenerate from the network at
the source rate limit — with the chosen route and estimate recorded.
Transfer time uses a measured bytes/sec (default: the P0 baseline).
Network regeneration is priced only where a request count is derivable;
otherwise it is recorded as unpriced, never invented.

Return decisions are symmetric: a remotely produced artifact whose driver
is local is disposed of (record manifest + content identity only); genuine
source bytes and baselines are pulled back.

The class table below is the generic form. A deployment whose
data classes carry their own names extends or overrides it
through the untracked config (config/data-manifest-classes.json,
env override DATA_MANIFEST_CLASSES_CONFIG, seeded from the
tracked example beside it): class vocabulary is deployment
data, never tracked code.

Default exclusions (AGENTS contract): .venv, cache, caches, transient,
run-logs move only when explicitly named via --include.

The argument surface parses through the unified argv
contract (pipeline/platform/argv.py): --include is a
repeatable flag accumulating in order, --bps converts
after the parse (a non-number is a usage refusal,
exit 2), and an unknown or malformed token is a usage
refusal.
"""

import hashlib
import importlib.util as _ilu
import json
import os
import sys
from pathlib import Path
_env_spec = _ilu.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "env.py"))
env = _ilu.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

# The unified argv contract home, loaded by location
# through the paths spine.
_argv_spec = _ilu.spec_from_file_location(
    "pipeline_platform_argv", _paths.PLATFORM_ARGV)
platform_argv = _ilu.module_from_spec(_argv_spec)
_argv_spec.loader.exec_module(platform_argv)

DEFAULT_BPS = 2_418_283  # P0 baseline
RATE_RPS = 8.0

# class -> (generator, driver class or None, network requests or None, return mode)
CLASSES = {
    "metadata": ("root_fetch", None, None, "pull"),  # refetch is not identity-preserving: always transfer
    "catalog": ("derived", "metadata", 0, "dispose"),  # zero-network pipeline from a metadata snapshot
    "cohorts": ("derived", "metadata", None, "dispose"),
    "document_planning": ("plan", None, 0, "pull"),  # the portable artifact for acquisition: workers fetch disjoint shards
    "document_acquisition": ("source_bytes", "document_planning", None, "pull"),
    "cache": ("source_bytes", None, None, "pull"),
    "statements": ("derived", None, None, "pull"),  # tiny; transfer doubles as the comparison baseline
    "run-logs": ("leaf", None, 0, "none"),  # never an input
    "transient": ("disposable", None, 0, "none"),
    "caches": ("disposable", None, 0, "none"),
}
EXCLUDED_BY_DEFAULT = {"cache", "caches", "transient", "run-logs"}


def load_class_overrides() -> dict:
    """Deployment class rows from the untracked config:
    {name: [generator, driver, network requests, return
    mode]}. Absent config is the generic table alone; a
    malformed one is a refusal, never a silent half-merge."""
    path = env.get("DATA_MANIFEST_CLASSES_CONFIG")
    if path is None:
        candidate = _paths.DATA_MANIFEST_CLASSES
        if not candidate.is_file():
            return {}
        path = str(candidate)
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"data_manifest: class config unreadable: {path}: {exc}")
    overrides = {}
    for name, row in raw.items():
        if (not isinstance(row, list) or len(row) != 4
                or not isinstance(row[0], str)):
            raise SystemExit(
                f"data_manifest: class config row for {name!r} is not "
                "[generator, driver, network requests, return mode]")
        overrides[name] = (row[0], row[1], row[2], row[3])
    return overrides

DECLARATION = {
    "name": "data_manifest",
    "summary": "price the .artifacts data routes for a job "
               "and choose per class",
    "flags": {
        "artifacts": {"takes_value": True,
                      "help": "artifacts root (default: the registry "
                              "default_repo's local checkout "
                              "+ /.artifacts)"},
        "bps": {"takes_value": True, "default": DEFAULT_BPS,
                "help": "measured transfer rate, bytes/sec"},
        "include": {"takes_value": True, "repeatable": True,
                    "help": "explicitly include a "
                            "default-excluded class"},
        "out": {"takes_value": True,
                "help": "write the manifest to this path "
                        "as well as stdout"},
    },
}


def dir_bytes(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def listing_fingerprint(p: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p.rglob("*")):
        if f.is_file():
            h.update(f"{f.relative_to(p)}:{f.stat().st_size}\n".encode())
    return h.hexdigest()


def latest_snapshot(p: Path) -> Path | None:
    snaps = [d for d in p.rglob("*") if d.is_dir()] if p.exists() else []
    return max(snaps, key=lambda d: d.stat().st_mtime) if snaps else None


def main() -> int:
    try:
        parsed = platform_argv.parse(DECLARATION, sys.argv[1:])
    except platform_argv.UsageError as exc:
        print(str(exc), file=sys.stderr)
        print(platform_argv.help_text(DECLARATION),
              file=sys.stderr, end="")
        return platform_argv.USAGE_EXIT
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    flags = parsed["flags"]
    artifacts = flags["artifacts"]
    include = flags["include"]
    out = flags["out"]
    bps = flags["bps"]
    if isinstance(bps, str):
        # A given --bps converts (argparse's type=float);
        # the absent default rides as declared (the int
        # baseline), so the manifest's recorded rate keeps
        # its historical shape on both paths.
        try:
            bps = float(bps)
        except ValueError:
            print("data_manifest: --bps takes a number",
                  file=sys.stderr)
            return platform_argv.USAGE_EXIT

    if artifacts is None:
        # Repo-agnostic default: the local registry's default repo's
        # checkout. No repo is named here; with no registry entry the
        # caller must pass --artifacts explicitly.
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "repo_registry", Path(__file__).resolve().parent / "repo_registry.py")
        rr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rr)
        try:
            _, entry = rr.get_entry(rr.load_local_registry(_paths.REPO_RESOLVED))
            artifacts = str(Path(os.path.expanduser(entry["local_path"])) / ".artifacts")
        except ValueError as exc:
            print(f"data_manifest: --artifacts not given and no registry default ({exc})")
            return 2
    root = Path(artifacts)
    classes = {**CLASSES, **load_class_overrides()}
    entries = []
    present = {d.name: d for d in root.iterdir() if d.is_dir()} if root.exists() else {}
    sizes = {name: dir_bytes(d) for name, d in present.items()}

    for name, d in sorted(present.items()):
        generator, driver_name, net_requests, return_mode = classes.get(name, ("unknown", None, None, "pull"))
        excluded = name in EXCLUDED_BY_DEFAULT and name not in include
        routes: dict = {"transfer_self": {"seconds": round(sizes[name] / bps, 1), "bytes": sizes[name]}}
        driver = None
        if driver_name and driver_name in present:
            drv_path = latest_snapshot(present[driver_name]) or present[driver_name]
            drv_bytes = dir_bytes(drv_path)
            driver = {"class": driver_name, "path": str(drv_path), "bytes": drv_bytes, "listing_fingerprint": listing_fingerprint(drv_path)}
            routes["transfer_driver_regen"] = {"seconds": round(drv_bytes / bps, 1), "bytes": drv_bytes, "plus_remote_compute": "unpriced until P2 hybrid calibration"}
        if net_requests is not None:
            routes["network_regen"] = {"seconds": round(net_requests / RATE_RPS, 1) if net_requests else 0.0, "requests": net_requests, "identity_preserving": name != "metadata"}
        else:
            routes["network_regen"] = {"seconds": None, "requests": None, "note": "request count not derivable from local state; unpriced, not invented"}
        if excluded:
            chosen, reason = "excluded", "default exclusion (AGENTS contract); name it with --include to move it"
        elif generator == "derived" and net_requests == 0 and driver:
            chosen, reason = "transfer_driver_regen", "zero-network regeneration from the driver snapshot beats moving the class itself; content-addressed identity verifies the result"
        elif name == "metadata":
            chosen, reason = "transfer_self", "root fetch: a refetch is not identity-preserving (source data changes daily)"
        elif name in ("run-logs", "transient", "caches"):
            chosen, reason = "excluded", "leaf/disposable class: never an input to remote work"
        else:
            chosen, reason = "transfer_self", "smallest priced route among available options"
        entries.append({
            "class": name, "generator": generator, "bytes": sizes[name],
            "listing_fingerprint": listing_fingerprint(d),
            "driver": driver, "routes": routes, "chosen_route": chosen, "reason": reason,
            "return": return_mode,
        })

    manifest = {"artifacts_root": str(root), "bps": bps, "rate_rps": RATE_RPS, "classes": entries}
    text = json.dumps(manifest, indent=2)
    if out:
        Path(out).write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
