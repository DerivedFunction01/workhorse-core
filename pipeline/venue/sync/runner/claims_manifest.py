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
import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
MANIFEST_READ_BACKOFF_S = (2, 5)


class ManifestUnreadable(Exception):
    """The job manifest could not be read within the bounded
    retries: `missing` when the file never appeared (the
    fire's usage refusal), else it stood but stayed
    """

    def __init__(self, path, face, missing):
        super().__init__(f"job manifest {path}: {face} (after {tunables.value("manifest_read_attempts")} read attempts)")
        self.path = path
        self.face = face
        self.missing = missing


class JobDiverged(ManifestUnreadable):
    """The job's tracked files diverge from their committed
    state, so the load refuses and no dispatch proceeds:
    the runner executes a job's files from the checkout,
    """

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
    """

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
    """
    marker = f"/jobs/{job_name}/"
    idx = path.find(marker)
    if idx < 0:
        return None
    return path[idx + len(marker):]


def _declared_job_files(job):
    """The job-directory files a dispatch sends to
    execution, in job-relative terms, from the normalized
    manifest: the script (the standing default run.sh
    """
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
    """
    job_dir = Path(manifest_path).parent
    # The git read rides the real stdlib module, imported
    # at call time: this module's subprocess global is a
    # faked seam in the claim harnesses (the daemon spawn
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
    """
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
    """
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
    """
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
    """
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
    """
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
    """
    face = "missing"
    missing = True
    for attempt in range(tunables.value("manifest_read_attempts")):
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
