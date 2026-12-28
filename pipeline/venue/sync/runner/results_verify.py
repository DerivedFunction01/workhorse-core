#!/usr/bin/env python3
"""The collector side of the results-branch form: settle
verifies the venue-side push from origin instead of
downloading through the retired colab channel.

Verification reads the branch tip in a per-run scratch
clone (blob-filtered, so only this run's files land),
checks the run's result-manifest.json stands at
<run_id>/, and verifies every declared output against the
manifest on size and SHA-256 — the pull form's own
manifest contract (sync/pull_results.py), read from origin
instead of from a download. The verified face lands on
the record's results stamp (branch, commit, path), and
the manifest's entries become the record's pulled list
with route "branch", so every consumer of the terminal
record reads the same shape whichever route the run
took; the bytes themselves are fetched from origin by
the consumer, never staged through this machine.

Outcomes: "verified"; "push-failed" — the branch does not
carry the run's verified results (the push reported
failure, never landed, or landed short of its manifest),
which is the run's named terminal face, results-push-failed
with the cause; "unverifiable" — origin itself could not
be read, which is a collection hold in finalize's standing
form, not a verdict on the push. A payload that verifies
on size and SHA still reads "push-failed" when the
denylist leg refuses it (results_form.payload_denylist_error:
a provisioned banned literal in an output, or no list
provisioned to scan against) — a banned payload never
lands, and the refusal names the file and the list,
never the literal. The leg binds only runs whose
stamped destination is this checkout's own repo (the
legs guard this repo's origin; a foreign program's
payload bound for its own origin is that repo's gate's
law, not this repo's lists).

The origin reads carry the machine's git ssh wiring
explicitly (see _git_env): the settle runs in whatever
process drives it, and that process's ambient git config
is not the contract, in either direction.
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
# scheduler server process among them — whose ambient
# git config does not carry the machine's wiring, so a
# bare ls-remote/fetch dies on strict host-key
# verification and the collection holds on a wiring
# defect misread as an unreadable origin. The wiring is
# resolved from the machine's standing key home (the
# workspace key directory, overridable by the
# VENUE_GIT_KEY_HOME env var) in the plant's own form —
# the machine key file and the pinned hosts file,
# IdentitiesOnly, strict checking. The two file
# names are instance bindings, never literals here:
# the VENUE_GIT_KEY_FILE / VENUE_GIT_HOSTS_FILE env
# vars name them, with generic defaults.
# and one environment built here rides every git call
# verify_results makes through the _git seam. An
# ssh-form remote whose wiring half is absent reads
# unverifiable with the absence named: the collection
# hold, never a verdict on the push. A local-path or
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
    """The environment the verification's git calls ride
    for a read of url: (env, None) with GIT_SSH_COMMAND
    set for an ssh-form remote whose wiring stands;
    (None, None) when the remote needs no wiring;
    (None, error) naming the absent half when an
    ssh-form remote's wiring does not stand. Ssh-form
    is judged on the effective URL (_effective_url): a
    registry https URL the machine rewrites to ssh is
    an ssh remote, and its reads ride the pinned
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
    "branch") — or {"outcome": "push-failed" |
    "unverifiable", "error"} naming the cause."""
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
    verification settle the collection face. A failed push
    on a green payload is the run's terminal failure,
    named results-push-failed with its cause — never a
    silent miss, and never a fallback to the pull form in
    the same run. An origin that cannot be read holds the
    record in the standing collection-hold form; the hold
    declined, the close proceeds with the failure named on
    the collection axis, apart from the payload's outcome.
    A reader state carrying no checkpoint — or no reader
    state at all — is a named face, not a crash: the
    checkpoint's absence stamps on the results stamp
    (checkpoint: "absent") and the faces that stand carry
    the verdict."""
    stamp = rec.setdefault("results", {})
    # The reader state is evidence, not a guarantee, and
    # this leg reads it guarded throughout: the foreground
    # poll loop assigns a failed poll's None into its state
    # before it branches on it, so a deadline exit after a
    # failed poll hands this finalize no reader state at
    # all — and a payload that never wrote a checkpoint
    # carries the checkpoint key at None by the reader's
    # own construction. The unguarded read that stood here
    # crashed the finalize on exactly that hand-over
    # (specimen: gate-a-20260101T000001Z, whose
    # launcher died on the checkpoint line and left its
    # record polling), so the state normalizes first and
    # the checkpoint read takes only a dict's exit_code.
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
        # absence is named on the results stamp, so no
        # close on this path reads as a checkpoint-backed
        # verdict and none is a silent green.
        stamp["checkpoint"] = "absent"
    try:
        usage_after = colab("usage", timeout=120).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        # Accounting context only: a usage read that times out
        # must never strand a run at its finalize step — and
        # neither may a transiently missing CLI plant (the
        # ~/.local wipe class: colab_bin() unresolvable raises
        # FileNotFoundError, an OSError, and an uncaught one
        # killed the collector daemon mid-finalize, leaving a
        # completed run's record at polling forever).
        usage_after = ""
    declared = [name for name in job.get("outputs") or [] if isinstance(name, str)]
    if exit_code not in (None, 0):
        if isinstance(verdict, dict) and verdict.get("ok") is False:
            stamp["push_error"] = verdict.get("error") or "the venue-side push reported failure"
        else:
            # The collection face settles even when the
            # payload's verdict is the terminal one (the
            # transport cure): the origin verification
            # runs on this path too, so the results stamp
            # carries its settled face — verified, or
            # push-failed with its cause (the denylist
            # leg inside the verification included) —
            # instead of standing unstamped while the
            # branch it names stands on origin
            # unretired. The payload's error stays the
            # record's error; the verification's outcome
            # lands on the results stamp alone, and an
            # unreadable origin names itself there
            # without holding the payload's close.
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
