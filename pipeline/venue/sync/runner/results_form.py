#!/usr/bin/env python3
"""The results forms (owner ruling): a run's
declared outputs return by the route its manifest
declares. In the branch form they return on a dedicated
branch of the job's home repo, pushed venue-side to
origin, and consumers fetch them from origin. In the
declared-pull form (results {route: "pull"}) no branch
is published: the outputs collect through the pull
channel into the local results store, and the run's
facts live on its record. The colab CLI download/exec
pull back to this machine is retired as the route an
undeclared fire takes — it stands only where a manifest
declares it, and for the pre-ruling fired class below.

The declaration mirrors the branch-transport declaration's
shapes, one level over: the manifest names a results
branch, and the fire names the branch on the run's face
the way it names its placement and its payload legs. The
branch is transport only: grouped work shares one branch,
and the branch is deleted from origin when the work it
serves is done (the retirement check is results_lifecycle's).

The declaration's repo half never needs to stand in a
tracked manifest: a registry key written in tracked
material is a repo name the provisioned denylist bans.
The standing declaration is therefore branch-only —
results {branch} — and its repo resolves at fire time
from untracked material: the job's home repo, the
registry entry whose local path (or origin) is the
checkout this venue tree stands in. Home is a property
of the job's tree, not of the caller: a branch
declaration lands on the declaring job's own home
origin, never on another repo's, and no standing
declaration in this tree names a branch on the
workhorse origin — the machinery's own jobs (the
plant, job zero) declare the pull route, and a
program's branch lands on that program's own origin
or does not stand. A declaration that
still carries a repo field (an untracked or legacy
manifest) resolves as declared; a branch-only declaration
whose home does not resolve refuses, named — it never
falls through to a program default carrying a different
branch.

The default chain for an undeclared job, decided from the
ruling's text: a declaration wins; else the caller
program's standing default (the untracked repos registry's
results_defaults map — program data, never a tracked
literal); else the fire refuses, named. A new fire never
takes the pull form silently.

The declared-pull form (the plant commission): a
manifest may declare the pull route
itself — results {route: "pull"}, no branch, no repo —
and then no results branch is ever published for the
run: its outputs collect through the standing pull into
the local results store, and its facts live on its run
record. The form exists for jobs whose payload is a
report on the venue machinery itself (the plant's
greeting and probe verdicts), whose home origin must
carry no results branch for them — a branch deleted by
hand is re-created by the next fire, so the cure is the
declaration, never the deletion. The declared pull is
stamped at claim (route "pull", source "declared") so
the fired face names it, distinct from the pre-ruling
class below, which carries no stamp at all.

The denylist legs (the fixture-sanitization commission):
a results face carrying a provisioned banned literal
refuses at fire time, and a results payload carrying
one reads push-failed at verification and never lands
— both scans ride the gate's one matcher
(pipeline/gate/denylist_match) over the provisioned
lists, and neither names the literal it hit, only the
file and the list. The legs guard THIS repo's origin:
they bind only when the run's results destination is
this checkout's own repo (the home the registry
resolves). A foreign program's results bound for its
own repo's origin are that repo's gate's law, not this
repo's lists — the first form scanned whole manifests
against this repo's layer and refused every served
program's fires on their required caller attribution
(the repo layer bans program names in this repo's
generic tracked text; a manifest's caller key is the
runner's own attribution data, not a leak), and the
scan surface is the authored results face (the
declaration as written and the output names — what
stamps and lands on the branch), never the job's
substance and never the resolved declaration.

The transition exception class (the ruling's transition
face): runs formed and fired before this form landed carry
no results stamp, and their collection completes under the
form they were fired in. The class is keyed on the fired
face — the stamp's absence — never on a date: see
results_route. No post-landing claim can stamp a pull
route onto a record that was not fired in it; the stamp
writes the branch form, or the declared-pull form where
the manifest itself declared it.

This module is a leaf: it imports nothing from the package,
and the seams it needs (the repos registry, the registry
root) arrive injected, as the manifest-shape verdicts'
seams do, so the standalone module loaders in the test
suite reach it without the runner's foundation.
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
# share and never counts against it.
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
    all resolves to None, which no default names. (The reap
    machinery's programme_of is the same reduction; this
    leaf carries its own so it imports nothing.)"""
    if not isinstance(caller, str) or not caller:
        return None
    return caller.split(":", 1)[0]


def branch_name_error(branch) -> "str | None":
    """A well-formedness verdict for a results branch name,
    in git's own ref rules reduced to the checkable subset:
    a non-empty string of branch characters, no doubled
    slash or dot, no component opening with a dot, and no
    trailing slash, dot, or .lock. Returns the refusal, or
    None when the name is well-formed."""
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
    stands, a non-empty string (the standing tracked form
    is branch-only — the repo resolves from the job's home
    in the untracked registry, see home_repo_key); or the
    declared-pull form, a route field naming "pull" with
    neither branch nor repo beside it. The
    form is the Colab form — a local manifest's results
    move with its standing local collection, so a
    declaration there refuses, named, rather than stamping
    a face the local collector never reads. Returns an
    error string, or None when the declaration is the
    contract's (or absent)."""
    declared = job.get("results")
    if declared is None:
        return None
    if job.get("venue") == "local":
        return "manifest results: the results-branch form is the Colab form; a local manifest's results move with its standing local collection — remove the declaration"
    if not isinstance(declared, dict):
        return f"manifest results must be an object, got {type(declared).__name__}"
    route = declared.get("route")
    if route is not None:
        if route != "pull":
            return f"manifest results route must be \"pull\" when it stands, got {route!r} — the branch form is declared by its branch field, with no route field"
        if declared.get("branch") is not None or declared.get("repo") is not None:
            return "manifest results declares the pull route and a branch/repo beside it — the pull form carries neither; name one form"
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
    the declared-pull form — or None when the job names
    no usable declaration (no object, or no branch
    standing; results_error names the defect in the
    composed pass, and the parse never raises on the
    declaration's shape, as parse_transport's does not).
    A repo field that stands malformed parses as None
    here and is refused by results_error in the composed
    pass."""
    declared = job.get("results")
    if not isinstance(declared, dict):
        return None
    route = declared.get("route")
    if route is not None:
        # A route field standing is the pull form's
        # claim, and it is usable only standing alone:
        # a branch or repo beside it (or a route naming
        # anything else) is the both-forms defect
        # results_error names in the composed pass, and
        # no consumer gated on that pass may see a
        # branch declaration parsed out of it here.
        if route == "pull" and declared.get("branch") is None and declared.get("repo") is None:
            return {"route": "pull"}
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
    and user stripped, the host lowercased, a trailing
    .git or slash dropped."""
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
    is the checkout root wins; else the entry whose clone
    URL names the checkout's origin (read through the
    machine's insteadOf rewrites, as every origin read
    here is). None when no entry resolves: a branch-only
    declaration then refuses at fire time, named, rather
    than guess a results home."""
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
    A declared results object wins: with its repo field
    standing, as declared; branch-only, against the job's
    home repo (home_repo, resolved from the untracked
    registry by the caller of this leaf) — a branch-only
    declaration with no home resolved resolves NOTHING
    here, never a program default carrying a different
    branch; the fire leg names that refusal. Else the
    caller program's entry in the registry's
    results_defaults map. A local-venue job resolves
    nothing: its collection is the local form's, whatever
    its caller program defaults to."""
    if job.get("venue") == "local":
        return None, None
    declared = parse_results(job)
    if declared is not None:
        if declared.get("route") == "pull":
            return {"route": "pull"}, "declared"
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
    return None, None


# The origin read's git ssh wiring, carried explicitly
# (the push cure's species, fire side): the heads leg's
# ls-remote rides ssh for a registry clone URL, and its
# wiring cannot be the firing process's ambient git
# config — an agent shell carries the machine's wiring
# in its global git config, the scheduler server process
# does not, and a bare ls-remote there dies on strict
# host-key verification and refuses every results-gated
# fire closed. The wiring is resolved from the machine's
# standing key home (the workspace key directory — the
# owner's key-home ruling: the workspace keys, never the
# per-user ssh directory), overridable by the
# VENUE_GIT_KEY_HOME env var, in the plant's own form:
# the machine key file and the pinned hosts file,
# IdentitiesOnly, strict checking. The two file
# names are instance bindings, never literals here:
# the VENUE_GIT_KEY_FILE / VENUE_GIT_HOSTS_FILE env
# vars name them, with generic defaults.
# An ssh-form remote whose wiring half is absent fails
# the read named, below; a local-path or https remote
# needs no wiring and rides bare, as the read always has.
# One rewrite stands between the registry URL and the
# transport git chooses: the machine's global config
# rewrites https://github.com/ to git@github.com: (the
# plant's insteadOf), so a registry https URL is an ssh
# remote for wiring purposes — deciding on the raw
# string rides bare into a stale ambient GIT_SSH_COMMAND
# (the ops route carries one pointing at the per-user
# ssh directory, whose known-hosts holds no github.com)
# and dies on strict host-key verification. The
# effective-URL read below closes that hole: the
# wiring decision is made on the URL git will reach,
# and the pinned command overrides the ambient one.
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


def _git_ssh_command(url) -> "tuple[str | None, str | None]":
    """The GIT_SSH_COMMAND an origin read of url rides:
    (command, None) for an ssh-form remote with its
    wiring standing; (None, None) when the remote needs
    no wiring; (None, error) naming the absent half when
    an ssh-form remote's wiring does not stand — the
    read fails named, never on ambient wiring and never
    with a raw ssh error as its face. Ssh-form is judged
    on the effective URL (_effective_url): a registry
    https URL the machine rewrites to ssh is an ssh
    remote, and its read rides the pinned command —
    which overrides a stale ambient GIT_SSH_COMMAND —
    rather than riding bare into strict host-key
    verification."""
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
    a refusal's material, never a guess. The read carries
    its git ssh wiring explicitly (see _git_ssh_command):
    the firing process's ambient wiring is not the
    contract, in either direction."""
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
    count it would make stays within the cap, and refuses
    past it, naming both counts."""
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
# pipeline/platform/state of the checkout this venue
# tree stands in — resolved env-first: STARTER_DENYLIST_FILE
# names the platform list (the gate's own seam), and
# VENUE_DENYLIST_DIR names the whole state directory (the
# relocated-tree and specimen seam). The matcher is the
# gate's one home, pipeline/gate/denylist_match, loaded
# by path from this module's own tree; a tree without it
# provisions nothing. A scan names only the file it hit
# and the list that banned it — the literal itself never
# enters a record, a refusal, or a log.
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
    (denylist.repo.txt) beside it. Files that do not
    stand provision nothing; an empty result is the
    unprovisioned face the two legs treat differently
    (the fire leg passes — the repo gate's scanner is the
    manifest-commit leg — and the payload leg refuses,
    fail-closed, in the workhorse form)."""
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
    on the branch — carrying a provisioned banned
    literal refuses the fire, named by file and list,
    never by the literal. The caller binds the leg
    only when the resolved destination is this
    checkout's own repo; the scan surface is the
    authored face, never the resolved declaration —
    the resolved repo key is the machinery's own
    runtime data (the record it stamps is untracked
    state), and the repo layer bans repo names exactly
    as tracked literals, so a resolved key would
    convict every home-bound fire. The rest of the
    manifest (caller attribution, args, uploads) is
    the job's substance, whose leg is the repo gate's
    scanner at commit, not the fire's. Unprovisioned
    lists pass here — the payload leg below is the
    fail-closed one — so a tree without provisioning
    fires as it always has, while a provisioned tree
    can never fire the exposure that reached origin
    unscanned."""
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
    scanned (no list provisioned) does not land either —
    an unprovisioned denylist is an error, never a silent
    skip, in the workhorse form. files is a list of
    (path, bytes); bytes are read as latin-1 lines so
    binary payloads scan on the same substring semantics.
    Returns the refusal naming the file and the list, or
    None when every file is clean."""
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
    chain, the results face's denylist verdict (bound
    only when the resolved destination is this
    checkout's own repo), the registry key's resolution,
    and the branch's standing against the cap, read
    from origin at fire time. A defect refuses in
    seconds, naming itself; a fire never discovers one
    minutes in, holding a session. Returns the first
    refusal, or None when the fire's results face is
    dispatchable."""
    err = results_error(job)
    if err is not None:
        return err
    if job.get("venue") == "local":
        return None
    declared = parse_results(job)
    if declared is not None and declared.get("route") == "pull":
        # The declared-pull form resolves on its face: no
        # home, no heads read, no cap — nothing is
        # published for the run, so nothing stands to
        # verify.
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
            f"results: the manifest declares no results branch and no program default stands "
            f"for {program} — name results {{branch}} on the manifest (its repo resolves "
            "from the job's home repo in the repos registry), declare the pull route "
            "itself (results {route: \"pull\"}), or stand the program default in the "
            "repos registry; the pull form is never taken undeclared"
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
    spec from the record, so the push leg's material is
    fixed at claim, as the transport stamp's is). This
    stamp writes the branch form; the declared-pull form
    stamps through stamp_results_pull."""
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
    # staged outputs against the lists standing on the
    # session before the push may land.
    try:
        from .foundation import REPO as _venue_repo
    except Exception:  # noqa: BLE001 — no foundation seam: the leg binds, fail-closed
        _venue_repo = None
    rec["results"]["push_spec"]["denylist_binds"] = denylist_leg_binds(rec["results"], _venue_repo)


def stamp_results_pull(rec, source) -> None:
    """Stamp the record's results face at claim for the
    declared-pull form: route "pull" and the declaration's
    source, and nothing else — no repo, no branch, and no
    push_spec, so the launch stamp carries no venue-side
    publisher for the run (execute reads the push_spec
    alone) and no results branch is ever created for it.
    The finalize collects the run's outputs through the
    standing pull into the local results store."""
    rec["results"] = {"route": "pull", "source": source}


def denylist_leg_binds(stamp, venue_repo) -> bool:
    """Whether the payload denylist legs bind a run with
    this results stamp: the legs guard the home repo's
    origin, so the leg binds when the run's stamped
    destination is the checkout's own repo (the home the
    untracked registry resolves), and does not bind a
    foreign program's payload bound for its own repo's
    origin — that repo's gate is its law. The registry
    seam is read at call time; where the seam does not
    stand, or the stamp names no resolvable destination,
    the leg binds (the fail-closed default). One home
    for the test: the settle leg (results_verify) and
    the claim stamp (stamp_results, for the venue-side
    publish leg) both read it here."""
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
    declared-pull form (a stamp carrying route "pull",
    stamped at claim from the manifest's own declaration)
    and the pre-ruling fired class (PRE_RULING_FIRED_CLASS)
    — a record with no results stamp, formed and fired
    before the form landed, whose collection completes
    under the standing pull it was fired in. The collector
    keys on this face alone."""
    stamp = rec.get("results")
    if isinstance(stamp, dict) and stamp.get("route") == "branch":
        return "branch"
    return "pull"
