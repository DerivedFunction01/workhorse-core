#!/usr/bin/env python3
"""The results forms (owner ruling): a run's
declared outputs return by the route its manifest
declares. In the branch form they return on a dedicated
branch of the job's home repo, pushed venue-side to
"""

import os, sys
import re
import subprocess
from pathlib import Path
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home; _env_spec.loader.exec_module(env_home)
# The branch discipline's head cap on a results home repo's
# origin: a fire that would stand a NEW branch past the cap
# refuses, named. A branch already standing is the grouped
RESULTS_HEAD_CAP = 10

# The transition exception class's name (see the module
# docstring): a record carrying no results stamp belongs to
# it, and the collector keeps its fired form available.
PRE_RULING_FIRED_CLASS = "pre-ruling fired"

_BRANCH_CHARS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def programme_of(caller) -> "str | None":
    """A caller's program segment: the text before the
    first ":" (program:lane-02 -> program).
    A caller with no colon is its own program; no caller at
    """
    if not isinstance(caller, str) or not caller:
        return None
    return caller.split(":", 1)[0]


def branch_name_error(branch) -> "str | None":
    """A well-formedness verdict for a results branch name,
    in git's own ref rules reduced to the checkable subset:
    a non-empty string of branch characters, no doubled
    """
    if not isinstance(branch, str) or not branch:
        return f"results branch must be a non-empty string, got {branch!r}"
    if not _BRANCH_CHARS.match(branch):
        return f"results branch {branch!r} carries characters no branch name may carry"
    if ".." in branch or "//" in branch:
        return f"results branch {branch!r} carries a doubled dot or slash"
    if branch.endswith(("/", ".", ".lock")):
        return f"results branch {branch!r} ends in a slash, a dot, or .lock"
    if any(part.startswith(".") for part in branch.split("/")):
        return f"results branch {branch!r} carries a component opening with a dot"
    return None


def results_error(job) -> "str | None":
    """A loud-refusal verdict for the manifest's results
    declaration: an object carrying a branch name, a
    non-empty string, well-formed; a repo field, when one
    """
    declared = job.get("results")
    if declared is None:
        return None
    if job.get("venue") == "local":
        return "manifest results: the results-branch form is the Colab form; a local manifest's results move with its standing local collection — remove the declaration"
    if not isinstance(declared, dict):
        return f"manifest results must be an object, got {type(declared).__name__}"
    route = declared.get("route")
    if route is not None:
        if route == "bucket":
            if declared.get("branch") is not None or declared.get("repo") is not None:
                return "manifest results declares the bucket route and a branch/repo beside it — the bucket form carries neither; name one form"
            bucket_name = declared.get("bucket")
            if not isinstance(bucket_name, str) or not bucket_name:
                return "manifest results route \"bucket\" requires its bucket field — the bucket the adapter serves the run's prefix in"
            return None
        if route != "pull":
            return f"manifest results route must be \"pull\" or \"bucket\" when it stands, got {route!r} — the branch form is declared by its branch field, with no route field"
        if declared.get("branch") is not None or declared.get("repo") is not None:
            return "manifest results declares the pull route and a branch/repo beside it — the pull form carries neither; name one form"
        reason = declared.get("reason")
        if not isinstance(reason, str) or not reason:
            return "manifest results route \"pull\" is a declared exception and requires its reason field — a stated reason, or the run takes the branch default"
        return None
    branch = declared.get("branch")
    if branch is None:
        return "manifest results is missing its branch field"
    if not isinstance(branch, str) or not branch:
        return f"manifest results branch must be a non-empty string, got {branch!r}"
    repo = declared.get("repo")
    if repo is not None and (not isinstance(repo, str) or not repo):
        return f"manifest results repo must be a non-empty string, got {repo!r}"
    return branch_name_error(branch)


def parse_results(job) -> "dict | None":
    """The manifest's results declaration as a plain dict
    — {"repo": a registry key or None, "branch": the
    branch} for the branch form, {"route": "pull"} for
    """
    declared = job.get("results")
    if not isinstance(declared, dict):
        return None
    route = declared.get("route")
    if route is not None:
        # A route field standing is the pull form's
        # claim, and it is usable only standing alone:
        # a branch or repo beside it (or a route naming
        if route == "pull" and declared.get("branch") is None and declared.get("repo") is None:
            reason = declared.get("reason")
            if not isinstance(reason, str) or not reason:
                return None
            return {"route": "pull", "reason": reason}
        if route == "bucket" and declared.get("branch") is None and declared.get("repo") is None:
            bucket_name = declared.get("bucket")
            if not isinstance(bucket_name, str) or not bucket_name:
                return None
            return {"route": "bucket", "bucket": bucket_name}
        return None
    branch = declared.get("branch")
    if not isinstance(branch, str) or not branch:
        return None
    repo = declared.get("repo")
    return {"repo": repo if isinstance(repo, str) and repo else None, "branch": branch}


def _url_key(url) -> "str | None":
    """A git remote's identity reduced to host/path, so a
    registry clone URL and a checkout's origin name the
    same repo across the ssh/https/scp spellings: scheme
    """
    if not isinstance(url, str) or not url.strip():
        return None
    u = url.strip().rstrip("/").removesuffix(".git")
    if "://" in u:
        u = u.split("://", 1)[1]
    elif "@" in u and ":" in u.split("/", 1)[0]:
        u = u.replace(":", "/", 1)
    if "@" in u.split("/", 1)[0]:
        u = u.split("@", 1)[1]
    host, sep, path = u.partition("/")
    if not sep:
        return None
    return f"{host.lower()}/{path}"


def home_repo_key(venue_repo, registry) -> "str | None":
    """The job's home repo: the registry key of the
    checkout this venue tree stands in, resolved from
    untracked material alone — an entry whose local_path
    """
    checkout = Path(venue_repo).parent.parent
    repos = (registry or {}).get("repos") or {}
    try:
        root = checkout.resolve()
    except OSError:
        root = checkout
    for key, entry in repos.items():
        if not isinstance(entry, dict):
            continue
        local_path = entry.get("local_path")
        if isinstance(local_path, str) and local_path:
            try:
                if Path(os.path.expanduser(local_path)).resolve() == root:
                    return key
            except OSError:
                continue
    try:
        probe = subprocess.run(
            ["git", "-C", str(checkout), "remote", "get-url", "origin"],
            check=False, capture_output=True, text=True, timeout=10)
        origin = (probe.stdout or "").strip() if probe.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        origin = ""
    want = _url_key(_effective_url(origin)) if origin else None
    if want is None:
        return None
    for key, entry in repos.items():
        if isinstance(entry, dict) and _url_key(_effective_url(entry.get("clone_url") or "")) == want:
            return key
    return None


def resolve_results(job, caller, registry, home_repo=None) -> "tuple[dict | None, str | None]":
    """Resolve a fire's results declaration: (declaration,
    source) with source "declared", "declared-home" or
    "program-default", or (None, None) when none stands.
    """
    if job.get("venue") == "local":
        return None, None
    declared = parse_results(job)
    if declared is not None:
        if declared.get("route") == "pull":
            return {"route": "pull", "reason": declared["reason"]}, "declared"
        if declared.get("route") == "bucket":
            return {"route": "bucket", "bucket": declared["bucket"]}, "declared"
        if declared["repo"] is not None:
            return declared, "declared"
        if home_repo:
            return {"repo": home_repo, "branch": declared["branch"]}, "declared-home"
        return None, None
    program = programme_of(caller)
    defaults = (registry or {}).get("results_defaults") or {}
    entry = defaults.get(program) if program else None
    if isinstance(entry, dict):
        fields = {name: entry.get(name) for name in ("repo", "branch")}
        if all(isinstance(value, str) and value for value in fields.values()):
            return fields, "program-default"
    if home_repo:
        # The flipped default (venue-refresh Step 1): an
        # undeclared results face takes the branch form on
        # the job's home repo, under the default branch —
        # pull is never the silent default.
        return {"repo": home_repo, "branch": default_results_branch(job)}, "default-branch"
    return None, None


def default_results_branch(job) -> str:
    """The branch an undeclared results face lands on:
    venue-results/<job name>, the name sanitized to the
    branch character set branch_name_error enforces."""
    name = job.get("name") if isinstance(job, dict) else None
    slug = re.sub(r"[^A-Za-z0-9._/-]+", "-", str(name or "run")).strip("-/.") or "run"
    return f"venue-results/{slug}"


# The origin read's git ssh wiring, carried explicitly
# (the push cure's species, fire side): the heads leg's
# ls-remote rides ssh for a registry clone URL, and its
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


def _git_ssh_command(url) -> "tuple[str | None, str | None]":
    """The GIT_SSH_COMMAND an origin read of url rides:
    (command, None) for an ssh-form remote with its
    wiring standing; (None, None) when the remote needs
    """
    if not _ssh_form(url) and not _ssh_form(_effective_url(url)):
        return None, None
    named = env_home.get(_KEY_HOME_ENV)
    home = Path(named) if named else Path.home() / "workspace" / ".keys"
    key = home / _KEY_FILE
    hosts = home / _HOSTS_FILE
    for needed in (key, hosts):
        if not needed.is_file():
            return None, f"the origin read's git ssh wiring does not stand: {needed} is absent from the machine's key home — the read refuses rather than ride the firing process's ambient wiring"
    return f"ssh -i {key} -o IdentitiesOnly=yes -o UserKnownHostsFile={hosts} -o StrictHostKeyChecking=yes", None


def origin_heads(clone_url) -> "tuple[list | None, str | None]":
    """The branch names standing on a repo's origin, read
    by ls-remote: (heads, None), or (None, error) when the
    read itself fails — a standing that cannot be read is
    """
    command, wiring_err = _git_ssh_command(clone_url)
    if wiring_err is not None:
        return None, wiring_err
    env = None
    if command is not None:
        env = dict(env_home.mapping())
        env["GIT_SSH_COMMAND"] = command
    try:
        probe = subprocess.run(
            ["git", "ls-remote", "--heads", clone_url],
            capture_output=True, text=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"the ls-remote read could not run ({type(exc).__name__})"
    if probe.returncode != 0:
        return None, f"git ls-remote of the results home repo failed: {(probe.stderr or '').strip()[-200:]}"
    heads = []
    for line in probe.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            heads.append(parts[1][len("refs/heads/"):])
    return heads, None


def branch_cap_error(branch, heads, cap=RESULTS_HEAD_CAP) -> "str | None":
    """The cap verdict over an origin's standing heads: a
    branch already standing is the grouped share and
    passes at any count; a new branch passes while the
    """
    if branch in heads:
        return None
    if len(heads) + 1 > cap:
        return (
            f"results branch {branch!r} does not stand on origin and standing it would make "
            f"{len(heads) + 1} branches, past the branch cap of {cap} — a transport branch "
            "retires when its work is done; the fire refuses rather than crowd the cap"
        )
    return None


# The denylist legs' provisioning, mirroring the gate's:
# the literals live in untracked state — the platform
# list and the repo layer beside it, under
_DENYLIST_DIR_ENV = "VENUE_DENYLIST_DIR"
_DENYLIST_FILE_ENV = "STARTER_DENYLIST_FILE"
_matcher_cache: dict = {}


def _denylist_matcher():
    """The gate's denylist matcher module, loaded by path
    from this module's tree (sync/runner -> pipeline/gate),
    or None when the tree carries none."""
    if "mod" not in _matcher_cache:
        mod = None
        candidate = Path(__file__).resolve().parents[3] / "gate" / "denylist_match.py"
        if candidate.is_file():
            import importlib.util

            spec = importlib.util.spec_from_file_location("venue_denylist_match", candidate)
            if spec is not None and spec.loader is not None:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
        _matcher_cache["mod"] = mod
    return _matcher_cache["mod"]


def _denylist_lists(venue_repo) -> list:
    """The provisioned denylists as (label, literals)
    pairs: the platform list (denylist.txt, or the
    STARTER_DENYLIST_FILE it names) and the repo layer
    """
    matcher = _denylist_matcher()
    if matcher is None:
        return []
    named_dir = env_home.get(_DENYLIST_DIR_ENV)
    state_dir = Path(named_dir) if named_dir else Path(venue_repo).parent.parent / "pipeline" / "platform" / "state"
    named_file = env_home.get(_DENYLIST_FILE_ENV)
    candidates = [
        ("denylist.txt", Path(named_file) if named_file else state_dir / "denylist.txt"),
        ("denylist.repo.txt", state_dir / "denylist.repo.txt"),
    ]
    lists = []
    for label, path in candidates:
        try:
            if path.is_file():
                literals = matcher.parse_literals(path.read_text(errors="replace").splitlines())
                if literals:
                    lists.append((label, literals))
        except OSError:
            continue
    return lists


def _denylist_hit(lines, lists) -> "str | None":
    """The label of the first provisioned list banning a
    literal any of lines carries (the gate matcher's
    substring+casefold semantics), or None."""
    matcher = _denylist_matcher()
    if matcher is None:
        return None
    for label, literals in lists:
        if any(matcher.line_matches(line, literals) for line in lines):
            return label
    return None


def manifest_denylist_error(job, venue_repo) -> "str | None":
    """The fire leg of the denylist cure: the job's
    AUTHORED results face — the declaration as the
    manifest writes it and the output names that land
    """
    import json as _json

    lists = _denylist_lists(venue_repo)
    if not lists:
        return None
    try:
        text = _json.dumps({"outputs": job.get("outputs"), "results": parse_results(job)}, sort_keys=True)
    except (TypeError, ValueError):
        return None
    hit = _denylist_hit(text.splitlines(), lists)
    if hit is None:
        return None
    return (
        f"manifest denylist: the job manifest's results face carries a literal banned by the provisioned "
        f"{hit} — the fire refuses; a banned literal never rides a manifest to this repo's results "
        "branch (the results form resolves repos from the untracked registry, never from "
        "a tracked literal)"
    )


def payload_denylist_error(files, venue_repo) -> "str | None":
    """The payload leg of the denylist cure, fail-closed:
    a results payload is scanned against the provisioned
    lists before it lands, and a payload that cannot be
    """
    lists = _denylist_lists(venue_repo)
    if not lists:
        return (
            "results denylist: no denylist is provisioned for the results scan "
            "(STARTER_DENYLIST_FILE or pipeline/platform/state) — the payload does "
            "not land unscanned"
        )
    for path, data in files:
        hit = _denylist_hit(data.decode("latin-1").splitlines(), lists)
        if hit is not None:
            return (
                f"results denylist: output {path} carries a literal banned by the "
                f"provisioned {hit} — the payload does not land; a run's results "
                "belong on their own repo's origin or stay local, never on this "
                "repo's origin carrying a banned literal"
            )
    return None


def results_fire_error(job, caller, *, repo, repo_registry) -> "str | None":
    """The composed fire-time verdict for the results form,
    in the placement/payload family: the declaration's
    shape, its resolution against the home/default
    """
    err = results_error(job)
    if err is not None:
        return err
    if job.get("venue") == "local":
        return None
    declared = parse_results(job)
    if declared is not None and declared.get("route") == "bucket":
        # The bucket form resolves through the adapter
        # seam: no adapter standing is a route refusal
        # for this leg only, never a runner failure.
        try:
            from . import bucket as _bucket_mod

            if _bucket_mod.load_backend() is None:
                return "results: the manifest declares the bucket route but no bucket adapter is available on this machine — the leg refuses; the runner's other routes stand"
        except Exception:  # noqa: BLE001 — an unformable adapter is an absent one
            return "results: the manifest declares the bucket route but no bucket adapter is available on this machine — the leg refuses; the runner's other routes stand"
        return None
    if declared is not None and declared.get("route") == "pull":
        # The declared-pull form resolves on its face: no
        # home, no heads read, no cap — nothing is
        # published for the run, so nothing stands to
        return None
    try:
        registry = repo_registry.load_local_registry(repo)
    except Exception as exc:  # noqa: BLE001 — an unreadable registry is a named refusal, never a crash at fire time
        return f"results: the repos registry could not be read ({type(exc).__name__}: {exc})"
    home = home_repo_key(repo, registry)
    decl, _source = resolve_results(job, caller, registry, home_repo=home)
    if decl is None:
        declared = parse_results(job)
        if declared is not None and declared["repo"] is None:
            return (
                f"results: the manifest declares branch {declared['branch']!r} without a repo, "
                "and the job's home repo does not resolve in the repos registry (no entry's "
                "local path or origin names this checkout) — the fire refuses rather than "
                "guess the results home; register the home repo in the untracked registry"
            )
        program = programme_of(caller) or "the caller"
        return (
            f"results: the manifest declares no results form and the branch default "
            f"cannot resolve for {program} — the job's home repo does not resolve in "
            "the repos registry (no entry's local path or origin names this checkout), "
            "so no default branch stands; register the home repo in the untracked "
            "registry, or name results {branch} on the manifest"
        )
    if decl["repo"] == home:
        deny_err = manifest_denylist_error(job, repo)
        if deny_err is not None:
            return deny_err
    try:
        _repo_id, entry = repo_registry.get_entry(registry, decl["repo"])
    except ValueError as exc:
        return f"results: {exc}"
    heads, heads_err = origin_heads(entry["clone_url"])
    if heads_err is not None:
        return f"results: the standing of branch {decl['branch']!r} could not be verified: {heads_err} — the fire refuses rather than guess its placement"
    return branch_cap_error(decl["branch"], heads)


def stamp_results(rec, job, decl, source, clone_url) -> None:
    """Stamp the record's results face at claim: the branch
    form the run was fired in, with the venue-side push
    spec baked onto it (the launch stamp wrapper reads the
    """
    outputs = [name for name in job.get("outputs") or [] if isinstance(name, str)]
    rec["results"] = {
        "route": "branch",
        "repo": decl["repo"],
        "branch": decl["branch"],
        "source": source,
        "clone_url": clone_url,
        "push_spec": {
            "clone_url": clone_url,
            "branch": decl["branch"],
            "outputs": outputs,
        },
    }
    # The venue-side publish leg's denylist flag, fixed
    # at claim like the rest of the spec: the publisher
    # reads it venue-side and, when it binds, scans the
    try:
        from .foundation import REPO as _venue_repo
    except Exception:  # noqa: BLE001 — no foundation seam: the leg binds, fail-closed
        _venue_repo = None
    rec["results"]["push_spec"]["denylist_binds"] = denylist_leg_binds(rec["results"], _venue_repo)


def stamp_results_bucket(rec, decl, source) -> None:
    """Stamp the record's results face at claim for the
    bucket form: route "bucket", the declared bucket, and
    the run's prefix under the adapter's record format —
    the address the collector reads the marker from."""
    from . import bucket as _bucket_mod

    prefix = _bucket_mod.run_prefix(rec.get("venue") or "colab", rec.get("run_id"), rec.get("attempt", 1))
    rec["results"] = {
        "route": "bucket",
        "bucket": decl["bucket"],
        "source": source,
        "prefix": prefix,
    }


def stamp_results_pull(rec, source, reason=None) -> None:
    """Stamp the record's results face at claim for the
    declared-pull form: route "pull", the declaration's
    source, and its stated reason — no repo, no branch.
    """
    rec["results"] = {"route": "pull", "source": source, "reason": reason}


def denylist_leg_binds(stamp, venue_repo) -> bool:
    """Whether the payload denylist legs bind a run with
    this results stamp: the legs guard the home repo's
    origin, so the leg binds when the run's stamped
    """
    try:
        from .foundation import repo_registry
    except ImportError:
        return True
    try:
        registry = repo_registry.load_local_registry(venue_repo)
    except Exception:  # noqa: BLE001 — an unreadable registry leaves the leg bound, never silently unbound
        return True
    home = home_repo_key(venue_repo, registry)
    if home is None:
        return True
    return stamp.get("repo") == home


def results_route(rec) -> str:
    """The collection route a record's fired face names:
    "branch" for a record stamped with the results-branch
    form at claim; "pull" for the two pull classes — the
    """
    stamp = rec.get("results")
    if isinstance(stamp, dict) and stamp.get("route") in ("branch", "bucket"):
        return stamp["route"]
    return "pull"
