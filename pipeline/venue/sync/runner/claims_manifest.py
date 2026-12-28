#!/usr/bin/env python3
"""The manifest read half of the claims module:
manifest loading with its torn-read retries, the
divergence read, and the sealed-tree verification.
claims.py re-exports the public names."""

import json
import posixpath
import subprocess
import time
from pathlib import Path

# REPO is bound by claims at its load (the seam the
# harness-loaded claims module refreshes per load);
# this module reads it as a module global at call time.
REPO = None
from .manifest_shape import normalize_manifest, seal_entry_for


# The manifest read: a job manifest is written by tooling
# outside the runner, through channels whose landing a
# reader can race — a staged write's rename, a shell write
# still flushing under the flap — so the file observed at
# load can read empty or torn. The daemon child died on
# exactly that with a raw JSONDecodeError at the load and
# its record read launch-lost. The read therefore retries
# on the sessions form (bounded attempts, a backoff ladder)
# and exhaustion raises ManifestUnreadable naming the path
# and the last face — honest and decidable, never a bare
# traceback. A durably empty manifest still refuses: no
# reader can resurrect content that never landed — but it
# refuses NAMED, at the daemonize parent before any claim
# is written (spawn_daemon validates through this same
# load) or at the child before any session work.
MANIFEST_READ_ATTEMPTS = 3
MANIFEST_READ_BACKOFF_S = (2, 5)


class ManifestUnreadable(Exception):
    """The job manifest could not be read within the bounded
    retries: `missing` when the file never appeared (the
    fire's usage refusal), else it stood but stayed
    unreadable, empty, or unparseable."""

    def __init__(self, path, face, missing):
        super().__init__(f"job manifest {path}: {face} (after {MANIFEST_READ_ATTEMPTS} read attempts)")
        self.path = path
        self.face = face
        self.missing = missing


class JobDiverged(ManifestUnreadable):
    """The job's tracked files diverge from their committed
    state, so the load refuses and no dispatch proceeds:
    the runner executes a job's files from the checkout,
    so checkout edits to a committed job would otherwise
    reach the venue silently, wearing the committed job's
    name (the union-gate specimen: three dispatches ran a
    baked instance standing over the generic job's tracked
    run.sh). A ManifestUnreadable subclass only so every
    standing load-refusal catch (the entries', the
    envelope and shard seams') serves it unchanged;
    `missing` is False — the manifest read fine; the
    directory around it is what diverged."""

    def __init__(self, manifest_path, diverged):
        self.diverged = diverged
        listing = ", ".join(f"{name} ({state})" for name, state in diverged)
        job_name = Path(manifest_path).parent.name
        Exception.__init__(
            self,
            f"job {job_name}: tracked job files diverge from their "
            f"committed state: {listing} — refusing dispatch; restore "
            f"the committed files or commit the change",
        )
        self.path = manifest_path
        self.face = "diverged"
        self.missing = False


class JobUnsealed(ManifestUnreadable):
    """An untracked job's scripts stand in readable
    plaintext in the served tree, so the load refuses and
    no dispatch proceeds: the population rule the venue
    gate pins (test_sealed_jobs) — an untracked local
    job's scripts seal (the plaintext leaves the tree),
    an untracked colab job's scripts carry no read
    permission. Tracked files are the repo's own source
    form and stand outside the population; a job in the
    sealed register is the seal machinery's jurisdiction,
    not this guard's. A ManifestUnreadable subclass for
    the same reason JobDiverged is: every standing
    load-refusal catch serves it unchanged; `missing` is
    False — the manifest read fine; the scripts standing
    beside it are the refusal."""

    def __init__(self, manifest_path, kind, unsealed):
        self.unsealed = unsealed
        listing = ", ".join(unsealed)
        job_name = Path(manifest_path).parent.name
        if kind == "colab":
            text = (
                f"job {job_name}: untracked job scripts readable in "
                f"plaintext form: {listing} — refusing dispatch; strip "
                f"its read permission (chmod a-r) or commit the files"
            )
        else:
            text = (
                f"job {job_name}: untracked job scripts in plaintext "
                f"form: {listing} — refusing dispatch; seal it — "
                f"bin/venue-run --seal {job_name}"
            )
        Exception.__init__(self, text)
        self.path = manifest_path
        self.face = "unsealed"
        self.missing = False


# The tracked-state guard's git read: one scoped status
# call over the job directory, in the package's standing
# local-git form (local_union.clone_src's untimed read —
# a timed subprocess inside the load would poll through
# time.sleep and pollute the retry ladder's evidence).
# A read that cannot verdict — outside any git worktree,
# git absent, the call failed — proves no divergence and
# refuses nothing: the guard fires on proven divergence
# only, never on an unreadable state.


def _status_state_word(xy):
    """One porcelain status pair in operator words: the
    coarsest true description of how the file's working
    state differs from its committed state."""
    if "U" in xy:
        return "unmerged"
    if "D" in xy:
        return "deleted"
    if "R" in xy:
        return "renamed"
    if "C" in xy:
        return "copied"
    if "A" in xy:
        return "staged, not committed"
    if "M" in xy or "T" in xy:
        return "modified"
    return "changed"


def _job_relative(path, job_name):
    """A repo-root-relative status path in job-directory
    terms: the tail after the job's own /jobs/<name>/
    segment (the empty string for the collapsed
    untracked-directory entry — the directory itself), or
    None when the path does not pass through the job's
    segment at all."""
    marker = f"/jobs/{job_name}/"
    idx = path.find(marker)
    if idx < 0:
        return None
    return path[idx + len(marker):]


def _declared_job_files(job):
    """The job-directory files a dispatch sends to
    execution, in job-relative terms, from the normalized
    manifest: the script (the standing default run.sh
    when the manifest names none) and the declared
    uploads — the staged bytes are all that ship, so an
    undeclared sibling never reaches the run. Entries
    naming files outside the job directory (an escape or
    an absolute path) are not the job's own files and
    never enter the set."""
    names = set()
    script = job.get("script")
    candidates = [script if isinstance(script, str) and script else "run.sh"]
    uploads = job.get("uploads")
    if isinstance(uploads, list):
        candidates.extend(e for e in uploads if isinstance(e, str))
    for entry in candidates:
        if Path(entry).is_absolute():
            continue
        rel = posixpath.normpath(entry)
        if rel == ".." or rel.startswith("../"):
            continue
        names.add(rel)
    return names


def _status_fields(manifest_path):
    """The job directory's git status as the raw
    NUL-separated porcelain fields, or None when the read
    cannot verdict (see the git-read note above): the one
    scoped status call both load guards read."""
    job_dir = Path(manifest_path).parent
    # The git read rides the real stdlib module, imported
    # at call time: this module's subprocess global is a
    # faked seam in the claim harnesses (the daemon spawn
    # surface), and the guard's channel read is not part
    # of the surface they fake — a namespace without run
    # or TimeoutExpired must not reach it (the registry
    # seam in spawn_daemon binds at call time for the
    # same reason).
    import subprocess as real_subprocess

    try:
        proc = real_subprocess.run(
            ["git", "-C", str(job_dir), "status", "--porcelain=v1", "-z", "--", "."],
            capture_output=True)
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "surrogateescape").split("\0")


def _parse_status(fields, job_name):
    """The status fields in guard terms: the diverged
    (job-relative name, state) pairs, the untracked names
    (job-relative; the empty string for a collapsed
    untracked directory, None for a path outside the
    job's segment), and the set of every job-relative
    name the call names."""
    diverged = []
    untracked = []
    named = set()
    i = 0
    while i < len(fields):
        field = fields[i]
        i += 1
        if len(field) < 4:
            continue
        xy, path = field[:2], field[3:]
        if xy[0] in "RC" or xy[1] in "RC":
            # A rename/copy entry's source path rides as
            # its own field after the destination's.
            i += 1
        rel = _job_relative(path, job_name)
        if rel is not None:
            named.add(rel)
        if xy == "??":
            untracked.append(rel)
            continue
        if xy == "!!":
            continue
        diverged.append((rel if rel is not None else path, _status_state_word(xy)))
    return diverged, untracked, named


def _diverged_from(manifest_path, job, diverged, untracked, named):
    """The untracked leg of the tracked-state guard over
    a parsed status (the full statement is
    diverged_job_files' docstring)."""
    job_dir = Path(manifest_path).parent
    if "job.json" not in untracked:
        declared = _declared_job_files(job)
        for rel in untracked:
            if not rel or rel not in declared:
                continue
            example = rel + ".example"
            if example not in named and (job_dir / example).is_file():
                # The provisioning form: a tracked
                # <name>.example seed, its instance
                # provisioned untracked by design.
                continue
            diverged.append((rel, "untracked — not in the committed job"))
    return diverged


def diverged_job_files(manifest_path, job):
    """The job directory's divergences from its committed
    state, as (job-relative name, state) pairs: every
    tracked file under the directory whose working state
    (staged or unstaged) differs from HEAD, plus — the
    untracked leg — an untracked file the manifest itself
    sends to execution (its script or a declared upload:
    staged_uploads ships it verbatim, so an uncommitted
    copy would reach the venue wearing the committed
    job's name). The provisioning exemption: a declared
    file whose <name>.example sibling stands tracked
    beside it is the repo's seeding form (the config
    pattern — a tracked example, a provisioned untracked
    instance; the gate-wrap example job's repo-url.txt is
    the standing specimen), not an uncommitted edit: the
    sibling's tracked standing reads from this same
    status call — a file the call never names, standing
    on disk, is tracked and clean, while an untracked or
    diverged sibling proves nothing and exempts nothing.
    An untracked job directory — the
    authoring flow, thousands of gate jobs — carries no
    committed state and diverges from nothing: its
    manifest standing untracked (or the directory
    collapsing to one untracked entry) disarms the
    untracked leg, and no tracked entries can stand under
    it. An empty result is also the verdict when no
    committed state can be read at all (see the git-read
    note above): the guard refuses on evidence, not on
    silence."""
    fields = _status_fields(manifest_path)
    if fields is None:
        return []
    diverged, untracked, named = _parse_status(
        fields, Path(manifest_path).parent.name)
    return _diverged_from(manifest_path, job, diverged, untracked, named)


def _tree_kind(manifest_path):
    """The adapter kind of the job tree this claims
    module serves (the foundation's REPO), when the
    manifest stands in one of its job trees —
    adapters/<kind>/jobs/<name> — else None. The seal
    guard polices the served tree's population (the
    register and key live in its var store; the
    population pin's census is that tree's tracked
    set); a manifest standing anywhere else is outside
    the population and verdicts nothing."""
    try:
        rel = Path(manifest_path).relative_to(REPO)
    except ValueError:
        return None
    parts = rel.parts
    if (len(parts) >= 3 and parts[0] == "adapters" and parts[2] == "jobs"
            and parts[1] in ("local", "colab")):
        return parts[1]
    return None


def _is_script(path):
    """The population pin's script test (test_sealed_jobs'
    own form) over a standing file: a .sh/.py suffix, or
    an extensionless file opening with a shebang. A
    sealed blob is never a script."""
    name = path.name
    if name.endswith(".sealed"):
        return False
    if name.endswith((".sh", ".py")):
        return True
    if "." in name:
        return False
    try:
        with open(path, "rb") as fh:
            return fh.read(2) == b"#!"
    except OSError:
        return False


def unsealed_job_files(manifest_path, job, untracked, named):
    """The served tree's unsealed-population offenders
    in one job directory, as job-relative names, over
    the tracked-state guard's parsed status (the same
    call: no second git read): the files the manifest
    itself sends to execution (the divergence guard's
    declared set) that stand in the directory as scripts
    in readable plaintext while untracked. Trackedness
    reads exactly as the tracked-state guard reads it —
    a file the status call names untracked (or a whole
    directory it collapses to one untracked entry) is
    untracked; a file it names otherwise is tracked; a
    file it never names, standing on disk, is tracked
    and clean. The colab form of the rule is the read
    permission: an untracked script whose read bits are
    stripped already stands in the cured form. A job in
    the sealed register is not this guard's to verdict —
    the seal machinery owns its refusals at the
    dispatch's open."""
    kind = _tree_kind(manifest_path)
    if kind is None:
        return []
    job_dir = Path(manifest_path).parent
    if seal_entry_for(job_dir.name, REPO) is not None:
        return []
    untracked_names = {rel for rel in untracked if rel}
    dir_untracked = "" in untracked or "job.json" in untracked_names
    offenders = []
    for rel in sorted(_declared_job_files(job)):
        path = job_dir / rel
        if not path.is_file() or not _is_script(path):
            continue
        if not (dir_untracked or rel in untracked_names):
            continue
        if kind == "colab" and not (path.stat().st_mode & 0o444):
            continue
        offenders.append(rel)
    return offenders


def load_manifest(manifest_path, *, check_tracked_state=True):
    """Read and parse the job manifest at manifest_path,
    retrying empty or torn reads on the bounded ladder;
    returns the manifest dict. Raises ManifestUnreadable
    on exhaustion. With check_tracked_state (the default,
    and the form every dispatch takes), a successful load
    also refuses a tracked job whose directory diverges
    from its committed state (JobDiverged,
    diverged_job_files) and an untracked job whose
    scripts stand in readable plaintext (JobUnsealed,
    unsealed_job_files): the load is the one point every
    dispatch passes, so the guards live here and no
    caller carries a copy. A read that executes nothing
    (the poll verb's load, collecting a run already
    launched) opts out of both guards by the one name —
    a job edited or sealed after its launch must not
    strand the run's collection."""
    face = "missing"
    missing = True
    for attempt in range(MANIFEST_READ_ATTEMPTS):
        if attempt:
            time.sleep(MANIFEST_READ_BACKOFF_S[min(attempt - 1, len(MANIFEST_READ_BACKOFF_S) - 1)])
        try:
            text = manifest_path.read_text()
        except OSError as exc:
            face = f"unreadable ({type(exc).__name__}: {exc})"[:160]
            missing = isinstance(exc, FileNotFoundError)
            continue
        if not text.strip():
            face, missing = "empty", False
            continue
        try:
            job = json.loads(text)
        except ValueError as exc:
            face, missing = f"unparseable ({exc})"[:160], False
            continue
        if not isinstance(job, dict):
            face, missing = f"not a JSON object ({type(job).__name__})", False
            continue
        # The one load point normalizes to the canonical
        # schema (manifest_shape.normalize_manifest): every
        # consumer downstream of any entry sees one shape.
        job = normalize_manifest(
            job, manifest_dir=Path(manifest_path).parent, venue_root=REPO
        )
        if check_tracked_state:
            fields = _status_fields(manifest_path)
            if fields is not None:
                diverged, untracked, named = _parse_status(
                    fields, Path(manifest_path).parent.name)
                diverged = _diverged_from(
                    manifest_path, job, diverged, untracked, named)
                if diverged:
                    raise JobDiverged(manifest_path, diverged)
                unsealed = unsealed_job_files(
                    manifest_path, job, untracked, named)
                if unsealed:
                    raise JobUnsealed(
                        manifest_path, _tree_kind(manifest_path), unsealed)
        return job
    raise ManifestUnreadable(manifest_path, face, missing)
