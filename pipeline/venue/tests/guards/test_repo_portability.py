"""Repo portability guard (the operator's standing rule, applied to
this repo): no tracked file carries the owner's name,
absolute home paths, or home-relative workspace paths — files must
"""

import os
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SELF = Path(__file__).name
# portability-exception: ~/workspace — specimen literal: the home-relative workspace shape this guard exists to forbid elsewhere
SHAPE_LITERALS = ["~/workspace"]
HOME_PATH_RE = re.compile(r"/(?:home|Users)/[^/\s\"']+")
WORKLOAD_LITERAL = "edg" + "ar"  # the default workload's profile id, assembled like SHAPE_LITERALS
SEALED_MAGIC = "SORSEAL1"  # sync/sealed.py's MAGIC, spelled here as SHAPE_LITERALS are
CODE_DIRS = ("sync/", "bin/", "ui/", "adapters/colab/probes/", "adapters/colab/snippets/")
CODE_SUFFIXES = {".py", ".sh", ".js"}


def _tracked_names():
    return subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()


def _read_literals(path):
    """One list file's literals, or None when unreadable."""
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return None
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def _personal_literals():
    """The untracked denylist's literals, or [] when
    unprovisioned: the ground (the STARTER_DENYLIST_FILE
    """
    env = os.environ.get("STARTER_DENYLIST_FILE")
    if env:
        ground = Path(env)
    else:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             cwd=REPO, capture_output=True, text=True).stdout.strip()
        ground = Path(top or REPO) / "pipeline" / "platform" / "state" / "denylist.txt"
    literals = _read_literals(ground)
    if literals is None:
        return []
    layer = _read_literals(ground.parent / "denylist.repo.txt")
    return literals + (layer or [])


def _personal_offenders(root, names, literals):
    """Files under `root` containing any denylist literal
    (case-insensitive substring). Returns file names only — a
    """
    lowered = [lit.lower() for lit in literals]
    offenders = []
    for name in names:
        if Path(name).name == SELF:
            continue
        try:
            text = (root / name).read_text()
        except (UnicodeDecodeError, OSError):
            continue
        if name.endswith(".sealed") or text.startswith(SEALED_MAGIC):
            continue  # sealed form: ciphertext, outside this leg's population
        if any(lit in text.lower() for lit in lowered):
            offenders.append(name)
    return offenders


def test_tracked_files_are_portable():
    names = _tracked_names()
    offenders = []
    for name in names:
        if Path(name).name == SELF:
            continue
        path = REPO / name
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for pattern in SHAPE_LITERALS:
            if pattern in text:
                offenders.append(f"{name}: contains {pattern!r}")
        if HOME_PATH_RE.search(text):
            offenders.append(f"{name}: contains an absolute home path")
    literals = _personal_literals()
    if literals:
        offenders += [f"{name}: contains a denylist literal" for name in _personal_offenders(REPO, names, literals)]
    assert not offenders, "\n".join(offenders)


def test_personal_leg_matches_case_insensitively(tmp_path):
    """The denylist mechanism, pinned with a synthetic literal:
    a planted file is flagged by name (the literal itself is
    """
    (tmp_path / "planted.txt").write_text("a ZQXJKV appears here\n")
    (tmp_path / "clean.txt").write_text("nothing to see\n")
    offenders = _personal_offenders(tmp_path, ["planted.txt", "clean.txt"], ["zqx" + "jkv"])
    assert offenders == ["planted.txt"]


def test_personal_leg_skips_the_sealed_form(tmp_path):
    """The sealed form stands outside the personal leg's
    population in both its shapes — the `.sealed` extension
    """
    lit = "zqx" + "jkv"
    (tmp_path / "blob.sealed").write_text(f"SORSEAL1{lit}AAAA\n")
    (tmp_path / "header.bin").write_text(f"SORSEAL1{lit}AAAA\n")
    (tmp_path / "plain.txt").write_text(f"a {lit} appears here\n")
    offenders = _personal_offenders(
        tmp_path, ["blob.sealed", "header.bin", "plain.txt"], [lit])
    assert offenders == ["plain.txt"]


def test_profiles_config_is_retired():
    """Profiles are retired: no tracked example seeds
    them any more. A leftover local config/profiles.json may exist
    """
    names = _tracked_names()
    # The working tree is the governed surface: a tracked seed
    # would be present in it (the index catches up at landing).
    assert not (REPO / "config" / "profiles.example.json").exists()
    assert "config/profiles.json" not in names
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "config/profiles.json"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert ignored.returncode == 0


def test_no_workload_literal_in_executable_code():
    """The retired default workload's profile id must not appear
    as a literal in executable code (the hardcode strip):
    """
    token = re.compile(r"(?<![\w-])" + WORKLOAD_LITERAL + r"(?![\w-])")
    names = _tracked_names()
    offenders = []
    for name in names:
        if not name.startswith(CODE_DIRS):
            continue
        path = REPO / name
        if path.name == SELF:
            continue
        if path.suffix not in CODE_SUFFIXES and path.suffix != "":
            continue
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        if token.search(text):
            offenders.append(name)
    assert not offenders, "\n".join(offenders)


# The tracked-files scan has no exemptions: no tracked file's
# function requires naming the workload. Tests assert absence
WORKLOAD_SCAN_EXEMPT = set()


def test_no_workload_literal_in_tracked_files():
    """The workload literal appears nowhere in tracked files
    (the purge, no exemptions): the token scan above
    """
    names = _tracked_names()
    offenders = []
    for name in names:
        if name in WORKLOAD_SCAN_EXEMPT or Path(name).name == SELF:
            continue
        try:
            text = (REPO / name).read_text()
        except (UnicodeDecodeError, OSError):
            continue
        if WORKLOAD_LITERAL in text.lower():
            offenders.append(name)
    assert not offenders, "\n".join(offenders)
