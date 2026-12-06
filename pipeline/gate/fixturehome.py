#!/usr/bin/env python3
"""Fixture-home component: every fixture directory and
fixture git repo a test creates rides the one unified
home (pipeline/testsupport.py) — creation, teardown, and
the reaping of residue from interrupted runs.

The invariant (owner ruling, fixture-leak cure): a suite
seeds its own fixtures and cleans up after itself, and
the mechanism is unified — one home owns it, so a leak
class is cured once, in the home, not file by file. A
test that creates its fixture outside the home deposits
it in the ambient temp dir, where nothing reaps it: the
standing census found ~570 such fixture repos across the
workspace temp roots, every one from a suite that built
its own.

Two checks over the test population — every tracked
Python source under a tests/ directory — both AST-level:

- mkdtemp — a tempfile.mkdtemp call (attribute or bare
  imported name). Fixture directories come from
  testsupport.scratch_dir / synthetic_repo, whose root
  the home reaps; a direct mkdtemp lands outside it.
- git-init — a git invocation that initializes a repo:
  a list/tuple literal whose subcommand — the first
  bare constant element after "git", skipping -C/-c
  flag pairs — is "init", or a command string carrying
  "git" followed by "init" passed to a
  command-execution call. (A commit message of "init"
  is not the subcommand and is never a finding.) Repos
  are born through testsupport.synthetic_repo /
  synthetic_repo_at, which own the init (and the fixture
  identity that makes commits work). Other git verbs
  (add, commit, worktree, clone, checkout) operate on
  the home's repos and are not findings.

The home itself (pipeline/testsupport.py) is not in the
test population and is never scanned. Specimen sources
embedded as string constants in scanner tests are text,
not call or list nodes, and are never findings.

Exceptions — a suite whose subject is repo construction
itself (the trimmer's test harness builds repos step by
step through its own git helper to exercise the trimmer)
is declared in the leg declaration, in the
paths-discipline form ({"path": repo-relative, "kind":
the ruling's name}); its directories still ride the
home — the declaration covers the hand-driven git verbs
only. A declaration whose file is scanned but carries
no finding is itself a failure (stale-exception).

Repo form (the runner's repofixturehome leg): the
population is the whole tracked tree's test sources;
the recorded exceptions live once, in the gate
package's repo leg declaration.

Usage (module form, from the pipeline root):
python3 -m gate.fixturehome [--root DIR]
Exit: 0 = no undeclared findings; 1 = undeclared
findings or stale exceptions; 2 = usage error.
"""
import ast
import json
import os
import sys

from .linecap import (enumerate_files, enumerate_tracked_files,
                      expand_equals)

EXCEPTIONS = ()


def _is_test_source(relpath):
    parts = relpath.split("/")
    return "tests" in parts[:-1] and relpath.endswith(".py")


def _call_name(node):
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _subcommand(node):
    """The git subcommand a list/tuple literal invokes:
    the first bare constant element after "git",
    skipping -C/-c flag pairs; None when the form does
    not prove one (a starred or computed element first)."""
    elts = node.elts
    if not elts:
        return None
    first = elts[0]
    if not (isinstance(first, ast.Constant)
            and first.value == "git"):
        return None
    i = 1
    while i < len(elts):
        elt = elts[i]
        if isinstance(elt, ast.Constant) \
                and isinstance(elt.value, str):
            if elt.value in ("-C", "-c"):
                i += 2
                continue
            if elt.value.startswith("-"):
                i += 1
                continue
            return elt.value
        return None
    return None


def _words(text):
    return text.replace(";", " ").replace("|", " ").split()


_EXEC_CALLS = frozenset({
    "system", "popen", "run", "call", "check_call",
    "check_output", "Popen", "execv", "execve", "execvp",
    "spawnl", "spawnlp", "spawnv", "spawnve"})


def _has_git_init(text):
    words = _words(text)
    return any(first == "git" and second == "init"
               for first, second in zip(words, words[1:]))


def scan_source(text):
    """[(lineno, kind)] — the fixture-home checks over
    one file's source."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    findings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name == "mkdtemp":
                findings.append((node.lineno, "mkdtemp"))
            elif name in _EXEC_CALLS:
                for arg in node.args:
                    if isinstance(arg, ast.Constant) \
                            and isinstance(arg.value, str) \
                            and _has_git_init(arg.value):
                        findings.append(
                            (node.lineno, "git-init"))
                        break
        elif isinstance(node, (ast.List, ast.Tuple)):
            if _subcommand(node) == "init":
                findings.append((node.lineno, "git-init"))
    findings.sort()
    return findings


def declared_kind(relpath, exceptions):
    """The declared kind covering relpath (repo-relative),
    or None. Exact path, or a subtree with a trailing
    '/**' — the paths-discipline declaration form."""
    for decl in exceptions:
        path = decl["path"]
        if path.endswith("/**"):
            prefix = path[:-3]
            if relpath == prefix or relpath.startswith(prefix + "/"):
                return decl["kind"]
        elif relpath == path:
            return decl["kind"]
    return None


def _declared_files(relpath, exceptions):
    """The exception entries a relpath matches (for the
    stale-declaration census)."""
    return [decl for decl in exceptions
            if declared_kind(relpath, [decl]) is not None]


def evaluate(files, exceptions):
    """(rows, failures) over {repo-relative path: source
    text}, restricted to the test population. Rows are
    every finding: (relpath, lineno, kind, declared)
    with declared the exception's kind or None; a
    stale-exception row carries lineno 0 and the
    declaration's kind. Failures are the undeclared
    findings plus the stale declarations."""
    exceptions = list(EXCEPTIONS) + list(exceptions)
    rows = []
    failures = []
    scanned = {relpath: text for relpath, text in files.items()
               if _is_test_source(relpath)}
    found_in = {}
    for relpath in sorted(scanned):
        kind = declared_kind(relpath, exceptions)
        for lineno, finding in scan_source(scanned[relpath]):
            row = (relpath, lineno, finding, kind)
            rows.append(row)
            found_in.setdefault(relpath, []).append(finding)
            if kind is None:
                failures.append(row)
    for decl in exceptions:
        matched = [relpath for relpath in scanned
                   if decl in _declared_files(relpath, [decl])]
        if matched and not any(found_in.get(relpath)
                               for relpath in matched):
            row = (decl["path"], 0, "stale-exception",
                   decl["kind"])
            rows.append(row)
            failures.append(row)
    rows.sort(key=lambda row: (row[0], row[1], row[2]))
    failures.sort(key=lambda row: (row[0], row[1], row[2]))
    return rows, failures


def scan(root, repo_root, exceptions=(), exclude=(),
         tracked=False):
    """(rows, failures, scanned) over the test sources
    under root (a package dir, or the repo root for the
    repo-scoped leg). tracked=True restricts the
    population to tracked files."""
    files = {}
    scanned = 0
    enumerate = enumerate_tracked_files if tracked \
        else enumerate_files
    for rel in enumerate(str(root)):
        repo_rel = os.path.relpath(
            os.path.join(str(root), rel), str(repo_root)
        ).replace(os.sep, "/")
        if any(repo_rel == ex or repo_rel.startswith(ex + "/")
               for ex in exclude):
            continue
        if not _is_test_source(repo_rel):
            continue
        full = os.path.join(str(root), rel)
        if not os.path.isfile(full):
            continue
        with open(full, encoding="utf-8", errors="replace") as fh:
            files[repo_rel] = fh.read()
        scanned += 1
    rows, failures = evaluate(files, list(exceptions))
    return rows, failures, scanned


def render(rows, failures, scanned=None):
    """The leg's output block, the paths-discipline form:
    declared findings as notes with their kind, undeclared
    as failures, stale declarations named."""
    lines = []
    for relpath, lineno, kind, declared in rows:
        if kind == "stale-exception":
            lines.append(
                f"FIXTURE-HOME: {relpath}: "
                f"stale exception (declared: {declared}) — "
                f"no matching pattern in this file")
        elif declared is None:
            lines.append(
                f"FIXTURE-HOME: {relpath}:{lineno}: "
                f"{kind} outside the unified fixture home")
        else:
            lines.append(
                f"fixture-home: note - {relpath}:{lineno}: "
                f"{kind} (declared: {declared})")
    if failures:
        lines.append(
            f"fixture-home: {len(failures)} "
            f"undeclared violation(s)")
    elif scanned is not None:
        lines.append(
            f"fixture-home: ok ({scanned} files scanned)")
    else:
        lines.append("fixture-home: ok")
    return lines


def _leg_exceptions(root):
    """The gate package's own repofixturehome leg
    exceptions from its gate.json, for a standalone run;
    the component table always applies."""
    decl_path = os.path.join(root, "gate.json")
    if not os.path.isfile(decl_path):
        raise ValueError(f"no package declaration at {root}")
    with open(decl_path, encoding="utf-8") as fh:
        decl = json.load(fh)
    for leg in decl.get("legs", []):
        if leg.get("leg") == "repofixturehome":
            return leg.get("exceptions", [])
    return []


def main(argv):
    root = os.getcwd()
    args = expand_equals(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        else:
            print("usage: fixturehome.py [--root DIR]",
                  file=sys.stderr)
            return 2
    try:
        exceptions = _leg_exceptions(root)
    except (OSError, ValueError) as exc:
        print(f"fixture-home: no package declaration "
              f"at {root}: {exc}", file=sys.stderr)
        return 2
    rows, failures, scanned = scan(root, root, exceptions)
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
