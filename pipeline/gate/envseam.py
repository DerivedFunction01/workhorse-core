#!/usr/bin/env python3
"""Env-seam component: environment access in production
Python lives only in the declared env homes."""
from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

from .linecap import enumerate_tracked_files, expand_equals

GATE_JSON_REL = "pipeline/gate/gate.json"
ARCHIVE_DIR_NAMES = frozenset(
    {"run-log", "run-logs", "run_log", "run_logs",
     "dated-logs", "dated_logs"})


def _is_archive(relpath):
    parts = relpath.split("/")
    return any(part in ARCHIVE_DIR_NAMES or part == "finished"
               for part in parts[:-1])


def _is_test(relpath):
    parts = relpath.split("/")
    name = parts[-1]
    return ("tests" in parts or "test" in parts
            or name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py")


def _matches(relpath, pattern):
    if pattern.endswith("/**"):
        return relpath.startswith(pattern[:-3])
    if pattern.endswith("/*"):
        return relpath.startswith(pattern[:-1]) \
            and "/" not in relpath[len(pattern) - 1:]
    return relpath == pattern


def population(root):
    files = []
    for relpath in enumerate_tracked_files(str(root)):
        if _is_archive(relpath) or _is_test(relpath):
            continue
        if not relpath.endswith(".py"):
            continue
        if not os.path.isfile(os.path.join(str(root), relpath)):
            continue
        files.append(relpath)
    return files


def _accesses(tree):
    found = []
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            for alias in node.names:
                if alias.name in ("environ", "getenv"):
                    imported.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) \
                and isinstance(node.value, ast.Name) \
                and node.value.id == "os" \
                and node.attr in ("environ", "getenv"):
            found.append((node.lineno, f"os.{node.attr}"))
        elif isinstance(node, ast.Name) and node.id in imported:
            found.append((node.lineno, f"bare {node.id}"))
    found.sort()
    return found


VERBS = ("get", "require", "has", "mapping", "put",
         "unset", "pop", "setdefault", "update")


def _home_surface(root, homes):
    """One row per declared home missing a verb: a home
    is the surface its callers call, so a home without
    the full verb set is a failure at the home itself."""
    rows = []
    for home in homes:
        try:
            tree = ast.parse(
                (root / home).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        defs = {node.name for node in tree.body
                if isinstance(node, ast.FunctionDef)}
        missing = [verb for verb in VERBS if verb not in defs]
        if missing:
            rows.append(("env-seam/home-surface", home, 0,
                         "env home lacks verb(s): "
                         + ", ".join(missing)))
    return rows


def scan(root, homes=(), exceptions=()):
    """(rows, failures, scanned) over tracked production
    Python: any environment access outside a declared
    home (an exact path in homes) or an exception glob
    is a failure."""
    root = Path(root)
    home_set = set(homes)
    rows = _home_surface(root, homes)
    files = population(root)
    for relpath in files:
        if relpath in home_set:
            continue
        if any(_matches(relpath, exc.get("path", ""))
               for exc in exceptions):
            continue
        try:
            source = (root / relpath).read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        for line, shape in _accesses(tree):
            rows.append(("env-seam/access", relpath, line,
                         f"{shape} outside an env home"))
    rows.sort(key=lambda row: (row[1], row[2], row[0]))
    return rows, rows, len(files)


def render(rows, failures, scanned=None):
    lines = []
    for rule, relpath, lineno, detail in rows:
        lines.append(f"{rule}: {relpath}:{lineno} ({detail})")
    if failures:
        lines.append(f"env-seam: {len(failures)} finding(s)")
    elif scanned is not None:
        lines.append(f"env-seam: ok ({scanned} files scanned)")
    else:
        lines.append("env-seam: ok")
    return lines


def declared(root):
    try:
        data = json.loads(
            (Path(root) / GATE_JSON_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], []
    for leg in data.get("legs", []):
        if leg.get("leg") == "envseam":
            return leg.get("homes", []), leg.get("exceptions", [])
    return [], []


def main(argv):
    root = os.getcwd()
    args = expand_equals(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        else:
            print("usage: envseam.py [--root DIR]", file=sys.stderr)
            return 2
    homes, exceptions = declared(root)
    rows, failures, scanned = scan(root, homes, exceptions)
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
