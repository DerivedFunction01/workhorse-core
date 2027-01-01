#!/usr/bin/env python3
"""The results branch's retirement: the check and the
deletion act. A results branch is transport only and is
deleted from origin when the work it serves is done —
its runs settled and their collection confirmed in the
"""

import sys
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import epoch
from . import records_store
from .records import TERMINAL_STATES
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# The retirement grace: a branch's youngest settled
# results face must be at least this old before the branch
# retires. Env-tunable for the reason the poll graces are


def _grace_s() -> int:
    return tunables.value("results_retire_grace_s")


def _settled_epoch(rec) -> "float | None":
    """A branch-naming record's settled face, as an epoch:
    its verification stamp, or — for a run whose push
    failed terminally — its terminal stamp, the absence
    """
    stamp = rec.get("results") or {}
    verified = epoch(stamp.get("verified_at"))
    if verified is not None:
        return verified
    if "results-push-failed" in str(rec.get("error") or "") or stamp.get("push_outcome") == "push-failed":
        return epoch(rec.get("finished_at")) or epoch(rec.get("terminal_event_at"))
    return None


def retirement_due(records, *, now_epoch: "float | None" = None, grace_s: "int | None" = None) -> list:
    """The branches due for retirement over a record set,
    as [{repo, branch, clone_url, runs, youngest_settled}]:
    a branch is due when at least one record names it,
    """
    now_epoch = time.time() if now_epoch is None else now_epoch
    grace_s = _grace_s() if grace_s is None else grace_s
    groups: dict = {}
    for rec in records:
        stamp = rec.get("results") or {}
        if stamp.get("route") != "branch" or not stamp.get("branch"):
            continue
        key = (stamp.get("repo"), stamp["branch"], stamp.get("clone_url"))
        groups.setdefault(key, []).append(rec)
    due = []
    for (repo, branch, clone_url), named in groups.items():
        if branch in SETTLE_EXCLUDED_BRANCHES:
            continue
        if any(rec.get("state") not in TERMINAL_STATES for rec in named):
            continue
        settled = [_settled_epoch(rec) for rec in named]
        if any(epoch is None for epoch in settled):
            continue
        youngest = max(settled)
        if now_epoch - youngest < grace_s:
            continue
        due.append(
            {
                "repo": repo,
                "branch": branch,
                "clone_url": clone_url,
                "runs": sorted(rec["run_id"] for rec in named),
                "youngest_settled": datetime.fromtimestamp(youngest, timezone.utc).isoformat(),
            }
        )
    return due


def _all_records() -> list:
    return sorted(
        records_store.iter_records(),
        key=lambda rec: str(rec.get("run_id") or ""))


# The retirement act's git ssh wiring, carried
# explicitly (the fire/settle cure's species, lifecycle
# leg): the deletion push runs on the actuation surface —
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
    """The environment the retirement push rides for a
    deletion against url: (env, None) with
    GIT_SSH_COMMAND set for an ssh-form remote whose
    """
    if not _ssh_form(url) and not _ssh_form(_effective_url(url)):
        return None, None
    named = env_home.get(_KEY_HOME_ENV)
    home = Path(named) if named else Path.home() / "workspace" / ".keys"
    key = home / _KEY_FILE
    hosts = home / _HOSTS_FILE
    for needed in (key, hosts):
        if not needed.is_file():
            return None, f"the retirement act's git ssh wiring does not stand: {needed} is absent from the machine's key home — the branch stands unretired"
    env = dict(env_home.mapping())
    env["GIT_SSH_COMMAND"] = f"ssh -i {key} -o IdentitiesOnly=yes -o UserKnownHostsFile={hosts} -o StrictHostKeyChecking=yes"
    return env, None


def _delete_branch(clone_url, branch) -> "tuple[str, str | None]":
    """The retirement act for one branch: delete it from
    origin on the act's explicit ssh wiring. Returns
    (action, error): ("retired", None) or
    """
    env, wiring_err = _git_env(clone_url)
    if wiring_err is not None:
        return "retire-failed", wiring_err
    try:
        r = subprocess.run(
            ["git", "push", clone_url, "--delete", branch],
            capture_output=True, text=True, timeout=300, env=env)
        if r.returncode == 0:
            return "retired", None
        stderr = (r.stderr or "").strip()
        if "remote ref does not exist" in stderr:
            return "retired", None
        return "retire-failed", stderr[-200:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "retire-failed", f"{type(exc).__name__}: {exc}"


def retire_due_branches() -> list:
    """The actuation surface's pass: compute the due set
    over the standing records and delete each due branch
    from origin. Returns one finding per due branch —
    """
    findings = []
    for due in retirement_due(_all_records()):
        finding = {"branch": due["branch"], "repo": due["repo"], "runs": due["runs"]}
        action, error = _delete_branch(due["clone_url"], due["branch"])
        finding["action"] = action
        if error is not None:
            finding["error"] = error
        findings.append(finding)
    return findings


# Branches no retirement path ever touches — neither
# the settle-time act nor the cadence pass: the
# plant-key branch stands with its prior ruled reason
SETTLE_EXCLUDED_BRANCHES = {"results/plant-github-key"}


def retire_branch_at_settle(rec) -> "dict | None":
    """The settle-time retirement (the transport cure):
    when a run's finalize has verified its results and
    its delivery has consumed it, the branch it stands
    """
    stamp = rec.get("results")
    if not isinstance(stamp, dict) or stamp.get("route") != "branch":
        return None
    branch = stamp.get("branch")
    if not branch or branch in SETTLE_EXCLUDED_BRANCHES:
        return None
    repo = stamp.get("repo")
    group = []
    for other in _all_records():
        ostamp = other.get("results")
        if not isinstance(ostamp, dict) or ostamp.get("route") != "branch":
            continue
        if ostamp.get("repo") == repo and ostamp.get("branch") == branch:
            group.append(other)
    if not group:
        return None
    for other in group:
        if other.get("state") not in TERMINAL_STATES:
            return None
        if _settled_epoch(other) is None:
            return None
        if not other.get("collected_at"):
            return None
    action, error = _delete_branch(stamp.get("clone_url"), branch)
    finding = {"branch": branch, "repo": repo, "runs": [o["run_id"] for o in group], "action": action}
    if error is not None:
        finding["error"] = error
    return finding
