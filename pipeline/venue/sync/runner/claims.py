#!/usr/bin/env python3
"""Single-flight claims: one run id, one execution.

The twin-execution root (diagnosed from the Steam battery
record): a daemonized fire's claim landed AFTER the parent's
bounded wait had already declared it dead, and a lane
resuming the "dead" id relaunched it — two executions sharing
one run id and every piece of fixed per-mode session state
the payload keyed on it. The cure removes both faces:

- The daemonize PARENT claims the record itself, before it
  spawns the child, in a dedicated "claiming" state carrying
  a claim deadline. The record is pollable from the instant
  the parent prints the id — no window in which a launched
  run has no record, no "unconfirmed" verdict to misread as
  dead. The child ADOPTS its pre-claimed record instead.
- A resume keys on state. A record whose execution may still
  be alive — a claiming record whose loss is not decidable,
  or any non-terminal record whose launch was confirmed — is
  ATTACHED (the resume reports the live state and exits),
  never relaunched. A takeover is permitted only when the
  claim is decidable as lost: the deadline has passed AND
  the claimed child pid is provably dead. The takeover
  stamps itself, so the history shows both claims.
"""

import json
import os
import posixpath
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

from .foundation import REPO, RUNS, epoch, now
from .manifest_form import form_error as _manifest_form_error, inject_form_defaults
from .manifest_shape import form_local_entries, manifest_base, manifest_entry_path, normalize_manifest, parse_transport, preflight_error, script_field_error, seal_entry_for
from .placement_preclaim import placement_preclaim_refusal
from .records import claim_first_save, load_run_record, mark_terminal, save_record, venue_write_off_s
from .results_preclaim import results_preclaim_error
from .union_form import union_form as _union_form

CLAIM_DEADLINE_S = 180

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


def option_like_refusal(job_name, resume) -> "str | None":
    """The refusal message for an option-like job name or
    resume id, or None when both names are clean. A token
    beginning with "-" in a name position is a flag consumed
    as a value by a misparsed invocation — `--resume
    --detach` claimed a run record named --detach, and a
    --session record stood beside it (both
    quarantined by hand after days in results/runs/) — so
    the refusal fires at parse, before any record is
    written: no launch may claim an id that parses as an
    option, at creation or at resume."""
    if isinstance(job_name, str) and job_name.startswith("-"):
        return f"refusing option-like job name {job_name!r}: a flag was consumed as the job name"
    if isinstance(resume, str) and resume.startswith("-"):
        return f"refusing option-like run id {resume!r} for --resume: a flag was consumed as the run id"
    return None


def pid_alive(pid) -> bool:
    """True when pid names a live process. A pid we cannot
    signal for permission still exists; a missing or malformed
    pid is not evidence of life."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def pre_claim(job_name: str, run_id: str, shape_id, caller, venue=None) -> dict:
    """The daemonize parent's first save: claim the minted id
    in the claiming state and return the record as claimed
    (its run_id carries any collision suffix). Raises on a
    failed claim — the parent then spawns nothing.

    The venue, when the parent passes one, is the kind its
    manifest resolution decided (entry_dispatch.resolve_job):
    it is stamped here because the record machinery's own
    default is this package's kind (records._prepare's
    setdefault over the lease foundation's VENUE) — a local
    job's daemonize claim stood stamped "colab" that way
    (the peel4 specimen)."""
    born = now()
    deadline = datetime.now(timezone.utc) + timedelta(seconds=CLAIM_DEADLINE_S)
    # Claim-to-advance binding (consolidation C2): beside
    # the claim's own decidability deadline, the claim
    # carries the launch-confirmation deadline priced
    # from the venue type's write-off clock (records
    # .venue_write_off_s over the claimed venue kind);
    # settle_expired_claim is its settle.
    advance_s = venue_write_off_s(venue)
    advance = datetime.now(timezone.utc) + timedelta(seconds=advance_s)
    rec = {
        "run_id": run_id,
        "job": job_name,
        "shape": shape_id,
        "state": "claiming",
        "started_at": born,
        "resumed": False,
        "claim_by": "daemonize-parent",
        "birth_form": "daemonize",
        "claim_deadline": deadline.isoformat(),
        "advance_deadline": advance.isoformat(),
        "advance_deadline_s": advance_s,
    }
    if caller:
        rec["caller"] = caller
    if venue:
        rec["venue"] = venue
    claim_first_save(rec)
    return rec


def claim_lost(rec: dict) -> bool:
    """A claiming record is decidable as lost only when its
    deadline has passed AND its child pid is provably dead.
    Either fact alone leaves the claim undecided — a slow
    claim is not a dead one."""
    if rec.get("state") != "claiming":
        return False
    deadline = epoch(rec.get("claim_deadline"))
    if deadline is None or time.time() <= deadline:
        return False
    return not pid_alive(rec.get("daemon_child_pid"))


def claim_advance_expired(rec: dict, *, at_epoch: "float | None" = None) -> bool:
    """The claim-to-advance test (consolidation C2): a
    non-terminal record in a pre-launch state whose
    launch-confirmation deadline (advance_deadline,
    priced at the claim from the venue type's write-off
    clock; a pre-cure claim reads on its claim_deadline
    plus that clock) has passed, whose launch never
    began or confirmed, whose claimant shows no advance
    inside the window (no launch-window heartbeat after
    the claim), and whose claimant is decidable as dead
    — its driver pid (daemon child, else birth pid)
    provably dead, or no claimant pid stamped at all
    (the stillborn claim: a claim sidecar frozen at
    claiming whose claimant never stamped a pid). A
    live claimant pid is an advance heartbeat in
    itself and never expires, at any age."""
    if rec.get("state") not in ("claiming", "starting"):
        return False
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return False
    if at_epoch is None:
        at_epoch = time.time()
    deadline = epoch(rec.get("advance_deadline"))
    if deadline is None:
        claimed = epoch(rec.get("claim_deadline")) or epoch(rec.get("started_at"))
        deadline = claimed + venue_write_off_s(rec.get("venue")) if claimed else None
    if deadline is None or at_epoch <= deadline:
        return False
    window = epoch(rec.get("launch_window_at"))
    if window is not None and window > deadline - venue_write_off_s(rec.get("venue")):
        return False
    pid = rec.get("daemon_child_pid")
    if pid is None:
        pid = rec.get("birth_pid")
    if pid is None:
        return True
    return not pid_alive(pid)


def settle_expired_claim(rec: dict, *, at_epoch: "float | None" = None,
                         mark=None) -> "dict | None":
    """The expired claim's self-settle: the record
    terminalizes failed — its outcome class derives
    dispatch-blocked (no launch evidence stands) —
    with the claimant death face named (the claimant
    pid, or its absence) and the deadline it missed.
    Returns the finding, or None when the claim has
    not expired. mark is injectable for the suites."""
    if not claim_advance_expired(rec, at_epoch=at_epoch):
        return None
    mark = mark if mark is not None else mark_terminal
    pid = rec.get("daemon_child_pid")
    if pid is None:
        pid = rec.get("birth_pid")
    face = f"claimant pid {pid} dead" if pid is not None else "no claimant pid ever stamped (stillborn claim)"
    mark(
        rec,
        "failed",
        launch_lost=True,
        error=(
            f"record still '{rec.get('state')}' past its launch-confirmation "
            f"deadline ({rec.get('advance_deadline') or rec.get('claim_deadline')}): "
            f"the claimant never advanced it — {face}; the claim self-terminalizes "
            f"as dispatch-blocked; relaunch with --resume {rec.get('run_id')} to retry"
        ),
    )
    return {"run_id": rec.get("run_id"), "job": rec.get("job"),
            "action": "marked failed (dispatch-blocked): claim-to-advance deadline passed with the claimant silent; relaunch with --resume RUN_ID"}


def settle_expired_claims() -> list:
    """The closing pass over the record store, the
    daemon-orphan pass's sibling: every pre-launch
    record its claim-to-advance deadline decides as
    expired terminalizes through settle_expired_claim.
    Per-record non-raising, like every closing pass."""
    findings = []
    if not RUNS.exists():
        return findings
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") not in ("claiming", "starting"):
            continue
        try:
            finding = settle_expired_claim(rec)
            if finding is not None:
                findings.append(finding)
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    # Stillborn claim sidecars: a claim that never became
    # a record (the .claim-<pid> staging file frozen at
    # claiming) carries no record to settle — it is
    # named here and removed, so the id is free and the
    # pass does not re-report it forever.
    for f in sorted(RUNS.glob(".*.json.claim-*")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") == "claiming" and claim_advance_expired(rec):
            findings.append({"run_id": rec.get("run_id"), "job": rec.get("job"),
                             "action": "stillborn claim sidecar removed: claim-to-advance deadline passed with no claimant pid stamped"})
            f.unlink(missing_ok=True)
    return findings


def daemon_orphan(rec: dict) -> bool:
    """A daemonized launch whose driver is decidable as dead
    before its launch began: the record carries
    its daemon child's pid as the driver stamp, the launch
    never began (no launch_at — the stamp the launch exec's
    own save writes), and the pid is provably dead. A claiming
    record keys on the claim's own lost test (deadline passed
    AND pid dead — claim_lost); a starting record on
    the dead pid alone, because the daemon child IS the
    launcher: dead, it launches nothing, at any record age.
    A live pid is never an orphan — a daemon queued behind
    the session launch lock sits in "starting" with its pid
    alive, healthy at any age — and the stamp follows the
    driver (a resume re-stamps it, by takeover or in place),
    so the test always names the process currently driving
    the run."""
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return False
    if rec.get("daemon_child_pid") is None:
        return False
    if rec.get("state") == "claiming":
        return claim_lost(rec)
    return not pid_alive(rec.get("daemon_child_pid"))


def attach_verdict(rec: dict):
    """None when a resume may proceed (terminal record, a
    decidable-lost claim, or an unconfirmed non-terminal
    record — the re-drive case); otherwise a dict describing
    the live execution the resume attaches to."""
    state = rec.get("state")
    if state == "claiming":
        if claim_lost(rec):
            return None
        return {"attached": True, "state": state, "reason": "claim-outstanding"}
    if state in ("starting", "running", "polling") and rec.get("launch_confirmed_at"):
        return {"attached": True, "state": state, "reason": "launch-confirmed", "collect_via": "--poll"}
    return None


def spawn_daemon(job_name: str, args: list, manifest_path, venue=None) -> tuple[str, str]:
    """The daemonize parent's act: pre-claim the minted id,
    spawn the child in its own session with stdio on the run's
    daemon log, stamp the child's pid onto the claim, and
    return (claimed_id, log_path). A failed pre-claim raises —
    the parent then spawns nothing, so no execution ever
    exists without its record already on disk. The manifest
    is validated BEFORE the claim, through the same verdicts
    the attached flow runs at its load point (load_manifest,
    then the manifest_shape preflight pass: the shape
    verdicts, the script field, the declared files' presence,
    the branch pin's resolution): a manifest that cannot be
    read or is shape-invalid dooms the child at its own load
    or shape check, and either death, claimed first, would
    leave a record reading launch-lost over a run that never
    launched (the specimen-critic-gate specimen) — refusing
    here, named, with no record written, is the honest
    fire-time form of both deaths. The placement verdict
    composes here on the same terms (placement_preclaim),
    one seam later: the child's placement leg stands past
    the point its pre-claim is adopted, so a refusal-grade
    verdict met there strands the claim, and the child's leg
    remains the fire-time read for a fire that passes. The
    grouped (union) and sealed forms settle here exactly as
    the attached pass settles them: a register hit or the
    invocation's union tokens re-base the manifest's entries
    to their manifest-local names before the pass, and a
    sealed job's script presence reads its blob; a plain
    manifest never re-bases. The venue rides to the pre-claim
    so the claimed record carries the job's kind, not the
    record machinery's default."""
    job = load_manifest(manifest_path)
    seal_entry = seal_entry_for(job_name, REPO)
    if seal_entry is not None or _union_form(args):
        form_local_entries(
            job, Path(manifest_path).parent, sealed=seal_entry is not None
        )
    transport = parse_transport(job)
    pin_err = results_preclaim_error(job, args, transport, repo=REPO)
    script = job.get("script")
    script_path = manifest_entry_path(job, script, venue_root=REPO) if isinstance(script, str) and script else None
    if seal_entry is not None and isinstance(script, str) and script:
        script_path = Path(manifest_path).parent / (Path(script).name + ".sealed")
    # Job-form admission, in the attached pass's own order
    # (dispatch's admission): the form contract's defaults
    # are injected first, then its verdict enters the
    # preflight as a settled string. Without the verdict
    # here a form-invalid manifest claimed first and died
    # in its child on the same verdict — the record stood
    # in "claiming" over a run that never launched (the
    # footprint-less replacement fires' claim-seam deaths).
    inject_form_defaults(job)
    shape_err = preflight_error(
        job,
        script_path=script_path,
        uploads_base=manifest_base(job, REPO),
        shape_error=script_field_error(job),
        pin_error=pin_err,
        form_error=_manifest_form_error(job, job_name),
        sealed_files={f["name"] for f in seal_entry["files"]} if seal_entry else (),
    )
    if shape_err:
        raise ValueError(f"job manifest {manifest_path}: {shape_err}")
    # Repeat-failure leg (repeatcheck.dispatch_gate): a
    # daemonized fire is claimed by this parent BEFORE the
    # child exists, so the conviction check runs here —
    # a convicted fire refuses named, with no claim
    # written, instead of the child discovering the
    # refusal standing over an already-born record. The
    # child's own dispatch gate remains the backstop for
    # the non-daemon forms. A resume never reaches this
    # function (a fresh-launch form only), so no
    # continuation is read as a re-fire.
    from . import repeatcheck as _repeatcheck
    from .foundation import lease as _lease

    _extra_args = []
    _repeat_override = None
    for _i, _a in enumerate(args):
        if _a == "--":
            # Everything after -- is the job's own argv
            # (dispatch's extraction idiom).
            _extra_args = args[_i + 1:]
            break
        if _a == "--repeat-override" and _i + 1 < len(args):
            # The fire's presented override (dispatch's own
            # extraction): the parent's gate below must
            # receive it — without the forward, the flag
            # reached only the child's gate, which a
            # convicted fire never lives to see (the
            # daemonize form's override path inert; the
            # d1 re-fire specimen proceeded only on a
            # journaled store grant).
            _repeat_override = args[_i + 1]
    _repeat_block = None
    if _lease is not None:
        _cfg = _lease.load_config(REPO)
        if isinstance(_cfg, dict):
            _repeat_block = _cfg.get("repeat_refusal")
    _verdict, _override, _refusal = _repeatcheck.dispatch_gate(
        job_name,
        {**job, "extra_args": _extra_args},
        runs_dir=RUNS,
        config=_repeat_block if isinstance(_repeat_block, dict) else None,
        target_venue=venue,
        override_reason=_repeat_override,
    )
    if _refusal is not None:
        raise ValueError(_refusal)
    # Placement, composed before the claim on dispatch's
    # own terms (placement_preclaim): a refusal-grade
    # verdict met in the child strands this parent's claim,
    # so the face composes here, refusing named.
    placement_refusal = placement_preclaim_refusal(job_name, args, repo=REPO, runs_dir=RUNS, venue=venue)
    if placement_refusal is not None:
        raise ValueError(placement_refusal)
    minted = f"{job_name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    rec = pre_claim(job_name, minted, None, None, venue=venue)
    claimed = rec["run_id"]
    log_path = RUNS.parent / f"{claimed}.daemon.log"
    child_env = dict(os.environ)
    child_env["VENUE_RUN_ID"] = claimed
    child_env["VENUE_RUN_DAEMON_CHILD"] = "1"
    child_args = [a for a in args if a != "--daemonize"]
    with open(log_path, "w") as log_fh:
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "bin" / "venue-run"), *child_args],
            stdout=log_fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True, cwd=str(REPO), env=child_env)
    rec["daemon_child_pid"] = proc.pid
    _stamp_birth_boot(rec)
    save_record(rec)
    return claimed, str(log_path)


def adopt(run_id: str, shape_id):
    """A daemonized child adopts its parent's pre-claim:
    the record moved to "starting", or None when no
    pre-claim stands (the caller claims for itself, as a
    self-minted launch does)."""
    prior = load_run_record(run_id)
    if prior is None or prior.get("state") != "claiming" or prior.get("claim_by") != "daemonize-parent":
        return None
    prior.update(state="starting", claim_adopted_at=now())
    prior.setdefault("shape", shape_id)
    return prior


def adopt_held(run_id: str):
    """A held fire's child adopts the held record its
    parent verified (held-state plan, step 2): returns the
    record standing held, or None when no held record
    stands under the id — None names a state change since
    the verification, and the caller proceeds on the
    record it loaded. The record does not move: the
    adoption's fire-time re-read decides whether it
    proceeds or re-holds."""
    prior = load_run_record(run_id)
    if prior is None or prior.get("state") != "held":
        return None
    return prior


def _stamp_birth_boot(rec: dict) -> None:
    """Stamp the record with its daemon driver's birth boot
    (the environment-kill face of the daemon-orphan settle):
    the one stamp both driver births write — spawn_daemon
    beside the pid stamp, stamp_takeover where it moves.
    An unbootable read stamps nothing, and an unstamped
    record never reaches the settle's boot read."""
    from .foundation import boot_id

    if (boot := boot_id()) is not None:
        rec["daemon_boot_id"] = boot


def stamp_takeover(rec: dict) -> None:
    """Mark a resume's takeover of a decidable-lost claim, so
    the record carries both claims' facts. The driver stamp
    moves to the taking-over process: daemon_child_pid names
    the run's current driver wherever a reader asks whether
    that driver still lives — a dead predecessor's pid would
    read as a dead driver for a run now driven live."""
    rec.update(claim_takeover_at=now(), claim_takeover_from=rec.get("daemon_child_pid"))
    rec["daemon_child_pid"] = os.getpid()
    _stamp_birth_boot(rec)


# The daemon-orphan settle and its closing pass live in
# driver_face, with the driver face they read (the
# corroboration the pid verdict alone never carried);
# re-exported here so every standing importer resolves
# the names exactly as before. The import rides the
# file's end: driver_face reads this module's predicates
# at call time, and the names it re-exports are its own.
from .driver_face import settle_daemon_orphan, settle_daemon_orphans  # noqa: E402,F401
