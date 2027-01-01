#!/usr/bin/env python3
"""Portability scanner: tracked text references only
what a fresh clone resolves — no absolute or
home-anchored paths, no untracked plan files, and no
personal literals from the provisioned denylist."""
import os
import re
import subprocess
import sys
try:
    from . import env as env_home
except ImportError:  # standalone script use
    import env as env_home

try:
    from . import denylist_match
except ImportError:  # standalone script use
    import denylist_match

SCAN_SUFFIXES = (
    ".py", ".md", ".toml", ".yaml", ".yml", ".json",
    ".ts", ".tsx", ".js", ".mjs", ".sh", ".tmpl", ".txt",
)
SCAN_NAMES = {"bin/sched", ".gitignore"}
WALK_SKIP_DIRS = {".git", "state", ".plans", "__pycache__", "node_modules"}

# Files that may declare portability-exception directives.
# Add a path only together with the directive it relies on,
# in that file. Paths are scan-root relative.
EXCEPTION_FILES = (
    # venue
    "AGENTS.md",
    "adapters/colab/snippets/limits/transformer_batch_ramp.py",
    "adapters/colab/snippets/probes/bootstrap_remote.py",
    "adapters/colab/snippets/lease/unassign_orphans.py",
    "config/repos.example.json",
    "config/transient.json",
    "docs/auth.md",
    "ops/bootstrap_local.sh",
    "sync/cli.py",
    "sync/transfer.py",
    "tests/env/test_env_registry_unit.py",
    "tests/fixtures/env_fixtures.py",
    "tests/fixtures/fake_colab.py",
    "tests/fixtures/venue_preflight_fixture.py",
    "tests/guards/test_repo_portability.py",
    "tests/sync/test_cli_output_parse.py",
    "ui/README.md",
    # workrecord (the production carriers name the harness's
    # active-plan declaration file; the test files carry
    # synthetic plan-file fixture names)
    "lib/derived/active.py",
    "wbcli/drivers.py",
    "tests/harness/test_doctor.py",
    "tests/lib/test_attribution.py",
    # repo root (the rootportability leg's scan root: the
    # artifact tree's SDK tarball specifier — the commissioned
    # consumption form, no relative specifier exists)
    "artifact/package.json",
)

_MARKER = "portability" + "-exception:"
EXCEPTION_DIRECTIVE_RE = re.compile(
    re.escape(_MARKER) + r"\s*(\S+)\s+—\s*(\S.*)$"
)

_BOUNDARY = r"(?<![\w/.-])"
_PATH_TAIL = r"[\w.-]+(?:/[\w.-]+)*"

ABS_HOME_RE = re.compile(_BOUNDARY + "/home/" + _PATH_TAIL)
ABS_USERS_RE = re.compile(_BOUNDARY + "/Users/" + _PATH_TAIL)
ABS_OPT_RE = re.compile(_BOUNDARY + "/opt/" + _PATH_TAIL)
ABS_TMP_RE = re.compile(_BOUNDARY + "/tmp/" + _PATH_TAIL)
_DRIVE_RE = re.compile(
    r"(?<![\w])[A-Za-z]" + ":" + r"\\"
    + r"|(?<=[\s\"'(=])[A-Za-z]" + ":" + "/"
)
TILDE_RE = re.compile(_BOUNDARY + r"~/[\w.-][\w./-]*")

PLAN_FILE_RE = re.compile(
    r"\.plans/(?!finished/)[\w.-]+\.(?:md|json|ya?ml)"
    r"|\.plans/(?!finished/)[\w.-]+/"
    r"|\.plans/finished/[\w.-]+\.(?:md|json|ya?ml)"
)
DATED_MEMORY_RE = re.compile(_BOUNDARY + r"memory/\d{4}-\d{2}-\d{2}")

GENERIC_LEGS = (
    ("portability/abs-path", ABS_HOME_RE),
    ("portability/abs-path", ABS_USERS_RE),
    ("portability/abs-path", ABS_OPT_RE),
    ("portability/abs-path", ABS_TMP_RE),
    ("portability/abs-path", _DRIVE_RE),
    ("portability/home-path", TILDE_RE),
    ("portability/untracked-ref", PLAN_FILE_RE),
    ("portability/untracked-ref", DATED_MEMORY_RE),
)


def _scannable(relpath):
    if relpath in SCAN_NAMES:
        return True
    return relpath.endswith(SCAN_SUFFIXES)


def _tracked_files(root):
    """Repo-relative paths to scan: git's tracked set when
    git answers, else a walk with the runtime dirs skipped
    (a fresh copy may have no .git at all)."""
    try:
        out = subprocess.run(
            ["git", "-C", root, "ls-files", "--cached"],
            capture_output=True, text=True, timeout=30,
        )
        if out.returncode == 0:
            return sorted(
                p for p in out.stdout.splitlines()
                if p and _scannable(p)
                and os.path.isfile(os.path.join(root, p))
            )
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in WALK_SKIP_DIRS]
        for name in filenames:
            if name.endswith(".pyc"):
                continue
            full = os.path.join(dirpath, name)
            relpath = os.path.relpath(full, root).replace(os.sep, "/")
            if _scannable(relpath):
                found.append(relpath)
    return sorted(found)


def _read_lines(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None


def _declared_exceptions(relpath, lines):
    """Exact strings this file's directives exempt — only
    registry files may declare any."""
    if relpath not in EXCEPTION_FILES:
        return set()
    found = set()
    for line in lines:
        match = EXCEPTION_DIRECTIVE_RE.search(line)
        if match:
            found.add(match.group(1))
    return found


def scan_generic(root, files):
    findings = []
    for relpath in files:
        lines = _read_lines(os.path.join(root, relpath))
        if lines is None:
            continue
        exceptions = _declared_exceptions(relpath, lines)
        for lineno, line in enumerate(lines, start=1):
            if relpath not in EXCEPTION_FILES and EXCEPTION_DIRECTIVE_RE.search(line):
                findings.append(
                    ("portability/exception-misuse", relpath, lineno)
                )
            for rule, pattern in GENERIC_LEGS:
                for match in pattern.finditer(line):
                    if match.group(0) in exceptions:
                        continue
                    findings.append((rule, relpath, lineno))
    return findings


def _with_layer(ground):
    """The ground plus its repo layer, when one is
    provisioned beside it (denylist.repo.txt in the
    ground's own directory)."""
    layer = os.path.join(os.path.dirname(ground), "denylist.repo.txt")
    if os.path.isfile(layer):
        return [ground, layer]
    return [ground]


def _denylist_paths(root):
    """(paths, notice) — the layered provisioning form:
    the env-named ground wins (set-but-unreadable reports
    a NOTICE, never falls through); else the repo home."""
    env = env_home.get("STARTER_DENYLIST_FILE")
    if env:
        if os.path.isfile(env):
            return _with_layer(env), None
        return None, (
            "denylist: NOTICE - STARTER_DENYLIST_FILE is set but "
            "unreadable; personal-literal leg skipped"
        )
    here = os.path.abspath(root)
    while True:
        if os.path.exists(os.path.join(here, ".git")):
            candidate = os.path.join(
                here, "pipeline", "platform", "state", "denylist.txt")
            if os.path.isfile(candidate):
                return _with_layer(candidate), None
            break
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return None, (
        "denylist: NOTICE - no denylist provisioned (env "
        "STARTER_DENYLIST_FILE or pipeline/platform/state/"
        "denylist.txt); personal-literal leg skipped"
    )


# The named line both gate surfaces print when a leg
# declared "required" finds no denylist provisioned: an
# error, never the NOTICE-skip.
DENYLIST_REQUIRED_LINE = (
    "denylist: ERROR - required but not provisioned; "
    "personal-literal leg cannot run")


def scan_denylist(root, files):
    """(findings, notice, provisioned) — findings carry rule,
    path, line; the literal itself is never reported."""
    paths, notice = _denylist_paths(root)
    if paths is None:
        return [], notice, False
    literals = []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            literals += denylist_match.parse_literals(fh)
    list_reals = {os.path.realpath(path) for path in paths}
    findings = []
    for relpath in files:
        full = os.path.join(root, relpath)
        if os.path.realpath(full) in list_reals:
            continue
        lines = _read_lines(full)
        if lines is None:
            continue
        for lineno, line in enumerate(lines, start=1):
            if denylist_match.line_matches(line, literals):
                findings.append(("denylist/personal-literal", relpath, lineno))
    return findings, None, True


def denylist_provisioned(root):
    """True when a denylist resolves for this root — the
    reading the declaration's fail_on_denylist auto form
    gates on."""
    paths, _notice = _denylist_paths(root)
    return paths is not None


def main(argv):
    root = os.getcwd()
    fail_on_denylist = False
    require_denylist = False
    # The --flag=value form expands to the two-token form
    # (linecap.expand_equals, inlined: the standalone form
    # imports nothing from the package.)
    args = []
    for token in argv:
        if token.startswith("--") and "=" in token:
            name, value = token.split("=", 1)
            args += [name, value]
        else:
            args.append(token)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        elif arg == "--fail-on-denylist":
            fail_on_denylist = True
        elif arg == "--require-denylist":
            require_denylist = True
        else:
            print(f"usage: portability.py [--root DIR] "
                  f"[--fail-on-denylist] [--require-denylist]",
                  file=sys.stderr)
            return 2
    files = _tracked_files(root)
    findings = scan_generic(root, files)
    for rule, relpath, lineno in findings:
        print(f"{rule}: {relpath}:{lineno} (content withheld)")
    denylist_findings, notice, provisioned = scan_denylist(root, files)
    required_missing = require_denylist and not provisioned
    if required_missing:
        print(DENYLIST_REQUIRED_LINE)
    elif notice:
        print(notice)
    if provisioned:
        for rule, relpath, lineno in denylist_findings:
            print(f"{rule}: {relpath}:{lineno} (content withheld)")
        print(f"denylist: {len(denylist_findings)} finding(s)"
              + ("" if (fail_on_denylist or require_denylist)
                 else " (advisory)"))
    failed = bool(findings) or (
        (fail_on_denylist or require_denylist)
        and bool(denylist_findings))
    if not findings:
        print(f"portability: ok ({len(files)} files scanned)")
    if required_missing:
        return 2
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
