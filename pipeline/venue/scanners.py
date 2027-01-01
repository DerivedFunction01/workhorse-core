#!/usr/bin/env python3
"""The venue package's scanner runner (the gate's
repo-scanners leg): the tunables home is singular.

Every contention or reaping tunable - a timeout, an
attempt count, a backoff, a budget, a bound, a grace,
a cadence - is a default in tunables.py's registry,
read through tunables.value with its env override.
A module-level numeric constant of that class defined
anywhere else in the machinery (sync/ and bin/) is a
finding: it is a value that will be retuned under
contention pressure, and out here the retune is a code
change. The scan is name- and shape-based: a module
level assignment of a numeric literal (or a literal
product, the 15 * 60 form) to a class-named target.
"""

import ast
import re
from pathlib import Path

_CLASS = re.compile(
    r"(TIMEOUT|ATTEMPT|BACKOFF|BUDGET|BOUND|FRESH|STALE|GRACE|POLL|"
    r"WAIT|WINDOW|CONFIRM|DEADLINE|RETRY|CADENCE|EXPIRE|TTL|MARGIN|"
    r"INTERVAL|CAP_HOURS|MAX_AGE|PERIOD)")
_HOME = {"tunables.py", "scanners.py"}


def _numeric(node):
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float)) and not isinstance(
            node.value, bool)
    if isinstance(node, ast.BinOp) and isinstance(
            node.op, (ast.Mult, ast.Add)):
        return _numeric(node.left) and _numeric(node.right)
    if isinstance(node, ast.UnaryOp) and isinstance(
            node.op, (ast.UAdd, ast.USub)):
        return _numeric(node.operand)
    return False


def _findings(path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    out = []
    for node in tree.body:
        targets = []
        val = None
        if isinstance(node, ast.Assign):
            targets, val = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, val = [node.target], node.value
        if val is None or not _numeric(val):
            continue
        for target in targets:
            if isinstance(target, ast.Name) and _CLASS.search(target.id):
                out.append(
                    f"{path}: module-level tunable constant "
                    f"{target.id} defined outside tunables.py - "
                    f"register its default in the tunables home "
                    f"and read tunables.value at use")
    return out


def _python_files(root):
    for base in (root / "sync", root / "bin"):
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.name in _HOME or not path.is_file():
                continue
            if path.suffix == ".py":
                yield path
            elif path.suffix == "" and path.read_bytes()[:40].find(
                    b"python") >= 0:
                yield path


def run_all(root):
    findings = []
    for path in _python_files(Path(root)):
        findings.extend(_findings(path))
    for line in findings:
        print(line)
    if findings:
        print(f"tunables-home: {len(findings)} finding(s)")
        return 1
    print("tunables-home: clean")
    return 0
