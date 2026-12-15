#!/usr/bin/env python3
"""Foreign-content census component: the leak class
cannot stand in the surfaces the tree scanners do
not read — commit messages and untracked state.

The portability leg scans tracked file text against
the provisioned denylist. This component scans the
two surfaces that leg does not read:

- commit messages over the history (every commit
  reachable from the scanned refs), and
- in cadence mode, untracked, non-ignored files in
  the principal tree: their path names and their
  text, outside the machinery's declared state homes.

Both surfaces match with the gate's own denylist
matcher over the provisioned lists, under the
portability leg's required semantics: no provisioned
denylist is an error, never a skip. A finding names
its surface and location; the literal itself is
never reported.

Usage (module form, from the pipeline root):
python3 -m gate.foreigncensus [--root DIR]
    [--untracked] [--all-refs]
Exit: 0 = no findings; 1 = findings, or an
unprovisioned denylist; 2 = usage error.
"""
import os
import subprocess
import sys

from . import denylist_match, portability

# The machinery's own state homes: untracked state
# there is the machinery's working surface, named in
# the gate's writer-uniqueness coverage, and is not
# foreign cargo.
STATE_HOMES = (
    "pipeline/attention/var/",
    "pipeline/platform/state/",
    "pipeline/platform/var/",
    "pipeline/scheduling/bodies/",
    "pipeline/scheduling/jobs-overlay/",
    "pipeline/scheduling/staging/",
    "pipeline/scheduling/state/",
    "pipeline/venue/results/landings/",
    "pipeline/venue/var/",
)

MAX_TEXT_BYTES = 5 * 1024 * 1024

# The venue jobs roots: a job folder accumulates its
# own run state untracked (session checkouts, run
# outputs) — tens of thousands of files that are the
# runner's working surface, not census text. Entries
# under a jobs root are censused by path name only;
# a foreign job still shows, as an unrecorded folder
# name at the root.
JOBS_ROOTS = (
    "pipeline/venue/adapters/colab/jobs/",
    "pipeline/venue/adapters/local/jobs/",
)


def _text_in_scope(rel):
    """True when an untracked entry's text is census
    scope: outside the state homes and the jobs
    roots' run state."""
    return not rel.startswith(STATE_HOMES) and \
        not rel.startswith(JOBS_ROOTS)


def _literals(root):
    """(literals, provisioned) — the provisioned
    denylist's literals, resolved the portability
    leg's way."""
    paths, _notice = portability._denylist_paths(root)
    if paths is None:
        return None, False
    literals = []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            literals += denylist_match.parse_literals(fh)
    return literals, True


def _git(root, args):
    out = subprocess.run(
        ["git", "-C", str(root)] + args,
        capture_output=True, text=True)
    if out.returncode != 0:
        return None
    return out.stdout


def _messages(root, all_refs):
    """[(sha, message)] over the scanned refs."""
    args = ["log", "--format=%H%x1f%B%x1e"]
    args.append("--branches" if all_refs else "HEAD")
    raw = _git(root, args)
    if raw is None:
        return []
    messages = []
    for record in raw.split("\x1e"):
        record = record.strip("\n")
        if not record.strip():
            continue
        sha, _, body = record.partition("\x1f")
        messages.append((sha.strip(), body))
    return messages


def evaluate_messages(literals, messages):
    """(rows, failures, scanned) — denylist rows over
    commit messages."""
    rows = []
    failures = []
    for sha, body in messages:
        for lineno, line in enumerate(
                body.splitlines(), start=1):
            if denylist_match.line_matches(line, literals):
                row = ("commit " + sha[:12], lineno,
                       "denylist/message-literal", None)
                rows.append(row)
                failures.append(row)
    rows.sort()
    failures.sort()
    return rows, failures, len(messages)


def evaluate_untracked(literals, entries):
    """(rows, failures, scanned) — denylist rows over
    untracked entries: (relpath, lines or None when
    the file's text is out of census scope)."""
    rows = []
    failures = []
    for relpath, lines in entries:
        if denylist_match.line_matches(relpath, literals):
            row = (relpath, 0, "denylist/untracked-path",
                   None)
            rows.append(row)
            failures.append(row)
        if lines is None:
            continue
        for lineno, line in enumerate(lines, start=1):
            if denylist_match.line_matches(line, literals):
                row = (relpath, lineno,
                       "denylist/untracked-literal", None)
                rows.append(row)
                failures.append(row)
    rows.sort()
    failures.sort()
    return rows, failures, len(entries)


def _untracked_entries(root):
    raw = _git(root, ["status", "--porcelain=v1",
                      "--untracked-files=all"])
    if raw is None:
        return []
    entries = []
    for line in raw.splitlines():
        if not line.startswith("?? "):
            continue
        rel = line[3:].strip().strip('"')
        if rel.startswith(STATE_HOMES):
            continue
        full = os.path.join(str(root), rel)
        lines = None
        if not _text_in_scope(rel):
            entries.append((rel, None))
            continue
        try:
            if os.path.isfile(full) and \
                    os.path.getsize(full) <= MAX_TEXT_BYTES:
                with open(full, "rb") as fh:
                    data = fh.read()
                if b"\0" not in data[:4096]:
                    lines = data.decode(
                        "utf-8", errors="replace").splitlines()
        except OSError:
            lines = None
        entries.append((rel, lines))
    return entries


def render(rows, failures, scanned=None):
    lines = []
    for where, lineno, kind, _declared in rows:
        if kind == "denylist-unprovisioned":
            lines.append(portability.DENYLIST_REQUIRED_LINE)
        elif kind == "denylist/message-literal":
            lines.append(
                f"FOREIGN-CENSUS: {where} message "
                f"line {lineno}: denylist literal in "
                f"a commit message (content withheld)")
        elif kind == "denylist/untracked-path":
            lines.append(
                f"FOREIGN-CENSUS: {where}: denylist "
                f"literal in an untracked path name "
                f"(content withheld)")
        else:
            lines.append(
                f"FOREIGN-CENSUS: {where}:{lineno}: "
                f"denylist literal in untracked state "
                f"(content withheld)")
    if failures:
        lines.append(
            f"foreign-census: {len(failures)} "
            f"finding(s) in the surfaces the tree "
            f"scanners do not read")
    elif scanned is not None:
        lines.append(
            f"foreign-census: ok ({scanned} "
            f"surface(s) scanned, no findings)")
    else:
        lines.append("foreign-census: ok")
    return lines


def scan(root, repo_root, untracked=False,
         all_refs=False):
    literals, provisioned = _literals(repo_root)
    if not provisioned:
        row = ("denylist", 0, "denylist-unprovisioned",
               None)
        return [row], [row], 0
    rows, failures, scanned = evaluate_messages(
        literals, _messages(repo_root, all_refs))
    if untracked:
        u_rows, u_failures, u_scanned = \
            evaluate_untracked(
                literals, _untracked_entries(repo_root))
        rows += u_rows
        failures += u_failures
        scanned += u_scanned
        rows.sort()
        failures.sort()
    return rows, failures, scanned


def main(argv):
    root = os.getcwd()
    untracked = False
    all_refs = False
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        elif arg == "--untracked":
            untracked = True
        elif arg == "--all-refs":
            all_refs = True
        else:
            print("usage: foreigncensus.py [--root DIR]"
                  " [--untracked] [--all-refs]",
                  file=sys.stderr)
            return 2
    rows, failures, scanned = scan(
        root, root, untracked=untracked,
        all_refs=all_refs)
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
