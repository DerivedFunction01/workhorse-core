"""No code reads the run-record store as JSON files:
the records layer's wrapper is the only door, and
the store's database face grows no full reads."""

import ast
import json
import sys
from pathlib import Path

VENUE = Path(__file__).resolve().parents[2]
REPO = Path(__file__).resolve().parents[4]
SELF = Path(__file__).resolve()
PIPELINE = Path(__file__).resolve().parents[3]
GATE_JSON = REPO / "pipeline" / "gate" / "gate.json"
STORE_SHAPE = "json-glob-parse"
DB_SHAPE = "db-full-materialize"
IMPORTER = {
    "pipeline/venue/sync/runner/records_migrate.py",
    "pipeline/venue/bin/venue-records-migrate",
}
STANDING_PRODUCTION = {
    "pipeline/venue/ops/store_prune.py":
        "plan inventory reader; the gate shape misses its"
        " split glob/parse, and its move closes at step 7",
    "pipeline/venue/bin/land-record":
        "plan inventory reader; closes at the cutover",
    "pipeline/venue/bin/venue-liveness":
        "plan inventory reader; closes at the cutover",
    "pipeline/venue/sync/runner/routecheck.py":
        "the seam's file-backend branch; retires with the"
        " file backend at step 8",
    "pipeline/venue/sync/lease/lifecycle/venue_state.py":
        "lease lifecycle reader of single records; the"
        " lease readers carry no conversion step",
}
FAMILY_DIRS = ("tests/runner/", "tests/test_runner_fake/")
DECLARED_TEST_RESIDUE = {
    "tests/lease/test_extend_guard.py":
        "lease suite: plants records for the lease readers",
    "tests/lease/test_identity_unit.py":
        "lease suite: plants records for the lease readers",
    "tests/lease/test_liveness.py":
        "lease suite: plants records for the liveness reader",
    "tests/sync/test_sync_claims_unit.py":
        "lease suite: plants records for the claims evidence read",
    "tests/sync/test_venue_s5_unit.py":
        "lease suite: plants records for the lease readers",
    "tests/test_lease_fake/test_concurrent.py":
        "lease suite: plants records for the lease readers",
    "tests/test_lease_unit/test_acquire_load.py":
        "lease suite: plants records for the lease readers",
    "tests/test_lease_unit/test_orphans.py":
        "lease suite: plants records for the orphan census",
    "tests/test_lease_unit/test_registration_merge.py":
        "lease suite: plants records for the lease readers",
    "tests/test_lease_unit/test_state.py":
        "lease suite: plants records for the lease readers",
    "tests/test_lease_unit/test_venue_state_parity.py":
        "lease suite: plants records for the lease readers",
    "tests/test_lease_unit/test_venue_state_process_read.py":
        "lease suite: plants records for the lease readers",
    "tests/test_lease_unit/unit_harness.py":
        "lease suite harness: plants records for the lease readers",
    "tests/test_ops/test_store_prune.py":
        "plants records for ops/store_prune; converts with"
        " its production move at step 7",
    "tests/test_ops/test_transport_report.py":
        "plants records for ops/transport_report; converts"
        " with its production move at step 7",
}
_TIE_DUMP = ("id='RUNS'", "id='runs_dir'", "id='RESULTS'",
             "value='runs'", "results/runs", "results\\runs")


def _strip_docstrings(tree):
    """Drop docstrings: prose naming the store is not a read."""
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body \
                and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            node.body = body[1:]


def _tied_dump(dump):
    return any(marker in dump for marker in _TIE_DUMP)


def _scope_bodies(tree):
    yield tree.body
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.body


def _walk_scope(body):
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _is_parse_call(call, direct=False):
    """A content-parse call; load-named calls count only
    as a glob's companion evidence, never as a direct read."""
    func = call.func
    if isinstance(func, ast.Attribute):
        if func.attr in ("loads", "load") \
                and isinstance(func.value, ast.Name) \
                and func.value.id == "json":
            return True
        if func.attr in ("read_text", "read_bytes"):
            return True
        return False if direct else "load" in func.attr
    return False if direct else (
        isinstance(func, ast.Name) and "load" in func.id)


def _is_read_open(call):
    """open() in a reading mode; a write is not a read."""
    if not (isinstance(call.func, ast.Name) and call.func.id == "open"):
        return False
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant) \
            and isinstance(call.args[1].value, str):
        return call.args[1].value.startswith("r")
    return True


def store_reader_forms(text):
    """The store-read forms in one Python source: a tied
    *.json glob with parse evidence, or a tied direct read."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    _strip_docstrings(tree)
    forms = set()
    file_glob = False
    file_parse = False
    for body in _scope_bodies(tree):
        nodes = list(_walk_scope(body))
        tied = set()
        for node in nodes:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                    and isinstance(node.targets[0], ast.Name) \
                    and _tied_dump(ast.dump(node.value)):
                tied.add(node.targets[0].id)

        def expr_tied(node):
            return _tied_dump(ast.dump(node)) or (
                isinstance(node, ast.Name) and node.id in tied)

        calls = [n for n in nodes if isinstance(n, ast.Call)]
        globs = [c for c in calls
                 if isinstance(c.func, ast.Attribute)
                 and c.func.attr in ("glob", "iglob")
                 and "*.json" in ast.dump(c)]
        tied_globs = [c for c in globs
                      if expr_tied(c.func.value)
                      or (isinstance(c.func.value, ast.Name)
                          and c.func.value.id == "glob"
                          and c.args and expr_tied(c.args[0]))]
        parses = [c for c in calls if _is_parse_call(c)]
        parses += [c for c in calls if _is_read_open(c)]
        if tied_globs:
            file_glob = True
        if parses:
            file_parse = True
        if tied_globs and parses:
            forms.add("glob")
        for call in calls:
            if not _is_parse_call(call, direct=True) \
                    and not _is_read_open(call):
                continue
            func = call.func
            if isinstance(func, ast.Attribute) \
                    and func.attr in ("read_text", "read_bytes") \
                    and expr_tied(func.value):
                forms.add("direct")
            elif call.args and expr_tied(call.args[0]):
                forms.add("direct")
    if file_glob and file_parse:
        forms.add("glob")
    return forms


def _consts(tree):
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def involved_source(text):
    """A test source references the run-record store."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    consts = _consts(tree)
    if any("results/runs" in c or "results\\runs" in c for c in consts):
        return True
    if "runs" in consts and "results" in consts:
        return True
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    if names & {"RUNS", "runs_dir"}:
        return True
    binop_runs = any(
        isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)
        and ".json" in ast.dump(n)
        and any((isinstance(s, ast.Constant) and s.value == "runs")
                or (isinstance(s, ast.Name)
                    and s.id in ("runs", "RUNS", "runs_dir"))
                for s in ast.walk(n))
        for n in ast.walk(tree))
    json_use = any(isinstance(n, ast.Import)
                   and any(a.name == "json" for a in n.names)
                   for n in ast.walk(tree)) \
        or any("*.json" in c for c in consts)
    return binop_runs and json_use


def _gate_leg():
    """The repoperfshapes leg of the gate register."""
    data = json.loads(GATE_JSON.read_text(encoding="utf-8"))
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("leg") == "repoperfshapes":
                return node
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    raise AssertionError("gate.json carries no repoperfshapes leg")


def _path_matches(path, pattern):
    if pattern.endswith("/**"):
        return path.startswith(pattern[:-3].rstrip("/") + "/")
    if pattern.endswith("/*"):
        return path.startswith(pattern[:-2].rstrip("/") + "/")
    return path == pattern


def _declared_paths(shape):
    """Register paths declared for one shape, either class."""
    leg = _gate_leg()
    entries = list(leg.get("exceptions", [])) \
        + list(leg.get("priced_exceptions", []))
    return [e.get("path", "") for e in entries
            if e.get("shape", shape) == shape]


def _is_declared(repo_rel, patterns):
    return any(_path_matches(repo_rel, p) for p in patterns)


def _production_files(venue):
    """Python sources under sync/bin/ops, plus the other
    bin and shell forms by their textual face."""
    for scope in ("sync", "bin", "ops"):
        root = venue / scope
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file():
                yield scope, path


def production_hits(venue):
    """Repo-relative paths of store readers under the
    production scopes of one venue tree."""
    hits = set()
    for scope, path in _production_files(venue):
        rel = "pipeline/venue/" + str(path.relative_to(venue))
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".py":
            if store_reader_forms(text):
                hits.add(rel)
        elif scope == "bin":
            lines = text.splitlines()
            if lines and "python" in lines[0]:
                if store_reader_forms(text):
                    hits.add(rel)
            elif "results/runs" in text:
                hits.add(rel)
        elif path.suffix == ".sh" and "results/runs" in text:
            hits.add(rel)
    return hits


def store_test_files(venue):
    """Venue-relative paths of store-referencing test sources."""
    hits = set()
    tests = venue / "tests"
    if not tests.is_dir():
        return hits
    for path in sorted(tests.rglob("*.py")):
        if path.resolve() == SELF:
            continue
        if involved_source(path.read_text(encoding="utf-8",
                                          errors="replace")):
            hits.add(str(path.relative_to(venue)))
    return hits


def db_hits(venue):
    """Repo-relative paths with a db-full-materialize hit
    in the store's reader population."""
    sys.path.insert(0, str(PIPELINE))
    try:
        from gate.perfshapes import scan_python_source
    finally:
        sys.path.remove(str(PIPELINE))
    hits = set()
    runner_root = venue / "sync" / "runner"
    if not runner_root.is_dir():
        return hits
    for path in sorted(runner_root.rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(shape == DB_SHAPE
               for _, shape in scan_python_source(text)):
            hits.add("pipeline/venue/" + str(
                path.relative_to(venue)))
    return hits


def test_no_undeclared_store_reads_in_production():
    hits = production_hits(VENUE)
    declared = _declared_paths(STORE_SHAPE)
    undeclared = {h for h in hits
                  if h not in IMPORTER
                  and h not in STANDING_PRODUCTION
                  and not _is_declared(h, declared)}
    assert not undeclared, (
        "store readers outside every declaration: "
        + ", ".join(sorted(undeclared)))
    stale = {p for p in STANDING_PRODUCTION if p not in hits}
    assert not stale, (
        "standing entries whose reads are gone; retire them: "
        + ", ".join(sorted(stale)))


def test_no_undeclared_store_references_in_tests():
    hits = store_test_files(VENUE)
    undeclared = {h for h in hits
                  if h not in DECLARED_TEST_RESIDUE
                  and not any(h.startswith(d) for d in FAMILY_DIRS)}
    assert not undeclared, (
        "store-referencing test files outside the census: "
        + ", ".join(sorted(undeclared)))
    stale = {p for p in DECLARED_TEST_RESIDUE if p not in hits}
    assert not stale, (
        "declared residue no longer referencing the store; "
        "retire it: " + ", ".join(sorted(stale)))


def test_no_undeclared_db_materialize_in_runner():
    hits = db_hits(VENUE)
    declared = _declared_paths(DB_SHAPE)
    undeclared = {h for h in hits if not _is_declared(h, declared)}
    assert not undeclared, (
        "full-materialize reads in the runner population "
        "outside the register: " + ", ".join(sorted(undeclared)))


def test_detector_convicts_planted_readers(tmp_path):
    """Both directions stand: a planted glob reader and a
    planted full-materialize read convict; a clean tree passes."""
    venue = tmp_path / "venue"
    (venue / "sync" / "runner").mkdir(parents=True)
    (venue / "ops").mkdir()
    (venue / "bin").mkdir()
    planted = venue / "sync" / "runner" / "planted.py"
    planted.write_text(
        "import json\n"
        "from pathlib import Path\n"
        "RUNS = Path('results') / 'runs'\n"
        "def read_all():\n"
        "    return [json.loads(p.read_text())\n"
        "            for p in RUNS.glob('*.json')]\n",
        encoding="utf-8")
    dbplant = venue / "sync" / "runner" / "dbplant.py"
    dbplant.write_text(
        "def read_all(conn):\n"
        "    rows = conn.execute('select * from runs').fetchall()\n"
        "    return rows\n",
        encoding="utf-8")
    assert production_hits(venue) == {
        "pipeline/venue/sync/runner/planted.py"}
    assert db_hits(venue) == {
        "pipeline/venue/sync/runner/dbplant.py"}
    clean = tmp_path / "clean"
    (clean / "sync").mkdir(parents=True)
    assert production_hits(clean) == set()
    assert store_test_files(clean) == set()
