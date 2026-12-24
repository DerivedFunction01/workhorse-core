"""Venue-parity guard (the owner's ruling):
align the venue kinds' features — no venue kind may carry a
feature the other lacks, enforced by a scanner, because
without enforcement all work drifts onto one kind. This
test is the scanner: a tracked feature register
(venue_parity_register.json, beside this file) carries one
entry per feature row of the venue-parity census, each with
its status today, and every row whose status is "both"
carries probes — checkable assertions that execute against
the tree as it stands (source reads and AST reads of the
adapters' own declarations; no sessions, no network).

The closed status set:

- "both": the feature exists on both kinds; its probes
  must pass on the tree.
- "intrinsic-exception": the counterpart cannot exist on
  the other kind, for the physical reason the entry names
  (the census's kind-intrinsic rows, plus the rows whose
  absence derives from one).
- "known-gap": a named, tracked gap — the entry names it
  and the guard pins the set of gaps to exactly the named
  four, so a gap can neither silently vanish (its cure
  must also retire the entry, in the open) nor silently
  multiply.

The guard fails when a "both" row's probe fails on either
kind; when the register and the adapter contract disagree
(an AdapterCapabilities field no register row names, or a
row naming a capability the contract no longer declares);
when a row carries a status outside the closed set; when
the census population is not covered exactly once; or when
the register's own summary disagrees with its rows.

The operator-action population is derived, not censused:
the action set is read by AST from the operator CLIs' own
declarations (bin/venue-lease's verb table, bin/venue-run's
DECL flags, the Colab router's DECLARATION flags), and
every derived action must be assigned to exactly one
register row (a row's "verbs"), with a one-kind action
standing only on an intrinsic-exception or known-gap row
that names its kind ("kinds"). The frozen census alone
could not see a one-kind action with no row — the
lease-layer session stop stood invisible that way until
the per-run stop cure — so the population now comes from
the declarations themselves.

The self-check tests are part of the guard: a scanner that
read nothing would pass vacuously, so the suite pins the
probe runner against a miniature tree, the capability
reader against a miniature adapter, and the validation
against a doctored register.
"""

import ast
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
REGISTER_PATH = Path(__file__).resolve().parent / "venue_parity_register.json"

STATUSES = ("both", "intrinsic-exception", "known-gap")

# The census population: numbered rows per layer (census
# sections 1-6). The register must cover each exactly once.
LAYER_ROWS = {1: 19, 2: 18, 3: 11, 4: 12, 5: 11, 6: 5}

# The named gap register: exactly these three, no more, no
# fewer. A cure retires its entry here and in the register
# in the same change; a new gap is named here deliberately.
GAP_KEYS = {
    "bridge-reestablishment",
    "daemonize-record-claim",
    "outputs-home-missed-collect",
    # Named in the open, with rows G4 and G7:
    # December's one-sided landings backfilled into the
    # register (the census the guard was born with could
    # not see past its own date; the surface set and the
    # gate's diff leg below are the cure for that class).
    "launch-setup-retry",
    "dead-reading-production",
}

CONTRACT_MODULE = "sync/runner/adapter_contract.py"
ADAPTER_MODULES = {
    "local": ("sync/runner/local_adapter.py", "LocalAdapter"),
    "colab": ("sync/runner/colab_adapter.py", "ColabAdapter"),
}
# The contract's closed vocabularies for its declared
# fields; a field whose vocabulary vanished is a contract
# the register can no longer be checked against.
CONTRACT_VOCABULARIES = ("ENDING_SEMANTICS", "RESUME_FORMS", "STOP_FORMS")

_FILE_PROBE_KEYS = {"file", "pattern"}
_ADAPTER_PROBE_KEYS = {"adapter", "capability", "value"}


def load_register(path=REGISTER_PATH):
    return json.loads(Path(path).read_text())


def _census_ids():
    return {
        f"{layer}.{n}"
        for layer, count in LAYER_ROWS.items()
        for n in range(1, count + 1)
    }


def _probe_problems(row_id, probe):
    """One probe's shape verdicts: the probe kinds are a
    closed set, and a pattern that does not compile is a
    register defect, not a probe failure."""
    if not isinstance(probe, dict):
        return [f"row {row_id}: probe is not an object: {probe!r}"]
    keys = set(probe)
    if keys == _FILE_PROBE_KEYS:
        if not isinstance(probe["file"], str) or not probe["file"]:
            return [f"row {row_id}: file probe names no file"]
        try:
            re.compile(probe["pattern"])
        except (re.error, TypeError) as exc:
            return [f"row {row_id}: probe pattern does not compile: {exc}"]
        return []
    if keys == _ADAPTER_PROBE_KEYS:
        if probe["adapter"] not in ADAPTER_MODULES:
            return [f"row {row_id}: adapter probe names {probe['adapter']!r}"]
        return []
    return [f"row {row_id}: probe keys {sorted(keys)} are not a known probe kind"]


def validate_register(register):
    """The register's internal consistency, as a list of
    problems (empty when consistent): the closed status
    set, the census population covered exactly once, every
    row's shape, and the summary's agreement with the
    rows it summarizes."""
    problems = []
    if register.get("statuses") != list(STATUSES):
        problems.append(
            f"register declares statuses {register.get('statuses')!r}, "
            f"not the closed set {list(STATUSES)!r}")
    rows = register.get("rows")
    if not isinstance(rows, list):
        return problems + ["register carries no rows list"]
    ids = [row.get("id") for row in rows]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        problems.append(f"duplicate row ids: {dupes}")
    census = _census_ids()
    present = {i for i in ids if i in census}
    if present != census:
        problems.append(
            f"census rows missing from the register: {sorted(census - present)}")
    for row in rows:
        row_id = row.get("id")
        if not isinstance(row_id, str) or not row_id:
            problems.append(f"row carries no id: {row!r}")
            continue
        if row_id in census:
            if row.get("layer") != int(row_id.split(".")[0]):
                problems.append(f"row {row_id}: layer {row.get('layer')!r} disagrees with its id")
        elif not re.fullmatch(r"G\d+", row_id):
            problems.append(f"row {row_id}: neither a census id nor a supplementary G-id")
        status = row.get("status")
        if status not in STATUSES:
            problems.append(f"row {row_id}: status {status!r} is outside the closed set")
        if not str(row.get("note") or "").strip():
            problems.append(f"row {row_id}: carries no note")
        if status == "both":
            probes = row.get("probes")
            if not probes:
                problems.append(f"row {row_id}: status 'both' with no probes")
            else:
                for probe in probes:
                    problems.extend(_probe_problems(row_id, probe))
        if status == "known-gap" and not row.get("gap"):
            problems.append(f"row {row_id}: status 'known-gap' names no gap")
        verbs = row.get("verbs")
        if verbs is not None and (
                not isinstance(verbs, list) or not verbs
                or any(not isinstance(v, str) or not v for v in verbs)):
            problems.append(
                f"row {row_id}: 'verbs' must be a non-empty list of operator action names")
        kinds = row.get("kinds")
        if kinds is not None and (
                not isinstance(kinds, list) or not kinds
                or any(k not in ("local", "colab") for k in kinds)
                or len(kinds) != len(set(kinds))):
            problems.append(
                f"row {row_id}: 'kinds' must be a duplicate-free subset of ['local', 'colab']")
    surface = register.get("surface_files")
    if not isinstance(surface, list) or not surface or \
            any(not isinstance(s, str) or not s for s in surface):
        problems.append("register carries no surface_files set")
    elif len(surface) != len(set(surface)):
        problems.append("surface_files carries duplicates")
    counts = {status: 0 for status in STATUSES}
    for row in rows:
        if row.get("status") in counts:
            counts[row["status"]] += 1
    summary = register.get("summary") or {}
    for status in STATUSES:
        if summary.get(status) != counts[status]:
            problems.append(
                f"summary says {status}={summary.get(status)!r}, rows count {counts[status]}")
    if summary.get("total") != len(rows):
        problems.append(
            f"summary says total={summary.get('total')!r}, rows count {len(rows)}")
    return problems


def _capabilities_call(tree, class_name):
    """The AdapterCapabilities(...) call a class body
    assigns to its `capabilities` attribute, or None."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for stmt in node.body:
                if not isinstance(stmt, ast.Assign):
                    continue
                if not any(isinstance(t, ast.Name) and t.id == "capabilities"
                           for t in stmt.targets):
                    continue
                call = stmt.value
                if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "AdapterCapabilities":
                    return call
    return None


def adapter_capability_value(root, module_rel, class_name, field):
    """One adapter's declared capability value, read from
    its AdapterCapabilities(...) call by AST. Returns
    (value, problem): exactly one is meaningful — a field
    the call does not declare, or declares as anything but
    a literal, is a problem, never a guessed value."""
    path = Path(root) / module_rel
    try:
        tree = ast.parse(path.read_text())
    except (OSError, SyntaxError) as exc:
        return None, f"{module_rel}: unreadable ({exc})"
    call = _capabilities_call(tree, class_name)
    if call is None:
        return None, f"{module_rel}: {class_name} declares no AdapterCapabilities"
    for keyword in call.keywords:
        if keyword.arg == field:
            try:
                return ast.literal_eval(keyword.value), None
            except (ValueError, SyntaxError):
                return None, (
                    f"{module_rel}: {class_name}.{field} is not declared "
                    "as a literal, so its value cannot be probed")
    return None, f"{module_rel}: {class_name} declares no {field!r} capability"


def capability_fields(root):
    """The AdapterCapabilities field set, read from the
    contract module by AST (its dataclass class body)."""
    tree = ast.parse((Path(root) / CONTRACT_MODULE).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "AdapterCapabilities":
            return {
                stmt.target.id
                for stmt in node.body
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
            }
    return set()


def _contract_vocabularies(root):
    tree = ast.parse((Path(root) / CONTRACT_MODULE).read_text())
    found = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in CONTRACT_VOCABULARIES:
                    found.add(target.id)
    return found


def capability_agreement_problems(root, register):
    """The register and the adapter contract, checked in
    both directions: every AdapterCapabilities field is
    named by at least one register row (a capability with
    no row is an unregistered feature surface), and every
    capability a row names still exists on the contract
    (a row naming a vanished capability is a stale
    register)."""
    problems = []
    fields = capability_fields(root)
    if not fields:
        return [f"{CONTRACT_MODULE}: AdapterCapabilities declares no fields"]
    named = {}
    for row in register["rows"]:
        capability = row.get("capability")
        if capability is not None:
            named.setdefault(capability, []).append(row["id"])
    for capability in sorted(set(named) - fields):
        problems.append(
            f"register rows {named[capability]} name capability {capability!r}, "
            "which AdapterCapabilities no longer declares")
    for field in sorted(fields - set(named)):
        problems.append(
            f"AdapterCapabilities declares {field!r}, which no register row names")
    missing_vocab = set(CONTRACT_VOCABULARIES) - _contract_vocabularies(root)
    if missing_vocab:
        problems.append(
            f"{CONTRACT_MODULE}: closed vocabularies missing: {sorted(missing_vocab)}")
    return problems


def _declaration_dict(root, rel, name):
    """The dict literal a module assigns to `name` at its
    top level (an operator CLI's declaration), or None."""
    try:
        tree = ast.parse((Path(root) / rel).read_text())
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return node.value if isinstance(node.value, ast.Dict) else None
    return None


def _dict_string_keys(node):
    if not isinstance(node, ast.Dict):
        return []
    return [k.value for k in node.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)]


def _subdict(decl, key):
    if not isinstance(decl, ast.Dict):
        return None
    for k, v in zip(decl.keys, decl.values):
        if isinstance(k, ast.Constant) and k.value == key:
            return v
    return None


def operator_actions(root):
    """The live operator action set, derived from the
    operator CLIs' own declarations — never from the
    register, so a declaration the register does not
    account for is visible here: bin/venue-lease's verb
    table (the dict literal whose keys carry both
    "release" and "release-session"), bin/venue-run's
    local DECL flag names, and the Colab router's
    DECLARATION flag names (sync/runner/main.py). This
    derivation is the population cure: the register's
    frozen census could not see a one-kind action with
    no row (the lease-layer session stop was that hole),
    so the population now derives from the declarations
    themselves."""
    actions = set()
    try:
        lease_tree = ast.parse((Path(root) / "bin/venue-lease").read_text())
    except (OSError, SyntaxError):
        lease_tree = None
    if lease_tree is not None:
        for node in ast.walk(lease_tree):
            keys = _dict_string_keys(node)
            if "release" in keys and "release-session" in keys:
                actions.update(keys)
                break
    for rel, name in (("bin/venue-run", "DECL"),
                      ("sync/runner/main.py", "DECLARATION")):
        decl = _declaration_dict(root, rel, name)
        actions.update(_dict_string_keys(_subdict(decl, "flags")))
    return actions


def operator_action_problems(root, register):
    """The operator-action population, checked against the
    register's rows: every derived action is assigned to
    exactly one row (a row's optional "verbs"), no row
    assigns an action no declaration carries, and the
    kind rules hold — a row whose "kinds" names exactly
    one kind carries its verbs only as an intrinsic
    exception or a named gap, and an intrinsic-exception
    row carrying verbs names the one kind they serve."""
    problems = []
    derived = operator_actions(root)
    if not derived:
        return ["the operator action derivation read no actions "
                "from the operator declarations"]
    assigned = {}
    for row in register["rows"]:
        for verb in row.get("verbs") or []:
            assigned.setdefault(verb, []).append(row["id"])
    for verb in sorted(set(assigned) - derived):
        problems.append(
            f"register assigns action {verb!r} (rows {assigned[verb]}), "
            "which no operator declaration carries")
    for verb in sorted(derived - set(assigned)):
        problems.append(
            f"operator action {verb!r} is covered by no register row — "
            "an action with no row is invisible to this guard")
    for verb in sorted(assigned):
        if len(assigned[verb]) > 1:
            problems.append(
                f"operator action {verb!r} is covered by more than one "
                f"row: {assigned[verb]}")
    for row in register["rows"]:
        if not row.get("verbs"):
            continue
        kinds = row.get("kinds") or ["local", "colab"]
        if len(kinds) == 1 and row.get("status") not in (
                "intrinsic-exception", "known-gap"):
            problems.append(
                f"row {row['id']}: its verbs serve one kind only "
                f"({kinds}) under status {row.get('status')!r} — a "
                "one-kind action stands as a named intrinsic exception "
                "or a named gap, never as 'both'")
        if row.get("status") == "intrinsic-exception" and len(kinds) != 1:
            problems.append(
                f"row {row['id']}: an intrinsic-exception row carrying "
                "verbs must name the one kind its verbs serve "
                f"(kinds {row.get('kinds')!r})")
    return problems


def run_probes(root, row):
    """Execute one 'both' row's probes against the tree at
    root; returns the failures, each naming the row, the
    probe, and what the tree actually holds."""
    failures = []
    for probe in row.get("probes") or []:
        if set(probe) == _FILE_PROBE_KEYS:
            path = Path(root) / probe["file"]
            if not path.is_file():
                failures.append(
                    f"row {row['id']}: {probe['file']} does not exist "
                    f"(probe {probe['pattern']!r})")
                continue
            if not re.search(probe["pattern"], path.read_text()):
                failures.append(
                    f"row {row['id']}: {probe['file']} carries no match for "
                    f"{probe['pattern']!r}")
        else:
            module_rel, class_name = ADAPTER_MODULES[probe["adapter"]]
            value, problem = adapter_capability_value(
                root, module_rel, class_name, probe["capability"])
            if problem is not None:
                failures.append(f"row {row['id']}: {problem}")
            elif value != probe["value"]:
                failures.append(
                    f"row {row['id']}: {probe['adapter']} declares "
                    f"{probe['capability']}={value!r}, the register expects "
                    f"{probe['value']!r}")
    return failures


def test_register_covers_the_census_and_is_consistent():
    problems = validate_register(load_register())
    assert not problems, "venue-parity register is inconsistent:\n" + "\n".join(problems)


def test_both_rows_probes_pass_on_the_tree():
    register = load_register()
    failures = []
    for row in register["rows"]:
        if row["status"] == "both":
            failures.extend(run_probes(REPO, row))
    assert not failures, "venue-parity probes failed:\n" + "\n".join(failures)


def test_register_and_adapter_contract_agree():
    problems = capability_agreement_problems(REPO, load_register())
    assert not problems, "register / adapter-contract disagreement:\n" + "\n".join(problems)


def test_operator_actions_are_covered_exactly_once():
    problems = operator_action_problems(REPO, load_register())
    assert not problems, "operator-action coverage disagreement:\n" + "\n".join(problems)


def test_operator_action_coverage_catches_an_uncovered_action():
    register = load_register()
    row = next(r for r in register["rows"] if r["id"] == "G12")
    row["verbs"] = [v for v in row["verbs"] if v != "reason"]
    problems = operator_action_problems(REPO, register)
    assert any("'reason'" in p and "no register row" in p for p in problems)


def test_operator_action_coverage_catches_a_double_cover():
    register = load_register()
    row = next(r for r in register["rows"] if r["id"] == "G12")
    other = next(r for r in register["rows"] if r["id"] == "1.13")
    other["verbs"] = list(other["verbs"]) + [row["verbs"][0]]
    problems = operator_action_problems(REPO, register)
    assert any("more than one row" in p for p in problems)


def test_operator_action_coverage_catches_a_one_kind_action_on_a_both_row():
    register = load_register()
    row = next(r for r in register["rows"] if r["id"] == "G12")
    row["kinds"] = ["colab"]
    problems = operator_action_problems(REPO, register)
    assert any("G12" in p and "one kind only" in p for p in problems)


def test_validation_rejects_a_bad_kinds_value():
    register = load_register()
    register["rows"][0]["kinds"] = ["orbital"]
    problems = validate_register(register)
    assert any("kinds" in p for p in problems)


def test_known_gaps_are_exactly_the_named_set():
    register = load_register()
    gaps = {row["gap"]: row for row in register["rows"] if row["status"] == "known-gap"}
    assert set(gaps) == GAP_KEYS, (
        f"known-gap set is {sorted(gaps)}, not the named set {sorted(GAP_KEYS)}: "
        "a gap retired without retiring its entry, or a gap added unnamed")
    thin = [key for key, row in gaps.items() if len(str(row.get("note") or "")) < 80]
    assert not thin, f"known-gap entries with no substantive note: {thin}"


def test_probe_runner_on_a_miniature_tree(tmp_path):
    (tmp_path / "mod.py").write_text("def landed_feature():\n    pass\n")
    row = {"id": "9.9", "probes": [
        {"file": "mod.py", "pattern": "def landed_feature"},
        {"file": "mod.py", "pattern": "def absent_feature"},
        {"file": "gone.py", "pattern": "anything"},
    ]}
    failures = run_probes(tmp_path, row)
    assert len(failures) == 2
    assert "absent_feature" in failures[0] and "gone.py" in failures[1]


def test_adapter_probe_reads_declared_literals(tmp_path):
    module = tmp_path / "fake_adapter.py"
    module.write_text(
        "class LocalAdapter:\n"
        "    capabilities = AdapterCapabilities(\n"
        "        resume_form=\"flag\", confirmation_reads=CONFIRMATION_READS)\n")
    value, problem = adapter_capability_value(
        tmp_path, "fake_adapter.py", "LocalAdapter", "resume_form")
    assert problem is None and value == "flag"
    value, problem = adapter_capability_value(
        tmp_path, "fake_adapter.py", "LocalAdapter", "confirmation_reads")
    assert value is None and "not declared as a literal" in problem
    value, problem = adapter_capability_value(
        tmp_path, "fake_adapter.py", "LocalAdapter", "ending_semantics")
    assert value is None and "declares no 'ending_semantics'" in problem


def test_validation_rejects_a_status_outside_the_closed_set():
    register = load_register()
    register["rows"][0]["status"] = "sometimes"
    problems = validate_register(register)
    assert any("outside the closed set" in p for p in problems)


def test_validation_catches_a_dropped_census_row():
    register = load_register()
    register["rows"] = [r for r in register["rows"] if r["id"] != "4.5"]
    problems = validate_register(register)
    assert any("4.5" in p and "missing" in p for p in problems)
    assert any("summary" in p for p in problems)


# The venue-kind surface: the modules a change to which
# is a venue-kind event. The register declares the set
# (surface_files); the tree must match it exactly, in
# both directions — a kind module standing in the tree
# unregistered fails here, and a registered file that
# vanished fails here. The gate's diff leg
# (venueparitydiff) triggers on this same set: a change
# touching a surface file must carry its register
# accounting in the same diff.
SURFACE_GLOBS = (
    "sync/runner/local_*.py",
    "sync/runner/colab_*.py",
    "sync/runner/execute.py",
    "sync/runner/dispatch.py",
    "sync/runner/adapter_contract.py",
    "sync/runner/surrogate_bridge.py",
    "sync/transfer.py",
    "sync/lease/lifecycle/local_venue.py",
    "sync/lease/lifecycle/transport_revival.py",
    "sync/lease/lifecycle/run_state.py",
    "sync/lease/lifecycle/local_identity.py",
    "bin/venue-run",
    "bin/broker-keeper",
)


def surface_expansion(root):
    found = set()
    for pattern in SURFACE_GLOBS:
        for path in Path(root).glob(pattern):
            if path.is_file() and "__pycache__" not in path.parts:
                found.add(path.relative_to(root).as_posix())
    return found


def test_surface_set_matches_the_tree():
    register = load_register()
    declared = set(register.get("surface_files") or [])
    standing = surface_expansion(REPO)
    assert declared == standing, (
        "surface set disagreement: "
        f"registered but not standing: {sorted(declared - standing)}; "
        f"standing but not registered: {sorted(standing - declared)} — "
        "a venue-kind module landed without its register accounting, "
        "or a registered surface file was removed without retiring it")
