#!/usr/bin/env python3
"""Foreign-content census component: the census governs
the whole tracked surface of the repo — tracked contents
first, with commit messages and untracked state as
additional surfaces. The gate leg reads commit messages;
the cadence pass reads all three surfaces, tracked
contents through the specimen population. A missing
denylist is an error, never a skip.
"""
import os
import re
import subprocess
import sys

from . import denylist_match, portability

# The machinery's own state homes: untracked state
# there is the machinery's working surface, not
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

# The venue jobs roots: entries there are censused by
# path name only — a job's own run state is the runner's
# working surface, not census text.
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


# The tracked-code specimen population (cadence mode
# only): a tracked file is a census candidate when a
# programme term and a specimen shape stand in it
# together. A term alone is public vocabulary and
# never convicts; a shape alone is machinery noise.
# Candidates escalate for classification — the census
# detects, it does not judge.
TERMS_PATH = "pipeline/platform/state/programme-terms.txt"

# Specimen shapes: a full git sha (a live commit's
# fingerprint), a run stamp (letters running into
# three or more digits, the fleet's run-id form), a
# dated job name (a word carrying an eight-digit
# date, the per-fire job folder form), and an
# embedded run timestamp (the ISO-basic stamp a
# live run's id carries).
SPECIMEN_SHAPES = (
    re.compile(r"\b[0-9a-f]{40}\b"),
    re.compile(r"\b[a-z][a-z0-9]*[0-9]{3,}[a-z0-9-]*\b"),
    re.compile(r"\b[a-z][a-z0-9-]*[0-9]{8}\b"),
    re.compile(r"[0-9]{8}T[0-9]{6}Z"),
)


def _terms(root):
    """(terms, provisioned) — the programme terms for
    the tracked-code specimen population, read from
    the untracked plant in the platform state home.
    Terms are programme names and handles: public
    vocabulary that must never stand in a tracked
    file as a list, so the plant is untracked state,
    provisioned the denylist's way."""
    path = os.path.join(str(root), TERMS_PATH)
    try:
        with open(path, encoding="utf-8") as fh:
            terms = [line.strip() for line in fh
                     if line.strip()
                     and not line.startswith("#")]
    except OSError:
        return None, False
    if not terms:
        return None, False
    return terms, True


def _term_pattern(term):
    """Whole-word match for a programme term: no
    letter on either side (the boundary rule), so a
    longer word carrying the term's letters is not
    the term."""
    return re.compile(
        r"(?<![A-Za-z])" + re.escape(term) +
        r"(?![A-Za-z])", re.IGNORECASE)


def evaluate_tracked(terms, entries):
    """(rows, scanned) — specimen rows over tracked
    entries: (relpath, lines). One row per file, at
    the first line where a programme term and a
    specimen shape stand together in the file (not
    necessarily the same line: a specimen file binds
    its term and its live fingerprint across its
    whole text)."""
    patterns = [_term_pattern(term) for term in terms]
    rows = []
    for relpath, lines in entries:
        if lines is None:
            continue
        term_line = None
        shape_line = None
        for lineno, line in enumerate(lines, start=1):
            if term_line is None and any(
                    pattern.search(line)
                    for pattern in patterns):
                term_line = lineno
            if shape_line is None and any(
                    shape.search(line)
                    for shape in SPECIMEN_SHAPES):
                shape_line = lineno
            if term_line is not None and \
                    shape_line is not None:
                break
        if term_line is not None and \
                shape_line is not None:
            rows.append((relpath, min(term_line,
                                      shape_line),
                         "class/tracked-specimen", None))
    rows.sort()
    return rows, len(entries)


# The shape population (cadence mode only): specimen
# shapes that convict with no programme term at all,
# because a real specimen's name is exactly what no
# list carries in advance. A hit passes only when
# the fictional register's declared forms cover it —
# the register plant is the classification baseline,
# so an unlisted real specimen convicts on its shape
# and an undeclared fictional form costs a
# classification read, never the reverse.
FICTIONAL_PATH = "pipeline/platform/state/fictional-forms.txt"

# A session name: two words and a two-digit number,
# with an optional registration stamp (-r plus ten
# digits). A dated run id: a word prefix carrying an
# eight-digit date, bare or with its ISO-basic time.
# An incident narration: the "(the X specimen:" cite
# form production comments carry.
SESSION_SHAPE = re.compile(
    r"(?<![A-Za-z0-9-])[a-z]+-[a-z]+-[0-9]{2}"
    r"(?:-r[0-9]{9,10})?(?![A-Za-z0-9-])")

# Generated dependency manifests stand outside the
# shape population: their tokens are registry package
# names and versions, which take the session shape by
# construction and are not authored specimens.
SHAPE_SKIP_NAMES = {"package-lock.json", "bun.lock"}

# The leg's own home stands outside the shape
# population: the component's source and its test
# specimens carry the shapes as their subject
# matter, the way the denylist never scans its
# plant.
SHAPE_SKIP_PATHS = {
    "pipeline/gate/foreigncensus.py",
    "pipeline/gate/tests/test_foreigncensus.py",
}

# Dated run ids are not a term-free shape. Dated
# names are the fleet's universal fixture-job
# naming — the cured tip carries over a hundred
# dated fixture prefixes, so a register baseline
# wide enough to pass them convicts nothing, and a
# narrower one candidates on the whole fixture
# corpus. The dated specimens the rewrite convicted
# rode programme prefix families and incident
# narrations: the term-paired population covers the
# first, the narration shape below the second, and
# prefix-family enumeration over blobs is the
# rewrite-class act's method, homed here as the
# shared recognizer for that act to import.
DATED_RUN_SHAPES = (
    re.compile(r"(?<![A-Za-z0-9-])[a-z][a-z0-9-]*"
               r"-[0-9]{8}T[0-9]{6}Z"),
    re.compile(r"(?<![A-Za-z0-9-])[a-z][a-z0-9-]*"
               r"-[0-9]{8}(?![0-9])"),
)
NARRATION_SHAPE = re.compile(
    r"\(the ([^)\n]{0,80}?) specimen:")


def _fictional_forms(root):
    """(patterns, provisioned) — the fictional
    register's declared forms, one pattern per line,
    read from the untracked plant in the platform
    state home. The register is the fleet's invented
    world (its session-name families, its round
    registration stamps, its specimen corpus and
    persona forms); a shape hit the register covers
    is fixture, and the register must never stand in
    a tracked file as a list, so the plant is
    untracked state, provisioned the denylist's
    way."""
    path = os.path.join(str(root), FICTIONAL_PATH)
    try:
        with open(path, encoding="utf-8") as fh:
            forms = [line.strip() for line in fh
                     if line.strip()
                     and not line.startswith("#")]
    except OSError:
        return None, False
    if not forms:
        return None, False
    return [re.compile(form) for form in forms], True


def _covered(forms, text):
    return any(form.search(text) for form in forms)


def _narration_covered(forms, cited):
    """A narration is covered when its cited name is
    a declared form: a register pattern fullmatching
    the cited text, a session token inside it whose
    family fullmatches, or a bare specimen stamp
    standing as the cited name. A pattern merely
    occurring inside the cited text never rescues
    it — a real specimen's id contains the fictional
    stamp forms by construction."""
    if any(form.fullmatch(cited) for form in forms):
        return True
    for match in SESSION_SHAPE.finditer(cited):
        name = re.sub(r"-r[0-9]{9,10}$", "",
                      match.group(0))
        if any(form.fullmatch(name) for form in forms):
            return True
    return False


def evaluate_shapes(forms, entries):
    """(rows, scanned) — shape rows over tracked
    entries: (relpath, lines). One row per file, at
    the first line carrying a specimen shape the
    fictional register does not cover: a session
    name, a dated run id, or an incident narration
    whose cited name the register does not cover."""
    rows = []
    for relpath, lines in entries:
        if lines is None:
            continue
        if relpath.rsplit("/", 1)[-1] in \
                SHAPE_SKIP_NAMES or \
                relpath in SHAPE_SKIP_PATHS:
            continue
        hit = None
        for lineno, line in enumerate(lines, start=1):
            for match in SESSION_SHAPE.finditer(line):
                name = re.sub(r"-r[0-9]{9,10}$", "",
                              match.group(0))
                if not any(form.fullmatch(name)
                           for form in forms):
                    hit = lineno
                    break
            if hit is None:
                for match in NARRATION_SHAPE.finditer(
                        line):
                    if not _narration_covered(
                            forms, match.group(1)):
                        hit = lineno
                        break
            if hit is not None:
                break
        if hit is not None:
            rows.append((relpath, hit,
                         "class/shape-specimen", None))
    rows.sort()
    return rows, len(entries)


def _tracked_entries(root):
    raw = _git(root, ["ls-files"])
    if raw is None:
        return []
    entries = []
    for rel in raw.splitlines():
        rel = rel.strip()
        if not rel or not portability._scannable(rel):
            continue
        full = os.path.join(str(root), rel)
        lines = None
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
        elif kind == "class/tracked-specimen":
            lines.append(
                f"FOREIGN-CENSUS: {where}:{lineno}: "
                f"programme term with a specimen shape "
                f"in tracked code (content withheld)")
        elif kind == "class/shape-specimen":
            lines.append(
                f"FOREIGN-CENSUS: {where}:{lineno}: "
                f"specimen shape with no fictional-"
                f"register form in tracked code "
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
         all_refs=False, tracked=False):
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
    if tracked:
        # Cadence mode only: specimen rows are census
        # candidates for classification, never gate
        # failures, so they join rows alone. The caller
        # has verified the terms plant (a missing plant
        # is the caller's machinery failure, as the
        # denylist is this function's).
        terms, terms_ok = _terms(repo_root)
        forms, forms_ok = _fictional_forms(repo_root)
        if terms_ok or forms_ok:
            entries = _tracked_entries(repo_root)
            if terms_ok:
                t_rows, t_scanned = evaluate_tracked(
                    terms, entries)
                rows += t_rows
                scanned += t_scanned
            if forms_ok:
                s_rows, _s = evaluate_shapes(
                    forms, entries)
                rows += s_rows
            rows.sort()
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
