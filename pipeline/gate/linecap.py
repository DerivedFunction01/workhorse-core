#!/usr/bin/env python3
"""Line-cap component: no tracked code file over the
cap (800 lines; a file at the cap passes), and no file
in the creep band (700+) growing past its committed
count at HEAD. Findings name the file and its count.
"""
import os
import re
import subprocess
import sys
from collections import namedtuple

DEFAULT_CAP = 800
DEFAULT_BAND = 700
CODE_EXTENSIONS = (".py", ".ts", ".tsx", ".js", ".mjs", ".css", ".sh")

ScanResult = namedtuple(
    "ScanResult",
    ["findings", "missing", "band", "growth", "skipped"])

_TEST_SUITE_RE = re.compile(
    r"(^test_.*|.*_test|.*\.test|.*\.spec)\."
    r"(py|ts|tsx|js|mjs)$")
_INFRA_BASENAMES = {
    "conftest.py", "support.py", "helpers.py", "fakes.py",
    "fixtures.py", "factories.py",
}


def is_test_suite(relpath):
    """A test suite by file name: test_*, *_test,
    *.test.*, *.spec.*. Shared test infrastructure
    (conftest/support/fakes) is not a suite."""
    base = relpath.rsplit("/", 1)[-1]
    if base in _INFRA_BASENAMES:
        return False
    return bool(_TEST_SUITE_RE.match(base))


def enumerate_files(root):
    """Package-relative paths, the surviving enumeration
    (cached + others, .gitignore-respecting)."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others",
             "--exclude-standard"],
            cwd=root, capture_output=True, text=True, timeout=60,
        )
        if out.returncode == 0:
            return [
                p for p in out.stdout.splitlines()
                if p and not p.startswith(".git/")
                and not p.startswith("state/")
            ]
    except (OSError, subprocess.SubprocessError):
        pass
    return _walk(root)


def enumerate_tracked_files(root):
    """Repo-relative tracked paths only (git ls-files
    --cached); the walk fallback in a git-less tree."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached"],
            cwd=root, capture_output=True, text=True, timeout=60,
        )
        if out.returncode == 0:
            return [
                p for p in out.stdout.splitlines()
                if p and not p.startswith(".git/")
                and not p.startswith("state/")
            ]
    except (OSError, subprocess.SubprocessError):
        pass
    return _walk(root)


def _walk(root):
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        dirnames[:] = [
            d for d in dirnames
            if d != ".git" and not (
                rel_dir == "." and d == "state")
        ]
        for name in filenames:
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            found.append(rel)
    return sorted(found)


def count_lines(path):
    """wc -l semantics: the number of newline bytes."""
    count = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            count += chunk.count(b"\n")
    return count


def committed_lines(root, relpath):
    """The file's line count as committed at HEAD, or
    None when it has no committed version; a new file's
    growth baseline is its first commit."""
    try:
        out = subprocess.run(
            ["git", "show", f"HEAD:{relpath}"],
            cwd=root, capture_output=True, timeout=60,
        )
        if out.returncode == 0:
            return out.stdout.count(b"\n")
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def read_text_safe(path):
    """The file's text, or None when it cannot be
    read — the gate scanners' shared safe read for
    walked populations; named inputs do not use it."""
    try:
        with open(path, encoding="utf-8",
                  errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def read_bytes_safe(path):
    """The file's bytes, or None when it cannot be
    read (read_text_safe's binary form)."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def scan(root, cap=DEFAULT_CAP, band=DEFAULT_BAND,
         extensions=None, tracked=False, baseline=False):
    """ScanResult over the tree at root: findings over
    the cap; band at/over band under the cap, suites
    exempt; growth past baseline only if baseline=True."""
    findings = []
    band_rows = []
    growth = []
    missing = []
    skipped = []
    paths = (enumerate_tracked_files(root) if tracked
             else enumerate_files(root))
    for relpath in paths:
        if extensions is not None and not relpath.endswith(
                tuple(extensions)):
            continue
        full = os.path.join(root, relpath)
        if not os.path.isfile(full):
            missing.append(relpath)
            continue
        try:
            lines = count_lines(full)
        except OSError:
            skipped.append(relpath)
            continue
        if lines > cap:
            findings.append((relpath, lines))
        elif lines >= band and not is_test_suite(relpath):
            band_rows.append((relpath, lines))
            if baseline:
                base = committed_lines(root, relpath)
                if base is not None and lines > base:
                    growth.append((relpath, lines, base))
    findings.sort(key=lambda row: (-row[1], row[0]))
    band_rows.sort(key=lambda row: (-row[1], row[0]))
    return ScanResult(findings, missing, band_rows, growth,
                      skipped)


def scan_repo(root, cap=DEFAULT_CAP, band=DEFAULT_BAND):
    """The repo-scoped form the composed gate runs: the
    whole tracked tree, code extensions, growth baselines
    from HEAD."""
    return scan(root, cap=cap, band=band,
                extensions=CODE_EXTENSIONS, tracked=True,
                baseline=True)


def render(result, cap=DEFAULT_CAP, band=DEFAULT_BAND):
    """The leg's output block as printed in the gate."""
    lines = []
    for relpath, count in result.band:
        lines.append(
            f"line-cap: BAND {relpath}: {count} lines "
            f"(cap {cap}; decompose along real seams — "
            "growth past the committed count is a finding)")
    for relpath, count, base in result.growth:
        lines.append(
            f"LINE LIMIT: {relpath} grew in the band: "
            f"{base} committed -> {count} lines")
    for relpath, count in result.findings:
        lines.append(
            f"LINE LIMIT: {relpath} has {count} lines "
            f"(cap {cap})")
    for relpath in result.missing:
        lines.append(
            f"line-limit: note - enumerated file missing "
            f"from the working tree: {relpath}")
    for relpath in result.skipped:
        lines.append(
            f"line-limit: note - enumerated file "
            f"unreadable, skipped: {relpath}")
    if not result.findings and not result.growth:
        lines.append(
            f"line-limit: ok ({len(result.band)} file(s) "
            f"in the {band}+ band)")
    return lines


def expand_equals(argv):
    """``--flag=value`` expands to the two-token form, so
    the space and equals forms are the same flag; a
    boolean flag's attached value is refused downstream."""
    args = []
    for token in argv:
        if token.startswith("--") and "=" in token:
            name, value = token.split("=", 1)
            args += [name, value]
        else:
            args.append(token)
    return args


def main(argv):
    root = os.getcwd()
    cap = DEFAULT_CAP
    band = DEFAULT_BAND
    tracked = False
    extensions = None
    usage = ("usage: linecap.py [--root DIR] [--cap N] "
             "[--band N] [--tracked] [--ext .py,.ts]")
    args = expand_equals(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        elif arg == "--cap" and args:
            try:
                cap = int(args.pop(0))
            except ValueError:
                print(usage, file=sys.stderr)
                return 2
        elif arg == "--band" and args:
            try:
                band = int(args.pop(0))
            except ValueError:
                print(usage, file=sys.stderr)
                return 2
        elif arg == "--tracked":
            tracked = True
        elif arg == "--ext" and args:
            extensions = tuple(args.pop(0).split(","))
        else:
            print(usage, file=sys.stderr)
            return 2
    result = scan(root, cap=cap, band=band,
                  extensions=extensions, tracked=tracked,
                  baseline=tracked)
    for line in render(result, cap, band):
        print(line)
    return 1 if (result.findings or result.growth) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
