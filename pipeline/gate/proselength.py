#!/usr/bin/env python3
"""Prose-length component: docstring and comment caps
over the tracked tree, with a shrink-only register."""
from __future__ import annotations

import ast
import io
import json
import os
import sys
import tokenize
from pathlib import Path

from .linecap import enumerate_tracked_files, expand_equals

MODULE_CAP = 4
DEF_CAP = 3
COMMENT_CAP = 3
TEST_MODULE_CAP = 3
TEST_DEF_CAP = 2
TEST_COMMENT_CAP = 2

SCRIPT_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs")
SCRIPT_HEAD_CAP = 4
SCRIPT_BLOCK_CAP = 3
SCRIPT_COMMENT_CAP = 3
TEST_SCRIPT_HEAD_CAP = 3
TEST_SCRIPT_BLOCK_CAP = 2
TEST_SCRIPT_COMMENT_CAP = 2

PYTHON_SUFFIXES = (".py",)
REGISTER_REL = "pipeline/gate/prose-baseline.json"

# path -> reason its module docstring is exempt (CLI usage text).
EXEMPT = {
    "check.py": "module docstring is the gate's --help text",
}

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


def population(root):
    files = []
    for relpath in enumerate_tracked_files(str(root)):
        if _is_archive(relpath):
            continue
        if Path(relpath).suffix not in PYTHON_SUFFIXES + SCRIPT_SUFFIXES:
            continue
        if not os.path.isfile(os.path.join(str(root), relpath)):
            continue
        files.append(relpath)
    return files


def _content_lines(source_lines, start, end):
    span = source_lines[start - 1:end]
    if len(span) == 1:
        return 1 if span[0].strip().strip('"').strip("'").strip() else 0
    total = 0
    for text in span:
        stripped = text.strip()
        if not stripped or stripped in {'"""', "'''"}:
            continue
        if stripped.startswith(('"""', "'''")) \
                and stripped.endswith(('"""', "'''")):
            continue
        total += 1
    return total


def _docstring_blocks(relpath, tree, source_lines):
    test = _is_test(relpath)
    module_cap = TEST_MODULE_CAP if test else MODULE_CAP
    def_cap = TEST_DEF_CAP if test else DEF_CAP
    blocks = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef,
                                 ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(node, "body", None)
        if not body:
            continue
        first = body[0]
        if not (isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            continue
        is_module = isinstance(node, ast.Module)
        if is_module and relpath in EXEMPT:
            continue
        count = _content_lines(source_lines, first.lineno,
                               first.end_lineno or first.lineno)
        kind = "module" if is_module else "def"
        cap = module_cap if is_module else def_cap
        if count > cap:
            blocks.append((kind, first.lineno, count, cap))
    return blocks


def _comment_runs(source, source_lines):
    standalone = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            row, col = token.start
            if source_lines[row - 1][:col].strip():
                continue
            standalone.append(row)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []
    runs = []
    for line in standalone:
        if runs and line == runs[-1][0] + runs[-1][1]:
            first, count = runs[-1]
            runs[-1] = (first, count + 1)
        else:
            runs.append((line, 1))
    return runs


def _python_blocks(relpath, source):
    source_lines = source.splitlines()
    blocks = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        tree = None
    if tree is not None:
        blocks.extend(_docstring_blocks(relpath, tree, source_lines))
    cap = TEST_COMMENT_CAP if _is_test(relpath) else COMMENT_CAP
    for line, count in _comment_runs(source, source_lines):
        if count > cap:
            blocks.append(("comment", line, count, cap))
    return blocks


def _script_comments(source):
    units = []
    i, n, line = 0, len(source), 1
    seen_code = False
    head_open = True
    line_start = 0

    def note(kind, start, prose):
        nonlocal head_open
        units.append((kind, start, prose, head_open and not seen_code))
        head_open = False

    while i < n:
        ch = source[i]
        if ch == "\n":
            line += 1
            i += 1
            line_start = i
            continue
        if ch in "'\"`":
            seen_code = True
            quote = ch
            i += 1
            depth = 0
            while i < n:
                c = source[i]
                if c == "\n":
                    line += 1
                    line_start = i + 1
                    i += 1
                    if quote != "`":
                        break
                    continue
                if c == "\\":
                    i += 2
                    continue
                if quote == "`" and c == "$" and source[i + 1:i + 2] == "{":
                    depth += 1
                    i += 2
                    continue
                if quote == "`" and depth and c == "}":
                    depth -= 1
                    i += 1
                    continue
                if c == quote and not depth:
                    i += 1
                    break
                i += 1
            continue
        if ch == "/" and source[i + 1:i + 2] == "/":
            start = line
            standalone = not source[line_start:i].strip()
            end = source.find("\n", i)
            if end == -1:
                end = n
            if standalone:
                note("line", start, 1)
            i = end
            continue
        if ch == "/" and source[i + 1:i + 2] == "*":
            start = line
            close = source.find("*/", i + 2)
            if close == -1:
                close = n - 2
            inner = source[i + 2:close]
            prose = 0
            for text in inner.split("\n"):
                if text.strip().strip("*").strip():
                    prose += 1
            line += source[i:close + 2].count("\n")
            note("block", start, prose)
            i = close + 2
            line_start = source.rfind("\n", 0, i) + 1
            continue
        if not ch.isspace():
            seen_code = True
        i += 1
    return units


def _is_script_test(relpath):
    parts = relpath.split("/")
    return "tests" in parts or any(
        part.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
        for part in parts)


def _script_blocks(relpath, source):
    test = _is_script_test(relpath)
    head_cap = TEST_SCRIPT_HEAD_CAP if test else SCRIPT_HEAD_CAP
    block_cap = TEST_SCRIPT_BLOCK_CAP if test else SCRIPT_BLOCK_CAP
    comment_cap = TEST_SCRIPT_COMMENT_CAP if test else SCRIPT_COMMENT_CAP
    blocks = []
    run_start, run_len, run_head = 0, 0, False

    def flush():
        nonlocal run_start, run_len, run_head
        cap = head_cap if run_head else comment_cap
        kind = "script-head" if run_head else "script-run"
        if run_len > cap:
            blocks.append((kind, run_start, run_len, cap))
        run_start, run_len, run_head = 0, 0, False

    for kind, start, prose, at_head in _script_comments(source):
        if kind == "line":
            if run_len and start == run_start + run_len:
                run_len += 1
            else:
                flush()
                run_start, run_len, run_head = start, 1, at_head
            continue
        flush()
        cap = head_cap if at_head else block_cap
        if prose > cap:
            blocks.append(("script-head" if at_head else "script-block",
                           start, prose, cap))
    flush()
    return blocks


def measure(root):
    """relpath -> {kind: (max count, first line, cap)} for
    every over-cap kind in the tracked population."""
    root = Path(root)
    measured = {}
    files = population(root)
    for relpath in files:
        try:
            source = (root / relpath).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if relpath.endswith(PYTHON_SUFFIXES):
            blocks = _python_blocks(relpath, source)
        else:
            blocks = _script_blocks(relpath, source)
        kinds = {}
        for kind, line, count, cap in blocks:
            if kind not in kinds or count > kinds[kind][0]:
                kinds[kind] = (count, line, cap)
        if kinds:
            measured[relpath] = kinds
    return measured, len(files)


def load_register(root):
    path = Path(root) / REGISTER_REL
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def scan(root, register=None):
    """(rows, failures, scanned): rows are (rule, relpath,
    lineno, detail). A file over a cap with no register row,
    a registered kind grown past its recorded face, and a
    register row that no longer matches the measured face
    (shrink, cure, or removal) are all failures — the
    register is restated by --emit-register in the change
    that moves a face."""
    measured, scanned = measure(root)
    if register is None:
        register = load_register(root)
    rows = []
    for relpath in sorted(measured):
        kinds = measured[relpath]
        recorded = register.get(relpath)
        for kind in sorted(kinds):
            count, line, cap = kinds[kind]
            face = recorded.get(kind) if isinstance(recorded, dict) \
                else None
            if face is None:
                rows.append((f"prose-length/{kind}", relpath, line,
                             f"{count} lines over cap {cap}, "
                             "no register row"))
            elif count > face:
                rows.append((f"prose-length/{kind}", relpath, line,
                             f"{count} lines, register face {face}: "
                             "registered prose may not grow"))
            elif count < face:
                rows.append(("prose-length/stale-register", relpath,
                             line, f"{kind} face {face}, measured "
                             f"{count}: restate the register"))
    for relpath in sorted(register):
        if relpath not in measured:
            rows.append(("prose-length/stale-register", relpath, 1,
                         "registered file no longer over any cap: "
                         "drop the row"))
    rows.sort(key=lambda row: (row[1], row[2], row[0]))
    return rows, rows, scanned


def render(rows, failures, scanned=None):
    lines = []
    for rule, relpath, lineno, detail in rows:
        lines.append(f"{rule}: {relpath}:{lineno} ({detail})")
    if failures:
        lines.append(f"prose-length: {len(failures)} finding(s)")
    elif scanned is not None:
        lines.append(f"prose-length: ok ({scanned} files scanned)")
    else:
        lines.append("prose-length: ok")
    return lines


def emit_register(root):
    measured, _ = measure(root)
    register = {}
    for relpath in sorted(measured):
        register[relpath] = {
            kind: face[0]
            for kind, face in sorted(measured[relpath].items())}
    path = Path(root) / REGISTER_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(register, indent=1, sort_keys=True)
                    + "\n", encoding="utf-8")
    return len(register)


def main(argv):
    root = os.getcwd()
    emit = False
    args = expand_equals(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        elif arg == "--emit-register":
            emit = True
        else:
            print("usage: proselength.py [--root DIR] "
                  "[--emit-register]", file=sys.stderr)
            return 2
    if emit:
        count = emit_register(root)
        print(f"prose-length: register restated ({count} files)")
        return 0
    rows, failures, scanned = scan(root)
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
