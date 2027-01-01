"""Session-side bundle fetch with a prerequisite pre-flight.
A gate wrap clones the on-session checkout and fetches a staged
bundle for lineage. The fetch fails — and the gate dies before
any verdict — when the clone lacks the bundle's prerequisite
"""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

_PREREQ_RE = re.compile(r"^([0-9a-f]{40}) ", re.MULTILINE)

# Measured fetch retry (venue-refresh Step 2): a fetch that
# does not land retries with backoff; the verdict stamps
# the attempt count and the bundle's bytes.
FETCH_BACKOFF_S = (5, 15)


def _run(argv, timeout):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def _fetch_with_retry(argv, timeout, sleep=time.sleep):
    """Run one fetch leg to its retry bound; returns
    (result, attempts). A raised transport error counts
    as a failed attempt, like a non-zero exit."""
    attempts = 0
    while True:
        attempts += 1
        try:
            result = _run(argv, timeout)
            if result.returncode == 0:
                return result, attempts
        except Exception:  # noqa: BLE001 — a dead leg retries on the same bound
            result = None
        if attempts >= tunables.value("bundle_fetch_attempts"):
            return result, attempts
        sleep(FETCH_BACKOFF_S[min(attempts - 1, len(FETCH_BACKOFF_S) - 1)])


def _present(clone, sha):
    return _run(["git", "-C", clone, "cat-file", "-e", sha + "^{commit}"], 60).returncode == 0


def _prerequisites(bundle_path):
    """The commits `git bundle verify` says the bundle requires.
    A root snapshot bundle requires none — the pre-flight is then
    vacuous and the fetch proceeds. On any verify failure the
    """
    try:
        r = _run(["git", "bundle", "verify", str(bundle_path)], 120)
    except Exception:
        return []
    if r.returncode != 0:
        return []
    out = r.stdout + r.stderr
    marker = "prerequisite commits:"
    if marker not in out:
        return []
    section = out.split(marker, 1)[1]
    return _PREREQ_RE.findall(section)


def fetch_bundle(clone, bundle_path, ref, base, origin_url, branch="main", log=None):
    """Fetch a bundle into a private clone, after its pre-flight.
    clone: the wrap's private clone path. bundle_path: the staged
    bundle. ref: the bundle ref to fetch. base: the declared delta
    """
    log = log or (lambda msg: None)
    attempts = 0
    bundle_bytes = Path(bundle_path).stat().st_size if Path(bundle_path).is_file() else None
    want = _prerequisites(bundle_path) or ([base] if base else [])
    missing = [sha for sha in want if not _present(clone, sha)]
    if missing:
        log(f"bundle prerequisite absent from clone: {missing} — fetching origin {branch}")
        if origin_url:
            healed, heal_attempts = _fetch_with_retry(
                ["git", "-C", clone, "fetch", origin_url, branch], 600
            )
            attempts += heal_attempts
            if healed is not None:
                log(healed.stderr[-1000:])
        missing = [sha for sha in want if not _present(clone, sha)]
        if missing:
            return 2, {
                "verdict": "prereq_absent",
                "missing": missing,
                "attempts": attempts,
                "bytes": bundle_bytes,
                "error": (
                    "bundle prerequisite absent: "
                    + ", ".join(missing)
                    + " — the bundle was built on lineage not in the session clone "
                    + "and on no reachable remote; re-bundle on origin lineage or "
                    + "as a root snapshot"
                ),
            }
        log("bundle prerequisite healed via origin fetch")
        verdict = "healed_via_origin"
    else:
        verdict = "ok"
    fetch, fetch_attempts = _fetch_with_retry(
        ["git", "-C", clone, "fetch", str(bundle_path), ref], 1200
    )
    attempts += fetch_attempts
    if fetch is not None:
        log(fetch.stderr[-2000:])
    if fetch is None or fetch.returncode != 0:
        return 2, {
            "verdict": "fetch_failed",
            "attempts": attempts,
            "bytes": bundle_bytes,
            "error": "bundle fetch failed",
        }
    return 0, {"verdict": verdict, "attempts": attempts, "bytes": bundle_bytes}
