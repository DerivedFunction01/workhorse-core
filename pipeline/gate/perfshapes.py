#!/usr/bin/env python3
"""Perf-shapes component: convicts the shapes the
performance review's findings stand on, so a cured
shape cannot return unnoticed. Declared exceptions
carry the findings until their cures land."""
import ast
import os
import re

from .linecap import (enumerate_files, enumerate_tracked_files,
                      read_text_safe)

# The component itself carries the shapes as pattern
# strings; it is never scanned.
HOMES = {"pipeline/gate/perfshapes.py", "perfshapes.py"}

SHAPES = {
    "json-glob-parse": "F-01/F-15",
    "jsonl-full-read": "F-03/F-17",
    "ledger-awk-scan": "F-02",
    "find-printf-sort-max": "F-04/F-12",
    "ls-remote-per-branch": "F-05",
    "unbounded-order-by": "F-07",
    "no-timeout-git-find": "F-06",
    "db-full-materialize": "F-18",
}

# Attribute names that are a store's own full-read
# verbs: materializing their result is the convicted
# form whatever the underlying store is.
_FULL_READ_VERBS = ("read_all", "load_all", "fetch_all",
                    "all_records", "iter_all")

_AGGREGATE_RE = re.compile(
    r"^\s*select\s+(distinct\s+)?(count|sum|avg|min|max)\s*\(")

TRIM_OPS_PREFIX = "pipeline/scheduling/ops/"


def _is_production(rel):
    """Production scope: no test trees, no fixtures."""
    parts = rel.split("/")
    base = parts[-1]
    if "tests" in parts or "test" in parts:
        return False
    if base.startswith("test_") or base.endswith("_test.py"):
        return False
    if "fixtures" in parts:
        return False
    return True


def _is_source(rel):
    return rel.endswith(".py") or rel.endswith(".sh")


# --- Python shapes (AST) ---

def _walk_scope(body):
    """Walk one scope's nodes without descending into
    nested function or class definitions (their own
    scopes, yielded separately)."""
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef,
                             ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _func_scopes(tree):
    """Yield node lists per function, plus the module."""
    yield list(_walk_scope(tree.body))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield list(_walk_scope(node.body))


def _calls(nodes, pred):
    return [n for n in nodes
            if isinstance(n, ast.Call) and pred(n)]


def _is_json_glob(call):
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else \
        getattr(func, "id", "")
    if name not in ("glob", "iglob"):
        return False
    return any(isinstance(a, ast.Constant)
               and isinstance(a.value, str)
               and "*.json" in a.value for a in call.args)


def _is_parse_evidence(call):
    func = call.func
    if isinstance(func, ast.Attribute):
        if func.attr in ("loads", "load") and \
                isinstance(func.value, ast.Name) \
                and func.value.id == "json":
            return True
        if func.attr == "read_text" or "load" in func.attr:
            return True
    if isinstance(func, ast.Name) and "load" in func.id:
        return True
    return False


def _assigned_texts(body):
    """Map simple names to the source text of the value
    they are assigned in this scope."""
    out = {}
    for node in body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            out[node.targets[0].id] = ast.dump(node.value)
    return out


def _sql_text(node):
    """The constant text of a SQL argument: a plain
    string, or the constant parts of a formatted or
    concatenated expression joined in order."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp):
        return _sql_text(node.left) + " " + _sql_text(node.right)
    if isinstance(node, ast.JoinedStr):
        return " ".join(_sql_text(v) for v in node.values)
    return ""


def _scan_python_shapes(tree):
    findings = []
    funcs = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    class_of = {}
    for cls in (n for n in ast.walk(tree)
                if isinstance(n, ast.ClassDef)):
        for sub in ast.walk(cls):
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                class_of[id(sub)] = cls.name
    scopes = [(None, None, list(_walk_scope(tree.body)))]
    scopes += [(f.name, class_of.get(id(f)),
                list(_walk_scope(f.body))) for f in funcs]
    for fname, cname, body in scopes:
        globs = _calls(body, _is_json_glob)
        if globs and _calls(body, _is_parse_evidence):
            for call in globs:
                findings.append((call.lineno, "json-glob-parse"))
        assigned = _assigned_texts(body)
        for call in _calls(body, lambda c: isinstance(
                c.func, ast.Attribute)
                and c.func.attr in ("read_text", "read_bytes")):
            recv = ast.dump(call.func.value)
            traced = ""
            if isinstance(call.func.value, ast.Name):
                traced = assigned.get(call.func.value.id, "")
            if "jsonl" in recv or "outbox" in recv \
                    or "journal" in recv or "jsonl" in traced \
                    or "outbox" in traced or "journal" in traced \
                    or (fname and "jsonl" in fname) \
                    or (cname and "outbox" in cname.lower()):
                findings.append((call.lineno, "jsonl-full-read"))
        sql_names = {}
        for node in body:
            if isinstance(node, ast.Assign) \
                    and len(node.targets) == 1 \
                    and isinstance(node.targets[0], ast.Name):
                text = _sql_text(node.value)
                if text:
                    sql_names[node.targets[0].id] = text
        for call in _calls(body, lambda c: True):
            func = call.func
            if isinstance(func, ast.Attribute) and \
                    func.attr in ("execute", "executemany"):
                for arg in call.args:
                    sql = _sql_text(arg)
                    if not sql and isinstance(arg, ast.Name):
                        sql = sql_names.get(arg.id, "")
                    sql = sql.lower()
                    if "order by" in sql and "limit" not in sql \
                            and ("from events" in sql
                                 or "join events" in sql):
                        findings.append(
                            (call.lineno, "unbounded-order-by"))
        findings.extend(_db_materialize(body, sql_names))
    return findings


def _unbounded_select(sql):
    """A SELECT with no LIMIT and no bounding form:
    aggregates, grouped aggregates, and key-bound
    reads are bounded; a literal-equality scan is not."""
    sql = sql.strip().lower()
    if not sql.startswith("select"):
        return False
    if "limit" in sql:
        return False
    if "= ?" in sql or "=?" in sql:
        return False
    if _AGGREGATE_RE.match(sql):
        return False
    if "group by" in sql and ("count(" in sql or "sum(" in sql
                              or "avg(" in sql or "min(" in sql
                              or "max(" in sql):
        return False
    return True


def _execute_sql(call, sql_names):
    """The SQL text of an execute call in this scope."""
    func = call.func
    if not (isinstance(func, ast.Attribute)
            and func.attr in ("execute", "executemany")):
        return ""
    for arg in call.args:
        sql = _sql_text(arg)
        if not sql and isinstance(arg, ast.Name):
            sql = sql_names.get(arg.id, "")
        if sql:
            return sql
    return ""


def _db_materialize(body, sql_names):
    """F-18: fetchall over an unbounded SELECT, list()
    around an execute of one, or list() around a
    full-read verb. Bounded forms never convict."""
    findings = []
    unbounded = False
    for call in _calls(body, lambda c: True):
        if _unbounded_select(_execute_sql(call, sql_names)):
            unbounded = True
    for node in body:
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) \
                and func.attr == "fetchall" and unbounded:
            findings.append((node.lineno, "db-full-materialize"))
        if isinstance(func, ast.Name) and func.id == "list" \
                and len(node.args) == 1:
            inner = node.args[0]
            if isinstance(inner, ast.Call):
                if _unbounded_select(
                        _execute_sql(inner, sql_names)):
                    findings.append(
                        (node.lineno, "db-full-materialize"))
                elif isinstance(inner.func, ast.Attribute) \
                        and inner.func.attr in _FULL_READ_VERBS:
                    findings.append(
                        (node.lineno, "db-full-materialize"))
    return findings


def scan_python_source(text):
    """[(lineno, shape)] — the Python shape checks."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    return _scan_python_shapes(tree)


# --- Shell shapes (line forms) ---

_LEDGER_AWK_RE = re.compile(r"\bawk\b.*(LEDGER_FILE|ledger\.jsonl)")
_PIPE_SORT_RE = re.compile(r"\bfind\b.*-printf.*\|\s*sort\b")
_SCRATCH_SORT_RE = re.compile(r"\bsort\s+-[a-z]*r[a-z]*\s+\"?\$")
_PRINTF_RE = re.compile(r"-printf\s+'%T@|-printf\s+\"%T@|-printf\s+%T@")
_LS_REMOTE_RE = re.compile(r"ls-remote.*refs/heads/\$")
_SUBST_RE = re.compile(r"\$\(|<\s*\(")
_GIT_WORD_RE = re.compile(r"\$GIT\b|\bgit\s")
_FIND_ROOT_RE = re.compile(r"\bfind\s+\"?\$\{?(WS_ROOT|\w+_ROOT)\b")


def _logical_lines(text):
    """(first_lineno, joined_text) per logical line:
    backslash continuations folded into their head."""
    out = []
    buf = None
    start = 0
    for i, ln in enumerate(text.splitlines(), 1):
        if buf is None:
            buf, start = ln, i
        else:
            buf += ln
        if ln.rstrip().endswith("\\"):
            buf = buf.rstrip()[:-1]
            continue
        out.append((start, buf))
        buf = None
    if buf is not None:
        out.append((start, buf))
    return out


def scan_shell_source(text, rel=""):
    """[(lineno, shape)] — the shell shape checks."""
    findings = []
    logical = _logical_lines(text)
    has_printf = any(_PRINTF_RE.search(ln) for _, ln in logical)
    in_trim_ops = rel.startswith(TRIM_OPS_PREFIX)
    for i, ln in logical:
        if ln.strip().startswith("#"):
            continue
        if _LEDGER_AWK_RE.search(ln):
            findings.append((i, "ledger-awk-scan"))
        if _PIPE_SORT_RE.search(ln):
            findings.append((i, "find-printf-sort-max"))
        elif has_printf and _SCRATCH_SORT_RE.search(ln):
            findings.append((i, "find-printf-sort-max"))
        if _LS_REMOTE_RE.search(ln):
            findings.append((i, "ls-remote-per-branch"))
        if in_trim_ops and "timeout" not in ln:
            subst = _SUBST_RE.search(ln)
            if subst and _GIT_WORD_RE.search(ln[subst.start():]):
                findings.append((i, "no-timeout-git-find"))
            elif _FIND_ROOT_RE.search(ln):
                findings.append((i, "no-timeout-git-find"))
    return findings


# --- Evaluation over the exception declarations ---

def _path_matches(path, pattern):
    if pattern.endswith("/**"):
        return path.startswith(pattern[:-3].rstrip("/") + "/")
    if pattern.endswith("/*"):
        return path.startswith(pattern[:-2].rstrip("/") + "/")
    return path == pattern


def evaluate(files, exceptions, priced=()):
    """(rows, failures): hits folded against the
    per-path declarations, finding exceptions first,
    then priced ones. An unmatched declaration is stale."""
    rows = []
    failures = []
    declared_lists = [("finding", list(exceptions)),
                      ("priced", list(priced))]
    used = set()
    for rel in sorted(files):
        if rel in HOMES or not _is_production(rel):
            continue
        text = files[rel]
        if rel.endswith(".py"):
            hits = scan_python_source(text)
        else:
            hits = scan_shell_source(text, rel)
        for lineno, shape in hits:
            declared = None
            for cls, decls in declared_lists:
                for idx, ex in enumerate(decls):
                    if _path_matches(rel, ex.get("path", "")) \
                            and ex.get("shape", shape) == shape:
                        declared = (cls, ex.get("kind", ""))
                        used.add((cls, idx))
                        break
                if declared:
                    break
            rows.append((rel, lineno, shape, declared))
            if declared is None:
                failures.append((rel, lineno, shape))
    for cls, decls in declared_lists:
        for idx, ex in enumerate(decls):
            if (cls, idx) not in used:
                rows.append((ex.get("path", ""), 0,
                             "stale-exception",
                             (cls, ex.get("kind", ""))))
                failures.append((ex.get("path", ""), 0,
                                 "stale-exception"))
    return rows, failures


def burn_down(exceptions):
    """Standing exceptions grouped by the finding IDs
    their kind strings name."""
    counts = {}
    for ex in exceptions:
        named = re.findall(r"F-\d+", ex.get("kind", ""))
        key = "/".join(sorted(set(named))) or "unnamed"
        counts[key] = counts.get(key, 0) + 1
    return counts


def scan(root, repo_root, exceptions=(), priced=(),
         exclude=(), tracked=False):
    """(rows, failures, scanned) over the sources under
    root; an unreadable source is skipped, named by
    an unreadable-skipped note row."""
    files = {}
    scanned = 0
    skipped = []
    enumerate = enumerate_tracked_files if tracked \
        else enumerate_files
    for rel in enumerate(str(root)):
        repo_rel = os.path.relpath(
            os.path.join(str(root), rel), str(repo_root)
        ).replace(os.sep, "/")
        if any(repo_rel == ex or repo_rel.startswith(ex + "/")
               for ex in exclude):
            continue
        full = os.path.join(str(root), rel)
        if not os.path.isfile(full) or not _is_source(rel):
            continue
        text = read_text_safe(full)
        if text is None:
            skipped.append(repo_rel)
            continue
        files[repo_rel] = text
        scanned += 1
    rows, failures = evaluate(
        files, list(exceptions), list(priced))
    rows += [(path, 0, "unreadable-skipped", None)
             for path in skipped]
    return rows, failures, scanned


def render(rows, failures, scanned=None, exceptions=(),
           priced=()):
    """The leg's output block: declared hits as notes,
    undeclared as failures, stale declarations named,
    and the burn-down of finding exceptions by finding."""
    lines = []
    for relpath, lineno, kind, declared in rows:
        if kind == "unreadable-skipped":
            lines.append(
                f"perf-shapes: note - {relpath}: "
                f"unreadable, skipped")
        elif kind == "stale-exception":
            cls, kind_text = declared
            lines.append(
                f"PERF-SHAPES: {relpath}: "
                f"stale {cls} exception (declared: "
                f"{kind_text}) — no matching pattern "
                f"in this file")
        elif declared is None:
            lines.append(
                f"PERF-SHAPES: {relpath}:{lineno}: "
                f"{kind} ({SHAPES.get(kind, '')}) "
                f"outside a recorded exception")
        else:
            cls, kind_text = declared
            lines.append(
                f"perf-shapes: note - {relpath}:{lineno}: "
                f"{kind} (declared {cls}: {kind_text})")
    counts = burn_down(list(exceptions))
    total = sum(counts.values())
    by = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    lines.append(
        f"perf-shapes: burn-down — {total} finding "
        f"exception(s) standing"
        + (f": {by}" if by else "")
        + f"; {len(list(priced))} priced exception(s)")
    if failures:
        lines.append(
            f"perf-shapes: {len(failures)} "
            f"undeclared violation(s)")
    elif scanned is not None:
        lines.append(
            f"perf-shapes: ok ({scanned} files scanned)")
    return lines
