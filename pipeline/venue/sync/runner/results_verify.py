#!/usr/bin/env python3
"""The collector side of the results-branch form: settle
verifies the venue-side push from origin instead of
downloading through the retired colab channel.
Verification reads the branch tip in a per-run scratch
"""

import hashlib
import sys
import json
import os
import shutil
import subprocess
from pathlib import Path

from .foundation import REPO, colab, now
from .records import mark_terminal, save_collector_evidence, save_record
from .results_form import denylist_leg_binds, payload_denylist_error
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
def _denylist_leg_binds(stamp) -> bool:
    """Whether the payload denylist leg binds this run
    (results_form.denylist_leg_binds, the one home for
    the test, read against this checkout)."""
    return denylist_leg_binds(stamp, REPO)


# The origin reads' git ssh wiring, carried explicitly
# (the fire leg's cure, settle side): verification reads
# origin from whatever process runs the settle — the
_KEY_HOME_ENV = "VENUE_GIT_KEY_HOME"
_KEY_FILE = env_home.get("VENUE_GIT_KEY_FILE", "id_machine")
_HOSTS_FILE = env_home.get("VENUE_GIT_HOSTS_FILE", "known_hosts_machine")


def _ssh_form(url) -> bool:
    """A remote git reaches by ssh: an ssh:// URL or the
    scp form (user@host:path). A local path and an https
    URL are not — they need no ssh wiring."""
    return isinstance(url, str) and (url.startswith("ssh://") or ("@" in url and ":" in url))


def _effective_url(url) -> str:
    """The URL git will actually reach, after the
    url.<base>.insteadof rewrites in its config: git
    rewrites before it chooses a transport, so the
    """
    if not isinstance(url, str) or not url:
        return url
    try:
        probe = subprocess.run(
            ["git", "config", "--get-regexp", r"^url\..*\.insteadof$"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return url
    best = None
    for line in (probe.stdout or "").splitlines():
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        key, prefix = parts
        if not key.startswith("url.") or not key.endswith(".insteadof"):
            continue
        base = key[len("url.") : -len(".insteadof")]
        if url.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, base)
    if best is None:
        return url
    prefix, base = best
    return base + url[len(prefix) :]


def _git_env(url) -> "tuple[dict | None, str | None]":
    """The environment the verification's git calls ride
    for a read of url: (env, None) with GIT_SSH_COMMAND
    set for an ssh-form remote whose wiring stands;
    """
    if not _ssh_form(url) and not _ssh_form(_effective_url(url)):
        return None, None
    named = env_home.get(_KEY_HOME_ENV)
    home = Path(named) if named else Path.home() / "workspace" / ".keys"
    key = home / _KEY_FILE
    hosts = home / _HOSTS_FILE
    for needed in (key, hosts):
        if not needed.is_file():
            return None, f"the origin verification's git ssh wiring does not stand: {needed} is absent from the machine's key home — origin could not be read, so the collection holds rather than verdict the push"
    env = dict(env_home.mapping())
    env["GIT_SSH_COMMAND"] = f"ssh -i {key} -o IdentitiesOnly=yes -o UserKnownHostsFile={hosts} -o StrictHostKeyChecking=yes"
    return env, None


def _git(args, timeout=600, env=None) -> "tuple[int, str, str]":
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", f"{type(exc).__name__}: {exc}"
    return r.returncode, r.stdout or "", r.stderr or ""


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_results(rec, declared) -> dict:
    """Verify a branch-stamped run's results from origin.
    Returns {"outcome": "verified", "commit", "files"} —
    files being the record's pulled entries (route
    """
    stamp = rec.get("results") or {}
    branch = stamp.get("branch")
    url = stamp.get("clone_url")
    run_id = rec["run_id"]
    env, wiring_err = _git_env(url)
    if wiring_err is not None:
        return {"outcome": "unverifiable", "error": wiring_err}
    rc, out, err = _git(["ls-remote", url, f"refs/heads/{branch}"], timeout=120, env=env)
    if rc != 0:
        return {"outcome": "unverifiable", "error": f"ls-remote of results branch {branch!r} failed: {err.strip()[-200:]}"}
    if not out.strip():
        return {"outcome": "push-failed", "error": f"the results branch {branch!r} does not stand on origin — the push never landed"}
    tip = out.split()[0]
    scratch = REPO / "var" / f"results-verify-{run_id}"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True, exist_ok=True)
    try:
        for args in (
            ["init", "-q", str(scratch)],
            ["-C", str(scratch), "remote", "add", "origin", url],
            ["-C", str(scratch), "config", "remote.origin.promisor", "true"],
            ["-C", str(scratch), "config", "remote.origin.partialclonefilter", "blob:none"],
        ):
            rc, _out, err = _git(args, env=env)
            if rc != 0:
                return {"outcome": "unverifiable", "error": f"verification setup failed at git {args[1]}: {err.strip()[-200:]}"}
        rc, _out, err = _git(["-C", str(scratch), "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", branch], env=env)
        if rc != 0:
            rc, _out, err = _git(["-C", str(scratch), "fetch", "-q", "--depth", "1", "origin", branch], env=env)
        if rc != 0:
            return {"outcome": "unverifiable", "error": f"fetch of results branch {branch!r} failed: {err.strip()[-200:]}"}
        rc, _out, err = _git(["-C", str(scratch), "checkout", "-q", tip, "--", f"{run_id}/"], env=env)
        if rc != 0:
            return {"outcome": "push-failed", "error": f"the results branch tip {tip[:8]} carries no results tree for this run: {err.strip()[-200:]}"}
        manifest_path = scratch / run_id / "result-manifest.json"
        if not manifest_path.is_file():
            return {"outcome": "push-failed", "error": f"the results branch tip {tip[:8]} carries no result manifest for this run"}
        try:
            manifest = json.loads(manifest_path.read_text())
            entries = manifest["files"]
        except (ValueError, KeyError, TypeError) as exc:
            return {"outcome": "push-failed", "error": f"the run's result manifest on the branch is unreadable ({type(exc).__name__})"}
        by_path = {}
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                return {"outcome": "push-failed", "error": "the run's result manifest carries a malformed entry"}
            landed = scratch / run_id / entry["path"]
            if not landed.is_file():
                return {"outcome": "push-failed", "error": f"output {entry['path']} stands in the manifest but not on the branch"}
            if landed.stat().st_size != entry.get("bytes") or _sha256(landed) != entry.get("sha256"):
                return {"outcome": "push-failed", "error": f"output {entry['path']} on the branch fails its manifest verification (size or SHA-256)"}
            by_path[entry["path"]] = {"path": entry["path"], "bytes": entry["bytes"], "sha256": entry["sha256"], "route": "branch"}
        # A declared output absent from the manifest is
        # the payload's shortfall, not the push's (the
        # publisher skips unwritten names, reports ok).
        missing = [name for name in declared if name not in by_path]
        present = [name for name in declared if name in by_path]
        if _denylist_leg_binds(stamp):
            deny_err = payload_denylist_error([(name, (scratch / run_id / name).read_bytes()) for name in present], REPO)
            if deny_err is not None:
                return {"outcome": "push-failed", "error": deny_err}
        return {"outcome": "verified", "commit": tip, "files": [by_path[name] for name in present], "missing": missing}
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def finalize_results_branch(rec, job, session, remote_out, reader_state, usage_before, hold: bool = True) -> "tuple[int, dict]":
    """The terminal tail for a branch-stamped run, sharing
    finalize_run's semantics: the payload's exit code stays
    the outcome truth; the push's verdict and the origin
    """
    stamp = rec.setdefault("results", {})
    # The reader state is evidence, not a guarantee, and
    # this leg reads it guarded throughout: the foreground
    # poll loop assigns a failed poll's None into its state
    had_reader_state = isinstance(reader_state, dict)
    reader_state = reader_state or {}
    verdict = reader_state.get("results_push")
    if isinstance(verdict, dict):
        stamp["push"] = verdict
    checkpoint = reader_state.get("checkpoint")
    exit_code = checkpoint.get("exit_code") if isinstance(checkpoint, dict) else None
    if exit_code is None:
        exit_code = reader_state.get("exit_stamp")
    if not isinstance(checkpoint, dict):
        # No checkpoint stands: the finalize verdicts on
        # the faces that do stand — the exit stamp, the
        # push verdict, the origin verification — and the
        stamp["checkpoint"] = "absent"
    try:
        usage_after = colab("usage", timeout=120).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        # Accounting context only: a usage read that times out
        # must never strand a run at its finalize step — and
        # neither may a transiently missing CLI plant (the
        usage_after = ""
    declared = [name for name in job.get("outputs") or [] if isinstance(name, str)]
    if exit_code not in (None, 0):
        if isinstance(verdict, dict) and verdict.get("ok") is False:
            stamp["push_error"] = verdict.get("error") or "the venue-side push reported failure"
        else:
            # The collection face settles even when the
            # payload's verdict is the terminal one (the
            # transport cure): the origin verification
            outcome = verify_results(rec, declared)
            if outcome["outcome"] == "verified":
                stamp.update(commit=outcome["commit"], verified_at=now(), path=rec["run_id"])
                if not isinstance(verdict, dict):
                    stamp["push"] = {"ok": True, "source": "origin-verification"}
            elif outcome["outcome"] == "push-failed":
                stamp["push_outcome"] = "push-failed"
                stamp["push_error"] = outcome["error"]
            else:
                stamp["verify_error"] = outcome["error"]
        mark_terminal(rec, "failed", finished_at=now(), error=f"job payload exited {exit_code}", pulled=[], usage_before=usage_before, usage_after=usage_after)
        return 1, {"run_id": rec["run_id"], "state": "failed", "error": rec["error"], "pulled": []}
    if isinstance(verdict, dict) and verdict.get("ok") is False:
        cause = verdict.get("error") or "the venue-side push reported failure"
        mark_terminal(rec, "failed", finished_at=now(), error=f"results-push-failed: {cause}", pulled=[], usage_before=usage_before, usage_after=usage_after)
        return 1, {"run_id": rec["run_id"], "state": "failed", "error": rec["error"], "pulled": [], "results_push": verdict}
    outcome = verify_results(rec, declared)
    if outcome["outcome"] == "push-failed" and not isinstance(verdict, dict) and exit_code is not None and hold:
        # The payload's completion stands (its exit
        # code) but no push verdict does: the push is
        # still in flight, so the hold bounds it.
        rec["collection_pending"] = declared
        rec.setdefault("collection_since", now())
        stamp["push_pending"] = outcome["error"]
        save_collector_evidence(rec, rec.get("caller"))
        return 3, {"run_id": rec["run_id"], "state": "collecting", "collection_pending": declared, "pulled": []}
    if outcome["outcome"] == "push-failed" and not isinstance(verdict, dict) and exit_code is None and had_reader_state and hold:
        # A live reader pass stands, but it carries no
        # completion face at all — no checkpoint, no exit
        # stamp, no push verdict: the poll loop broke on
        # another face (the heartbeat completion line)
        # while this pass's reads raced the reap, so the
        # push may still be in flight. The hold bounds it;
        # only a finalize with no reader state at all (the
        # orphan form) closes failed on this face.
        rec["collection_pending"] = declared
        rec.setdefault("collection_since", now())
        stamp["push_pending"] = outcome["error"]
        save_collector_evidence(rec, rec.get("caller"))
        return 3, {"run_id": rec["run_id"], "state": "collecting", "collection_pending": declared, "pulled": []}
    if outcome["outcome"] == "push-failed":
        mark_terminal(rec, "failed", finished_at=now(), error=f"results-push-failed: {outcome['error']}", pulled=[], usage_before=usage_before, usage_after=usage_after)
        return 1, {"run_id": rec["run_id"], "state": "failed", "error": rec["error"], "pulled": []}
    if outcome["outcome"] == "unverifiable":
        if hold:
            rec["collection_pending"] = declared
            rec.setdefault("collection_since", now())
            stamp["verify_error"] = outcome["error"]
            save_collector_evidence(rec, rec.get("caller"))
            return 3, {"run_id": rec["run_id"], "state": "collecting", "collection_pending": declared, "pulled": []}
        rec["collection_failed"] = declared
        stamp["verify_error"] = outcome["error"]
        mark_terminal(rec, "complete", finished_at=now(), pulled=[], usage_before=usage_before, usage_after=usage_after)
        return 0, {"run_id": rec["run_id"], "state": "complete", "pulled": [], "collection_failed": declared}
    stamp.update(commit=outcome["commit"], verified_at=now(), path=rec["run_id"])
    stamp.pop("push_pending", None)
    if not isinstance(verdict, dict):
        stamp["push"] = {"ok": True, "source": "origin-verification"}
    rec.pop("collection_pending", None)
    rec.pop("collection_since", None)
    pulled = outcome["files"]
    missing = outcome.get("missing") or []
    if missing:
        rec["missing_outputs"] = missing
    mark_terminal(rec, "complete", finished_at=now(), pulled=pulled, usage_before=usage_before, usage_after=usage_after)
    result = {"run_id": rec["run_id"], "state": "complete", "pulled": pulled, "results": {"branch": stamp.get("branch"), "commit": outcome["commit"], "path": rec["run_id"]}}
    if missing:
        result["missing_outputs"] = missing
    return 0, result
