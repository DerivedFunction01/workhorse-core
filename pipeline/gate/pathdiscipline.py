"""Paths-discipline component: one paths spine owns
path derivation. Fails on root climbs, cwd roots, and
hardcoded home-anchored roots in a package's tracked
Python sources, outside the discipline's own forms.
"""
import os
import re

from .linecap import enumerate_files, read_text_safe

CLIMB_PARENTS = re.compile(r"__file__[^\n]*\.parents\[\s*[1-9]")
CLIMB_PARENT_CHAIN = re.compile(r"__file__[^\n]*\.parent\.parent")
DIRNAME = re.compile(r"dirname\s*\(")
JOIN_SEGMENT = re.compile(r"[\"']\.\.[\"']")
CWD_ROOT = re.compile(r"os\.getcwd\(\)|Path\.cwd\(\)")
HARDCODED_ROOT = re.compile(r"[\"']/home/")

PATHS_MODULE_NAMES = ("paths.py", "paths.sh")


def _references_paths_module(text):
    return ("paths.py" in text or "paths.sh" in text
            or "env.py" in text or "settings.py" in text)


def scan_text(text):
    """Findings in one file's source: [(lineno, kind)], kind
    'root-climb', 'cwd-root', or 'hardcoded-root'. A three-line
    window covers the standing multi-line join idiom."""
    findings = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        ctx = "\n".join(lines[max(0, i - 1):i + 2])
        lineno = i + 1
        if _references_paths_module(ctx):
            pass  # bootstrap: reaching the spine, not deriving
        elif "__file__" in ctx and (
                CLIMB_PARENTS.search(ctx)
                or CLIMB_PARENT_CHAIN.search(ctx)
                or len(DIRNAME.findall(ctx)) >= 2
                or (JOIN_SEGMENT.search(line)
                    and ("__file__" in ctx or "dirname" in ctx))):
            findings.append((lineno, "root-climb"))
            continue
        if CWD_ROOT.search(line):
            findings.append((lineno, "cwd-root"))
        elif HARDCODED_ROOT.search(line):
            findings.append((lineno, "hardcoded-root"))
    return findings


def declared_kind(relpath, exceptions):
    """The declared kind covering relpath (repo-relative),
    or None. Exact path, or a subtree with a trailing '/**'
    — the folder census's declaration form."""
    for decl in exceptions:
        path = decl["path"]
        if path.endswith("/**"):
            prefix = path[:-3]
            if relpath == prefix or relpath.startswith(prefix + "/"):
                return decl["kind"]
        elif relpath == path:
            return decl["kind"]
    return None


def evaluate(files, exceptions):
    """(rows, failures) over {repo-relative path: source text}:
    rows are (relpath, lineno, kind, declared); failures are
    the undeclared findings. Paths modules are never scanned."""
    rows = []
    failures = []
    for relpath in sorted(files):
        if relpath.rsplit("/", 1)[-1] in PATHS_MODULE_NAMES:
            continue
        kind = declared_kind(relpath, exceptions)
        for lineno, finding in scan_text(files[relpath]):
            rows.append((relpath, lineno, finding, kind))
            if kind is None:
                failures.append((relpath, lineno, finding))
    return rows, failures


def _is_python_source(rel, full):
    """A .py file, or an extensionless script whose shebang
    names python (the tree's bin/ entry scripts)."""
    if rel.endswith(".py"):
        return True
    if "." in rel.rsplit("/", 1)[-1]:
        return False
    try:
        with open(full, encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
    except OSError:
        return False
    return first.startswith("#!") and "python" in first


def scan(root, repo_root, exceptions=(), exclude=()):
    """(rows, failures) over the enumeration's whole Python
    population under root; exclude names prefixes skipped
    entirely, unreadable sources are named by a note row."""
    files = {}
    skipped = []
    for rel in enumerate_files(str(root)):
        repo_rel = os.path.relpath(
            os.path.join(str(root), rel), str(repo_root)
        ).replace(os.sep, "/")
        if any(repo_rel == ex or repo_rel.startswith(ex + "/")
               for ex in exclude):
            continue
        full = os.path.join(str(root), rel)
        if not os.path.isfile(full) or not _is_python_source(rel, full):
            continue
        text = read_text_safe(full)
        if text is None:
            skipped.append(repo_rel)
            continue
        files[repo_rel] = text
    rows, failures = evaluate(files, list(exceptions))
    rows += [(path, 0, "unreadable-skipped", None)
             for path in skipped]
    return rows, failures


def render(rows, failures):
    """The leg's output block, linecap's shape: declared
    findings as notes with their kind, undeclared as
    failures."""
    lines = []
    for relpath, lineno, kind, declared in rows:
        if kind == "unreadable-skipped":
            lines.append(f"paths: note - {relpath}: "
                         f"unreadable, skipped")
        elif declared is None:
            lines.append(f"PATHS: {relpath}:{lineno}: {kind} "
                         f"outside a paths module")
        else:
            lines.append(f"paths: note - {relpath}:{lineno}: "
                         f"{kind} (declared: {declared})")
    if failures:
        lines.append(f"paths-discipline: {len(failures)} "
                     f"undeclared derivation(s)")
    else:
        lines.append("paths-discipline: ok")
    return lines
