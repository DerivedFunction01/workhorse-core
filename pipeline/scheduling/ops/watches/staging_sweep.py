#!/usr/bin/env python3
"""Venue staging sweeper: reaps untracked per-run staging
artifacts in the venue tree once they pass the 1-hour
reconciliation window (the formation-clone sweep's window
and discipline, applied to the staging surfaces the clone
sweep does not cover).

Surfaces, all under the venue tree (pipeline/venue):

- var/ top-level FILES whose names carry a run stamp
  (reader scripts, planted readers, probe/spec/log
  one-offs of a fire). A file is a candidate when the run
  its name derives has a terminal record in the runner's
  record store, or when no record resolves and the name's
  stamp is older than 24 hours. The standing tools and
  state of var/ are never candidates: an explicit
  keep-list by name and pattern (route-check.py,
  payload-check.py, bind-probe.py, kit-github/, lease and
  binding state, *.env pins, the sampler's session files)
  is applied before any other test, and anything
  ambiguous is a guard-keep, never a reap.
- var/chunks/ entries (files or directories) whose names
  embed a run id whose record is terminal AND collected.
- *.tgz tarballs at the venue root whose names carry a
  stamp older than 24 hours that no non-terminal record
  names.

Out of scope entire: run records and results, collected
outputs, job definitions under adapters/, directories in
var/ other than the chunks surface, and any tracked
file. Candidates are verified untracked against git
(status porcelain plus the tracked index: a path the
index names is tracked and is kept; a path in neither is
untracked, ignored or not — the staging tree is untracked
by design).

A candidate (matching name, older than the window) is
still kept while either live-process marker stands:

- an open fd onto the path (the /proc scan: every
  /proc/<pid>/fd symlink target is resolved and compared);
- a non-terminal runner run record naming it (surfaces
  whose candidate derives a run id test that record
  directly; the tarball surface tests the candidate's
  name against every non-terminal record's text).

Age is computed from the name stamp, never from mtime
(mtime lies under copies); the stamp is the LAST strict
run stamp the name carries. A name carrying no valid
stamp is never a candidate — provenance before deletion
is the standing cleanup rule.

Speech: silent when nothing qualifies; one STAGING-SWEEP
line per reap (surface, path, age, bytes) and per
failure, and in dry-run mode one line per would-reap and
per guard-keep (a keep is not an act, so a real run stays
silent about it and simply re-examines it next cycle).
Exit codes: 0 = swept (or nothing to do); 3 = a root
could not be listed, the git probe failed, or a removal
failed (loud, the watches' convention). --dry-run lists
what a real run WOULD reap and removes nothing.

The argument surface parses through the unified argv
contract (pipeline/platform/argv.py): --dry-run is a
safety flag, honoured in either form (--dry-run,
--dry-run=<value> refuses — a boolean takes no value),
and an unknown or malformed token is a usage refusal
(exit 2), never a live sweep.

Stdlib only; paths derive from this file's location via
ops/paths.py. Tests inject fixture roots, a fixed now,
and fake probe results (or a fake proc root / results
dir / git runner); production reads the real roots,
/proc, the venue record store, and git.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import importlib.util as _importlib_util

_here = os.path.dirname(os.path.abspath(__file__))
_paths_spec = _importlib_util.spec_from_file_location(
    "ops_paths",
    next(_p for _p in (os.path.join(os.path.dirname(_here), "paths.py"),
                       os.path.join(_here, "paths.py"))
         if os.path.isfile(_p)))
paths = _importlib_util.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(paths)

# The unified argv contract home (pipeline/platform/argv.py),
# loaded by location under a private name — the tree's
# standing seam for platform modules (the stdlib owns the
# bare name `platform`). The path derives exactly as the
# paths spine derives PLATFORM_WRITER.
_argv_spec = _importlib_util.spec_from_file_location(
    "pipeline_platform_argv",
    os.path.join(os.path.dirname(paths.REPO_ROOT),
                 "platform", "argv.py"))
platform_argv = _importlib_util.module_from_spec(_argv_spec)
_argv_spec.loader.exec_module(platform_argv)

# The scheduling package's environment home
# (pipeline/scheduling/env.py), loaded by location
# under the same seam: every environment read in
# this script goes through its verbs.
_env_spec = _importlib_util.spec_from_file_location(
    "scheduling_env",
    os.path.join(os.path.dirname(paths.REPO_ROOT),
                 "scheduling", "env.py"))
env = _importlib_util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

DECLARATION = {
    "name": "staging-sweep",
    "summary": "reap untracked venue staging artifacts "
               "past the reconciliation window",
    "flags": {
        "dry-run": {"safety": True,
                    "help": "list what a real run would reap; "
                            "remove nothing"},
    },
    "verdict_codes": {"sweep-failed": 3},
}

WINDOW_SECS = int(env.get("STAGING_SWEEP_WINDOW_SECS", "3600"))
NORECORD_SECS = int(env.get("STAGING_SWEEP_NORECORD_SECS",
                                   "86400"))
PROC_ROOT = env.get("STAGING_SWEEP_PROC", "/proc")
_VENUE_ROOT = os.path.join(os.path.dirname(paths.REPO_ROOT), "venue")
VAR_DIR = env.get("STAGING_SWEEP_VAR",
                         os.path.join(_VENUE_ROOT, "var"))
CHUNKS_DIR = env.get("STAGING_SWEEP_CHUNKS",
                            os.path.join(VAR_DIR, "chunks"))
VENUE_DIR = env.get("STAGING_SWEEP_VENUE_ROOT", _VENUE_ROOT)
RESULTS_RUNS = env.get(
    "STAGING_SWEEP_RESULTS",
    os.path.join(_VENUE_ROOT, "results", "runs"))
GIT_ROOT = env.get(
    "STAGING_SWEEP_GIT_ROOT",
    os.path.dirname(os.path.dirname(_VENUE_ROOT)))

# The standing tools and state of var/: never candidates,
# matched by exact name or by pattern before any other
# test. Anything the sweep cannot classify falls to a
# guard-keep below, never to a reap.
KEEP_NAMES = frozenset({
    "route-check.py",
    "payload-check.py",
    "bind-probe.py",
})
KEEP_PATTERNS = tuple(re.compile(p) for p in (
    r"^kit-github(/|$)",
    r"^lease-.*\.jsonl?$",
    r"^binding-.*\.jsonl?$",
    r"^absent-.*\.json$",
    r"^.*\.env$",
    r"^\..*\.env$",
))


def _kept_by_list(name):
    if name in KEEP_NAMES:
        return True
    return any(p.match(name) for p in KEEP_PATTERNS)


_STAMP_RE = re.compile(r"\d{8}T\d{6}Z")
_DATE_RE = re.compile(r"\d{8}")


def _strict_stamp(text):
    """A strict UTC run stamp (yyyymmddThhmmssZ) parsed and
    round-tripped byte-for-byte, or None."""
    try:
        stamp = datetime.strptime(text, "%Y%m%dT%H%M%SZ")
    except ValueError:
        return None
    if stamp.strftime("%Y%m%dT%H%M%SZ") != text:
        return None
    return stamp.replace(tzinfo=timezone.utc)


def _strict_date(text):
    """A strict UTC calendar date (yyyymmdd) at midnight,
    parsed and round-tripped, or None."""
    try:
        stamp = datetime.strptime(text, "%Y%m%d")
    except ValueError:
        return None
    if stamp.strftime("%Y%m%d") != text:
        return None
    return stamp.replace(tzinfo=timezone.utc)


def name_stamps(name):
    """Every strict run stamp the name carries, as
    (end_offset, stamp) pairs in name order."""
    found = []
    for match in _STAMP_RE.finditer(name):
        stamp = _strict_stamp(match.group(0))
        if stamp is not None:
            found.append((match.end(), stamp))
    return found


def run_id_candidates(name, stamps):
    """The run ids a staging name can name, most specific
    first: the name's prefix ending at each stamp it
    carries, the same prefix with a leading reader prefix
    (read-) stripped, and — for the chunks surface's
    -out-<run id> form — the segment after the last -out-.
    """
    out = []
    for end, _stamp in stamps:
        prefix = name[:end]
        variants = [prefix]
        if prefix.startswith("read-"):
            variants.append(prefix[len("read-"):])
        if "-out-" in prefix:
            variants.append(prefix.rsplit("-out-", 1)[1])
        for variant in variants:
            if variant and variant not in out:
                out.append(variant)
    out.sort(key=len, reverse=True)
    return out


class RecordStore:
    """The runner's record store (results/runs/<run id>
    .json): a record is terminal while its
    terminal_event_at stands or its state stands in the
    terminal vocabulary (complete, failed, orphaned —
    the older record form carries the state without the
    stamp, and a collected record of that form is
    terminal in substance); collected while its
    collected_at stands. Any other state reads
    non-terminal — the safe direction for a state the
    vocabulary does not list. An unreadable record that
    exists is ambiguous and reads as a guard-keep, never
    as terminal."""

    TERMINAL_STATES = frozenset({"complete", "failed", "orphaned"})

    def __init__(self, runs_dir):
        self.runs_dir = runs_dir
        self._cache = {}

    def lookup(self, run_id):
        """(state, record): state is one of terminal,
        nonterminal, unreadable, absent."""
        if run_id in self._cache:
            return self._cache[run_id]
        path = os.path.join(self.runs_dir, run_id + ".json")
        if not os.path.isfile(path):
            result = ("absent", None)
        else:
            try:
                with open(path, encoding="utf-8") as fh:
                    record = json.load(fh)
            except (OSError, ValueError):
                result = ("unreadable", None)
            else:
                if isinstance(record, dict) and (
                        record.get("terminal_event_at")
                        or record.get("state")
                        in self.TERMINAL_STATES):
                    result = ("terminal", record)
                else:
                    result = ("nonterminal", record)
        self._cache[run_id] = result
        return result

    def resolve(self, candidates):
        """The first candidate (most specific first) whose
        record exists, as (run_id, state, record); absent
        when none resolves."""
        for run_id in candidates:
            state, record = self.lookup(run_id)
            if state != "absent":
                return run_id, state, record
        return None, "absent", None

    def nonterminal_texts(self):
        """The full text of every non-terminal record in
        the store (the tarball surface's naming guard)."""
        texts = []
        try:
            names = os.listdir(self.runs_dir)
        except OSError:
            return texts
        for name in sorted(names):
            if not name.endswith(".json"):
                continue
            state, _record = self.lookup(name[:-len(".json")])
            if state != "nonterminal":
                continue
            try:
                with open(os.path.join(self.runs_dir, name),
                          encoding="utf-8",
                          errors="replace") as fh:
                    texts.append(fh.read())
            except OSError:
                continue
        return texts


def fd_held_paths(proc_root):
    """Absolute paths held open by any live process: the
    resolved targets of every /proc/<pid>/fd symlink.
    Unreadable entries are skipped — a process exiting
    mid-scan is the normal race, not a finding."""
    held = set()
    try:
        pids = os.listdir(proc_root)
    except OSError:
        return held
    for pid in pids:
        if not pid.isdigit():
            continue
        fd_dir = os.path.join(proc_root, pid, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(os.path.join(fd_dir, fd))
            except OSError:
                continue
            if target.endswith(" (deleted)"):
                target = target[:-len(" (deleted)")]
            held.add(target)
    return held


def _is_held(path, held_paths):
    prefix = path + os.sep
    return any(p == path or p.startswith(prefix) for p in held_paths)


def git_tracked_paths(git_root, venue_dir):
    """The repo-relative paths under the venue tree that
    git's index names (tracked), or None when the git
    probe fails. Untracked is the complement within the
    candidates: a candidate the index does not name is
    untracked (ignored or not — the staging tree is
    untracked by design), verified against
    `git status --porcelain` output as the second face:
    a path porcelain reports with a tracked status is
    added to the tracked set as well."""
    try:
        listed = subprocess.run(
            ["git", "-C", git_root, "ls-files", "--",
             os.path.relpath(venue_dir, git_root)],
            capture_output=True, text=True, timeout=600)
        if listed.returncode != 0:
            return None
        status = subprocess.run(
            ["git", "-C", git_root, "status", "--porcelain", "--",
             os.path.relpath(venue_dir, git_root)],
            capture_output=True, text=True, timeout=600)
        if status.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    tracked = set()
    for line in listed.stdout.splitlines():
        if line.strip():
            tracked.add(os.path.join(git_root, line.strip()))
    for line in status.stdout.splitlines():
        code = line[:2]
        if not code.strip() or code == "??":
            continue
        tracked.add(os.path.join(git_root, line[3:].strip()))
    return tracked


def fmt_age(age_secs):
    return "age=%.1fh" % (age_secs / 3600.0)


def _size_of(path):
    if os.path.isdir(path) and not os.path.islink(path):
        total = 0
        for base, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    continue
        return total
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


class Sweep:
    def __init__(self, at, dry_run, held_paths, store,
                 tracked_paths, window_secs=WINDOW_SECS,
                 norecord_secs=NORECORD_SECS):
        self.at = at
        self.dry_run = dry_run
        self.held_paths = held_paths
        self.store = store
        self.tracked_paths = tracked_paths
        self.window_secs = window_secs
        self.norecord_secs = norecord_secs
        self.lines = []
        self.failed = False

    def keep(self, surface, path, reason, age):
        if self.dry_run:
            self.lines.append(
                "STAGING-SWEEP kept (%s) [%s] %s %s"
                % (reason, surface, path, fmt_age(age)))

    def act(self, surface, path, age, size):
        if _is_held(path, self.held_paths):
            self.keep(surface, path, "live fd", age)
            return
        if path in self.tracked_paths:
            self.keep(surface, path, "tracked", age)
            return
        if self.dry_run:
            self.lines.append(
                "STAGING-SWEEP would reap [%s] %s %s bytes=%d"
                % (surface, path, fmt_age(age), size))
            return
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.unlink(path)
        except OSError as exc:
            self.lines.append("STAGING-SWEEP FAILED %s: %s"
                              % (path, exc))
            self.failed = True
            return
        self.lines.append(
            "STAGING-SWEEP reaped [%s] %s %s bytes=%d"
            % (surface, path, fmt_age(age), size))

    def sweep_var(self, var_dir):
        try:
            entries = sorted(os.listdir(var_dir))
        except OSError:
            self.lines.append("STAGING-SWEEP root unreadable: %s"
                              % var_dir)
            self.failed = True
            return
        for name in entries:
            path = os.path.join(var_dir, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            stamps = name_stamps(name)
            if not stamps:
                continue
            age = (self.at - stamps[-1][1]).total_seconds()
            if _kept_by_list(name):
                if age > self.window_secs:
                    self.keep("var", path, "keep-list", age)
                continue
            _run_id, state, _record = self.store.resolve(
                run_id_candidates(name, stamps))
            if state == "nonterminal":
                if age > self.window_secs:
                    self.keep("var", path, "live run record", age)
                continue
            if state == "unreadable":
                if age > self.window_secs:
                    self.keep("var", path, "record unreadable", age)
                continue
            if state == "terminal":
                if age <= self.window_secs:
                    continue
            else:  # absent: the no-record leg needs 24 hours
                if age <= max(self.window_secs, self.norecord_secs):
                    continue
            self.act("var", path, age, _size_of(path))

    def sweep_chunks(self, chunks_dir):
        try:
            entries = sorted(os.listdir(chunks_dir))
        except OSError:
            self.lines.append("STAGING-SWEEP root unreadable: %s"
                              % chunks_dir)
            self.failed = True
            return
        for name in entries:
            path = os.path.join(chunks_dir, name)
            if os.path.islink(path):
                continue
            stamps = name_stamps(name)
            if not stamps:
                continue
            age = (self.at - stamps[-1][1]).total_seconds()
            if age <= self.window_secs:
                continue
            _run_id, state, record = self.store.resolve(
                run_id_candidates(name, stamps))
            if state == "nonterminal":
                self.keep("chunks", path, "live run record", age)
                continue
            if state == "unreadable":
                self.keep("chunks", path, "record unreadable", age)
                continue
            if state != "terminal":
                continue
            if not record.get("collected_at"):
                self.keep("chunks", path, "not collected", age)
                continue
            self.act("chunks", path, age, _size_of(path))

    def sweep_tarballs(self, venue_dir, nonterminal_texts):
        try:
            entries = sorted(os.listdir(venue_dir))
        except OSError:
            self.lines.append("STAGING-SWEEP root unreadable: %s"
                              % venue_dir)
            self.failed = True
            return
        for name in entries:
            if not name.endswith(".tgz"):
                continue
            path = os.path.join(venue_dir, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            stamp = None
            stamps = name_stamps(name)
            if stamps and name[stamps[-1][0]:] == ".tgz":
                stamp = stamps[-1][1]
            if stamp is None:
                base = name[:-len(".tgz")]
                match = re.search(r"-(\d{8})$", base)
                if match:
                    stamp = _strict_date(match.group(1))
            if stamp is None:
                continue
            age = (self.at - stamp).total_seconds()
            if age <= max(self.window_secs, self.norecord_secs):
                continue
            if any(name in text for text in nonterminal_texts):
                self.keep("tgz", path, "live run record", age)
                continue
            self.act("tgz", path, age, _size_of(path))


def run(var_dir=VAR_DIR, chunks_dir=CHUNKS_DIR,
        venue_dir=VENUE_DIR, at=None, dry_run=False,
        held_paths=None, store=None, tracked_paths=None,
        proc_root=PROC_ROOT, results_dir=RESULTS_RUNS,
        git_root=GIT_ROOT):
    """One sweep over the surfaces: returns (exit_code,
    lines). All inputs injectable — tests pass fixture
    roots, a fixed `at`, and fake probe results, or fake
    proc/results/git surfaces for the probes themselves."""
    if at is None:
        at = datetime.now(timezone.utc)
    if held_paths is None:
        held_paths = fd_held_paths(proc_root)
    if store is None:
        store = RecordStore(results_dir)
    if tracked_paths is None:
        tracked_paths = git_tracked_paths(git_root, venue_dir)
    sweep = Sweep(at, dry_run, held_paths, store, tracked_paths)
    if tracked_paths is None:
        sweep.lines.append(
            "STAGING-SWEEP git probe failed under %s; "
            "nothing reaped" % git_root)
        return 3, sweep.lines
    sweep.sweep_var(var_dir)
    sweep.sweep_chunks(chunks_dir)
    sweep.sweep_tarballs(venue_dir, store.nonterminal_texts())
    return (3 if sweep.failed else 0), sweep.lines


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        parsed = platform_argv.parse(DECLARATION, argv)
    except platform_argv.UsageError as exc:
        print(f"staging-sweep: {exc}", file=sys.stderr)
        print(platform_argv.help_text(DECLARATION),
              file=sys.stderr, end="")
        return platform_argv.USAGE_EXIT
    if "help" in parsed:
        print(parsed["help"], end="")
        return 0
    code, lines = run(dry_run=bool(parsed["flags"]["dry-run"]))
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
