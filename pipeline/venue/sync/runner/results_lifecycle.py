#!/usr/bin/env python3
"""The results branch's retirement: the check and the
deletion act. A results branch is transport only and is
deleted from origin when the work it serves is done —
its runs settled and their collection confirmed in the
form the machinery already records: every record naming
the branch terminal, and each one's results face settled
(the origin verification's stamp, or a terminal
results-push-failed face, whose absence is its settled
fact). The youngest settled face must also stand older
than the retirement grace, so a branch whose last run
just landed is never deleted from under a consumer still
fetching it. While any record naming the branch stands
non-terminal, the branch stands: a program-wide branch
retires when its program's run set closes, which is the
ruling's "the work it serves" read at the branch's own
scope.

The check is a pure verdict over the record set; the act
(the push --delete against origin) is the caller's, on
the venue-state actuation surface, which runs it on its
standing cadence — a branch is deleted by that surface,
never by hand.
"""

import json
import sys
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import RUNS, epoch
from . import records_store
from .records import TERMINAL_STATES
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
# The retirement grace: a branch's youngest settled
# results face must be at least this old before the branch
# retires. Env-tunable for the reason the poll graces are
# (tests shrink it), defaulting to the constant.
RETIRE_GRACE_S = 24 * 60 * 60


def _grace_s() -> int:
    return int(env_home.get("VENUE_RESULTS_RETIRE_GRACE_S", str(RETIRE_GRACE_S)))


def _settled_epoch(rec) -> "float | None":
    """A branch-naming record's settled face, as an epoch:
    its verification stamp, or — for a run whose push
    failed terminally — its terminal stamp, the absence
    being its settled fact. The push-failed face stands
    either on the record's error (the verdict-failed
    path) or on the results stamp's own push_outcome
    (the payload-failed path, whose record error is the
    payload's and whose verification now runs at settle
    too). None when the record's results face stands
    unsettled (a terminal run whose collection was never
    verified and never failed named)."""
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
    every record naming it is terminal with its results
    face settled, and the youngest settled face is older
    than the grace."""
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
    if records_store.backend() == "db":
        return sorted(
            records_store.iter_records(),
            key=lambda rec: str(rec.get("run_id") or ""))
    records = []
    try:
        paths = sorted(RUNS.glob("*.json"))
    except OSError:
        return records
    for path in paths:
        try:
            rec = json.loads(Path(path).read_text())
        except Exception:  # noqa: BLE001 — a corrupt neighbour record never breaks the retirement pass
            continue
        if isinstance(rec, dict):
            records.append(rec)
    return records


# The retirement act's git ssh wiring, carried
# explicitly (the fire/settle cure's species, lifecycle
# leg): the deletion push runs on the actuation surface —
# a scheduler-cadence process whose ambient git config
# does not carry the machine's wiring — so a bare push
# dies on strict host-key verification and the branch
# stands unretired behind a raw ssh error. The wiring is
# resolved from the machine's standing key home (the
# workspace key directory, overridable by the
# VENUE_GIT_KEY_HOME env var) in the plant's own form:
# the machine key file and the pinned hosts file,
# IdentitiesOnly, strict checking. The two file
# names are instance bindings, never literals here:
# the VENUE_GIT_KEY_FILE / VENUE_GIT_HOSTS_FILE env
# vars name them, with generic defaults.
# An ssh-form remote whose wiring half is absent reads
# retire-failed with the absence named; a local-path or
# https remote needs no wiring and rides bare.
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
    wiring decision must be made on this URL, never
    on the registry string alone. Longest matching
    prefix wins, as git's own rule states. A rewrite
    is consulted only where the raw URL reads as
    non-ssh — the machine's rewrite direction is
    https to ssh, and an ssh-form raw URL needs no
    config read to know its transport. Any failure
    reading the config returns the URL unchanged,
    which is today's behavior."""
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
    wiring stands; (None, None) when the remote needs no
    wiring; (None, error) naming the absent half when an
    ssh-form remote's wiring does not stand. Ssh-form
    is judged on the effective URL (_effective_url): a
    registry https URL the machine rewrites to ssh is
    an ssh remote, and its push rides the pinned
    command — which overrides a stale ambient
    GIT_SSH_COMMAND — rather than riding bare into
    strict host-key verification."""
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
    ("retire-failed", the named cause). One home for
    the act — the cadence pass and the settle-time
    retirement both ride it.

    A delete whose remote answers that the ref does
    not exist is a retirement, not a failure: the
    branch is already gone, which is the act's desired
    end state (it was deleted at settle, or by an
    earlier pass whose finding never drained the due
    set). Reading absence as failure re-issues the same
    delete every cadence forever."""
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
    {branch, repo, action: "retired" | "retire-failed",
    runs, error?} — so the surface's report names what it
    did. A deletion that fails is a finding, never a
    raised pass."""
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
# (it carries the plant for future sessions — its
# readers are future runs by design).
SETTLE_EXCLUDED_BRANCHES = {"results/plant-github-key"}


def retire_branch_at_settle(rec) -> "dict | None":
    """The settle-time retirement (the transport cure):
    when a run's finalize has verified its results and
    its delivery has consumed it, the branch it stands
    on retires as part of the settle — once every record
    naming the branch is terminal, its results face
    settled, and consumed (collected_at standing). A
    branch with a live reader or an unconsumed run is
    untouched; the cadence pass above remains the
    backstop for branches whose settle predates the
    cure or whose consumption lands through the
    evidence path. Returns the finding {branch, repo,
    runs, action, error?} when it acted, else None."""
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
