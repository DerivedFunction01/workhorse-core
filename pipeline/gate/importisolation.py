#!/usr/bin/env python3
"""Import-isolation component: a package imports
nothing from sibling surfaces; the forbidden roots
are the composed package list minus the package
itself. Undeclared sibling imports fail the leg."""
import ast
import json
import os
import sys

from .linecap import enumerate_files, expand_equals, read_text_safe


def scan_source(text, siblings):
    """[(lineno, root)] — the sibling imports in one
    file's source. Import nodes anywhere in the tree
    count; relative imports never do."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    findings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in siblings:
                    findings.append((node.lineno, root))
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                continue
            root = node.module.split(".", 1)[0]
            if root in siblings:
                findings.append((node.lineno, root))
    return findings


def evaluate(files, siblings):
    """Findings over {repo-relative path: source text}:
    [(relpath, lineno, root)], sorted by path then line."""
    findings = []
    for relpath in sorted(files):
        for lineno, root in scan_source(files[relpath], siblings):
            findings.append((relpath, lineno, root))
    return findings


def leg_exceptions(root):
    """The importisolation leg's exception declarations
    from the package's own gate.json: [{"path", "root",
    "kind"}]; [] when the file, leg, or key is absent."""
    decl_path = os.path.join(str(root), "gate.json")
    try:
        with open(decl_path, encoding="utf-8") as fh:
            decl = json.load(fh)
    except (OSError, ValueError):
        return []
    for leg in decl.get("legs", []):
        if leg.get("leg") == "importisolation":
            return [
                entry for entry in leg.get("exceptions", [])
                if isinstance(entry, dict)
                and all(key in entry
                        for key in ("path", "root", "kind"))
            ]
    return []


def classify(files, siblings, exceptions):
    """(notes, failures, stale) over {package-relative path: source
    text}: notes are declaration-covered findings; stale are
    declarations whose scanned file imports no declared root."""
    raw = evaluate(files, siblings)
    covered = {(relpath, root) for relpath, _lineno, root in raw}
    notes = []
    failures = []
    for relpath, lineno, root in raw:
        kind = None
        for decl in exceptions:
            if decl["path"] == relpath and decl["root"] == root:
                kind = decl["kind"]
                break
        if kind is None:
            failures.append((relpath, lineno, root))
        else:
            notes.append((relpath, lineno, root, kind))
    stale = [
        (decl["path"], decl["root"], decl["kind"])
        for decl in exceptions
        if decl["path"] in files
        and (decl["path"], decl["root"]) not in covered
    ]
    notes.sort()
    failures.sort()
    stale.sort()
    return notes, failures, stale


class Findings(list):
    """The leg's failing rows: (repo-relative path,
    lineno, imported root), whose truthiness is the
    leg's code. A stale exception is a row at lineno 0."""

    notes = ()
    stale_kinds = {}
    skipped = ()


def _is_python_source(rel, full):
    """A .py file, or an extensionless script whose shebang
    names python (the tree's bin/ entry scripts) — the
    paths-discipline component's source test, in its form."""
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


def scan(root, repo_root, siblings, exceptions=None):
    """(findings, scanned) over the enumeration's whole
    Python population under root, tracked and untracked
    alike; unreadable sources are skipped and named."""
    files = {}
    scanned = 0
    skipped = []
    for rel in enumerate_files(str(root)):
        full = os.path.join(str(root), rel)
        if not os.path.isfile(full) or not _is_python_source(rel, full):
            continue
        text = read_text_safe(full)
        if text is None:
            skipped.append(rel.replace(os.sep, "/"))
            continue
        files[rel.replace(os.sep, "/")] = text
        scanned += 1
    if exceptions is None:
        exceptions = leg_exceptions(root)
    notes, failures, stale = classify(files, siblings, exceptions)
    prefix = os.path.relpath(
        str(root), str(repo_root)).replace(os.sep, "/")

    def repo_rel(rel):
        return rel if prefix == "." else prefix + "/" + rel

    findings = Findings(
        [(repo_rel(path), lineno, imported)
         for path, lineno, imported in failures]
        + [(repo_rel(path), 0, imported)
           for path, imported, _kind in stale])
    findings.notes = [
        (repo_rel(path), lineno, imported, kind)
        for path, lineno, imported, kind in notes]
    findings.stale_kinds = {
        (repo_rel(path), imported): kind
        for path, imported, kind in stale}
    findings.skipped = [repo_rel(path) for path in skipped]
    findings.sort()
    return findings, scanned


def render(findings, scanned=None):
    """The leg's output block: exceptioned imports as
    notes with their kind, undeclared imports and stale
    exceptions as failures, then the verdict line."""
    notes = getattr(findings, "notes", ())
    stale_kinds = getattr(findings, "stale_kinds", {})
    rows = [(path, lineno, imported, kind)
            for path, lineno, imported, kind in notes]
    rows += [(path, lineno, imported, None)
             for path, lineno, imported in findings]
    rows.sort(key=lambda row: (row[0], row[1], row[2]))
    lines = []
    for path, lineno, imported, kind in rows:
        if kind is not None:
            lines.append(
                f"import-isolation: note - {path}:{lineno}: "
                f"imports sibling surface '{imported}' "
                f"(exceptioned: {kind})")
        elif lineno == 0:
            lines.append(
                f"IMPORT-ISOLATION: {path}: stale exception "
                f"(declared: {stale_kinds.get((path, imported), '')})"
                f" — no import of sibling surface "
                f"'{imported}' in this file")
        else:
            lines.append(
                f"IMPORT-ISOLATION: {path}:{lineno}: "
                f"imports sibling surface '{imported}'")
    for path in getattr(findings, "skipped", ()):
        lines.append(
            f"import-isolation: note - {path}: "
            f"unreadable, skipped")
    if findings:
        lines.append(
            f"import-isolation: {len(findings)} "
            f"undeclared violation(s)")
    elif scanned is not None:
        lines.append(
            f"import-isolation: ok ({scanned} files scanned)")
    else:
        lines.append("import-isolation: ok")
    return lines


def composed_siblings(root):
    """(package, siblings) for a standalone run: root's
    gate.json names the package; every sibling directory
    carrying a gate.json names a composed package."""
    with open(os.path.join(root, "gate.json"),
              encoding="utf-8") as fh:
        package = json.load(fh)["package"]
    names = []
    parent = os.path.dirname(os.path.abspath(root))
    for entry in sorted(os.listdir(parent)):
        decl = os.path.join(parent, entry, "gate.json")
        if os.path.isfile(decl):
            with open(decl, encoding="utf-8") as fh:
                names.append(json.load(fh)["package"])
    return package, [name for name in names if name != package]


def main(argv):
    root = os.getcwd()
    args = expand_equals(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        else:
            print("usage: importisolation.py [--root DIR]",
                  file=sys.stderr)
            return 2
    try:
        _package, siblings = composed_siblings(root)
    except (OSError, KeyError, ValueError) as exc:
        print(f"import-isolation: no package declaration "
              f"at {root}: {exc}", file=sys.stderr)
        return 2
    findings, scanned = scan(root, root, siblings)
    for line in render(findings, scanned):
        print(line)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
