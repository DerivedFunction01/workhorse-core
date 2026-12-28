"""runs-guard.sh functional tests, run locally (bash + stdlib only).

The guard's contract: settled or quiet run dirs archive, expired
archive entries prune, quiet staging drops — and, when the plant
sets RUNS_WORKSPACE_BUDGET_GB, the archive answers to a workspace
budget: over-budget sweeps prune archive entries oldest-first
until the two runs estates fit, sparing any entry still inside
its post-settle grace and never touching the runs root. The knob
takes an optional denomination — a bare integer or <n>G is GiB,
<n>M is MiB — and the summary names the budget canonically
(whole GiB as <n>G, anything else <n>M). With the knob unset or
zero in any denomination the budget leg is inert and the sweep
is the standing time rule alone.

Fixtures allocate real blocks (fallocate, dd fallback): the
guard prices with du, which reads allocated blocks, so a sparse
file would read zero and void a specimen. The budget specimens
straddle their thresholds at MiB scale through the M
denomination, keeping the module's whole real allocation well
under 200 MB. Every payload the module creates is swept up at
the test's own teardown — by name, wherever the guard's acts
moved it — so a completed run leaves directory skeletons only,
and an interrupted run's residue is bounded by one test's
payloads. Run with the suite's scratch TMPDIR, never a small
tmpfs.

A tree or archive entry carrying a .runs-guard-hold file at
its root is held: no leg moves it — not the archive, not the
time prune, not the budget prune — and each sweep accounts it
on a HELD line and in the summary's held count. The marker's
existence is the whole signal; its first line is provenance.
"""

import fcntl
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
GUARD = REPO / "adapters" / "local" / "template" / "runs-guard.sh"

HOUR = 3600

@pytest.fixture(autouse=True)
def _reclaim_payloads(tmp_path):
    yield
    # The guard moves trees between its two estates, so a
    # payload's created path is not where it ends the test:
    # reclaim by name across the test's own scratch.
    for payload in tmp_path.rglob("payload.bin"):
        payload.unlink(missing_ok=True)


def make_file(path: Path, size_mb: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("fallocate"):
        subprocess.run(
            ["fallocate", "-l", f"{size_mb}M", str(path)],
            check=True, capture_output=True,
        )
    else:
        with open(path, "wb") as fh:
            block = b"\0" * (1024 * 1024)
            for _ in range(size_mb):
                fh.write(block)


def make_tree(parent: Path, name: str, size_mb: int,
              content_age_h: float, dir_age_h: float) -> Path:
    tree = parent / name
    payload = tree / "payload.bin"
    make_file(payload, size_mb)
    content_t = time.time() - content_age_h * HOUR
    os.utime(payload, (content_t, content_t))
    dir_t = time.time() - dir_age_h * HOUR
    os.utime(tree, (dir_t, dir_t))
    return tree


def mark_held(tree: Path, content_age_h: float, dir_age_h: float,
              provenance: str | None = "holder=consumer-lane") -> Path:
    marker = tree / ".runs-guard-hold"
    marker.write_text("" if provenance is None
                      else f"{provenance}\nreason=standing input\n")
    # The marker is a file inside the tree: re-age the whole
    # tree so the marker's own freshness never masquerades
    # as the tree being live or inside its grace.
    content_t = time.time() - content_age_h * HOUR
    for p in tree.rglob("*"):
        os.utime(p, (content_t, content_t))
    dir_t = time.time() - dir_age_h * HOUR
    os.utime(tree, (dir_t, dir_t))
    return marker


def run_guard(home: Path, **knobs) -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    env.update({k: str(v) for k, v in knobs.items()})
    r = subprocess.run(
        ["bash", str(GUARD)], env=env, capture_output=True, text=True,
        timeout=300,
    )
    assert r.returncode == 0, r.stderr
    log = home / "runs-guard.log"
    return log.read_text() if log.exists() else ""


def sweep_line(log: str) -> str:
    lines = [ln for ln in log.splitlines() if " SWEEP " in ln]
    assert lines, log
    return lines[-1]


def test_budget_prunes_oldest_first_until_the_mass_fits(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 5, content_age_h=0, dir_age_h=0)
    make_tree(archive, "old-a", 40, content_age_h=10, dir_age_h=30)
    make_tree(archive, "old-b", 40, content_age_h=10, dir_age_h=20)
    make_tree(archive, "old-c", 40, content_age_h=10, dir_age_h=10)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB="100M",
    )
    # ~125M against a 100M budget: the oldest entry alone
    # brings the mass back under it, so exactly one is taken.
    assert not (archive / "old-a").exists()
    assert (archive / "old-b").is_dir()
    assert (archive / "old-c").is_dir()
    assert (runs / "live-run").is_dir()
    pruned = [ln for ln in log.splitlines() if "BUDGET-PRUNED" in ln]
    assert len(pruned) == 1 and "old-a" in pruned[0]
    line = sweep_line(log)
    assert "budget=100M" in line and "budget-pruned=1" in line


def test_budget_leg_is_quiet_when_the_mass_fits(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 5, content_age_h=0, dir_age_h=0)
    make_tree(archive, "old-a", 20, content_age_h=10, dir_age_h=30)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB="200M",
    )
    assert (archive / "old-a").is_dir()
    assert "BUDGET-PRUNED" not in log
    line = sweep_line(log)
    assert "budget=200M" in line and "budget-pruned=0" in line


def test_budget_never_takes_an_entry_inside_its_grace(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 30, content_age_h=0, dir_age_h=0)
    # The grace entry carries the oldest dir stamp but fresh
    # content — a just-settled tree whose pull the keep
    # window protects. It must survive even though the mass
    # cannot fit without it.
    make_tree(archive, "grace-new", 60, content_age_h=0, dir_age_h=40)
    make_tree(archive, "old-eligible", 20, content_age_h=10, dir_age_h=20)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB="50M",
    )
    assert (archive / "grace-new").is_dir()
    assert not (archive / "old-eligible").exists()
    assert (runs / "live-run").is_dir()
    pruned = [ln for ln in log.splitlines() if "BUDGET-PRUNED" in ln]
    assert len(pruned) == 1 and "old-eligible" in pruned[0]
    assert "budget-pruned=1" in sweep_line(log)


def test_budget_denominations_agree(tmp_path):
    # A bare integer, the G suffix, and the M figure for the
    # same quantity are one budget: each prints the canonical
    # face and prices the same fixture the same way.
    for tag, knob in [("bare", "1"), ("gsuffix", "1G"),
                      ("mfigure", "1024M")]:
        home = tmp_path / tag / "agent"
        runs, archive = home / "runs", home / "runs-archive"
        make_tree(runs, "live-run", 5, content_age_h=0, dir_age_h=0)
        make_tree(archive, "old-a", 20, content_age_h=10, dir_age_h=30)
        log = run_guard(
            home,
            RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
            RUNS_WORKSPACE_BUDGET_GB=knob,
        )
        assert (archive / "old-a").is_dir(), tag
        assert "BUDGET-PRUNED" not in log, tag
        line = sweep_line(log)
        assert "budget=1G" in line and "budget-pruned=0" in line, tag


@pytest.mark.parametrize("knob,expect_skip", [
    ("0M", False),
    ("0G", False),
    ("abcM", True),
    ("5K", True),
    ("-5M", True),
    ("1.5G", True),
])
def test_budget_zero_and_garbage_are_inert(tmp_path, knob, expect_skip):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 5, content_age_h=0, dir_age_h=0)
    # Aged past its grace: a live budget leg at any small
    # figure would take this entry, so its standing proves
    # the leg never priced it.
    make_tree(archive, "old-a", 20, content_age_h=10, dir_age_h=30)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB=knob,
    )
    assert (archive / "old-a").is_dir()
    assert "BUDGET-PRUNED" not in log
    assert "budget=" not in sweep_line(log)
    if expect_skip:
        assert "BUDGET-SKIPPED" in log
    else:
        assert "BUDGET" not in log


def test_knob_unset_is_the_standing_time_rule_alone(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    settled = make_tree(runs, "settled-run", 5, content_age_h=0, dir_age_h=0)
    (settled / "checkpoint.json").write_text('{"exit_code": 0}\n')
    make_tree(runs, "stale-run", 5, content_age_h=10, dir_age_h=10)
    make_tree(archive, "expired", 5, content_age_h=20, dir_age_h=30)
    log = run_guard(
        home, RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=12,
    )
    assert (archive / "settled-run").is_dir()
    assert (archive / "stale-run").is_dir()
    assert not (archive / "expired").exists()
    assert "ARCHIVED settled-run (settled)" in log
    assert "ARCHIVED stale-run (no writes for 6h)" in log
    assert "PRUNED expired (archived content older than 12h)" in log
    assert "BUDGET" not in log
    assert "budget=" not in sweep_line(log)


def test_held_trees_survive_archive_and_prune(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    held_run = make_tree(runs, "held-run", 5,
                         content_age_h=0, dir_age_h=0)
    (held_run / "checkpoint.json").write_text('{"exit_code": 0}\n')
    mark_held(held_run, content_age_h=0, dir_age_h=0)
    control = make_tree(runs, "control-run", 5,
                        content_age_h=0, dir_age_h=0)
    (control / "checkpoint.json").write_text('{"exit_code": 0}\n')
    held_entry = make_tree(archive, "held-entry", 5,
                           content_age_h=20, dir_age_h=30)
    mark_held(held_entry, content_age_h=20, dir_age_h=30)
    make_tree(archive, "expired", 5, content_age_h=20, dir_age_h=30)
    log = run_guard(
        home, RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=12,
    )
    # The unmarked controls follow the standing rule entire.
    assert (archive / "control-run").is_dir()
    assert not (archive / "expired").exists()
    # The held pair stands exactly where it stood.
    assert (runs / "held-run").is_dir()
    assert (archive / "held-entry").is_dir()
    held_lines = [ln for ln in log.splitlines() if " HELD " in ln]
    assert len(held_lines) == 2
    assert any("held-run (holder=consumer-lane)" in ln
               for ln in held_lines)
    assert any("held-entry (holder=consumer-lane)" in ln
               for ln in held_lines)
    assert "held=2" in sweep_line(log)


def test_held_entry_survives_the_budget_prune(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 5, content_age_h=0, dir_age_h=0)
    held_old = make_tree(archive, "held-old", 40,
                         content_age_h=10, dir_age_h=30)
    mark_held(held_old, content_age_h=10, dir_age_h=30)
    make_tree(archive, "old-b", 40, content_age_h=10, dir_age_h=20)
    make_tree(archive, "old-c", 40, content_age_h=10, dir_age_h=10)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB="100M",
    )
    # The held entry is the oldest and the first the budget
    # leg would take; it stands, the next-oldest unmarked
    # entry is taken instead, and the mass then fits.
    assert (archive / "held-old").is_dir()
    assert not (archive / "old-b").exists()
    assert (archive / "old-c").is_dir()
    pruned = [ln for ln in log.splitlines() if "BUDGET-PRUNED" in ln]
    assert len(pruned) == 1 and "old-b" in pruned[0]
    assert any(" HELD held-old " in ln for ln in log.splitlines())
    assert "held=1" in sweep_line(log)


def test_empty_marker_still_holds(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    settled = make_tree(runs, "quiet-held", 5,
                        content_age_h=0, dir_age_h=0)
    (settled / "checkpoint.json").write_text('{"exit_code": 0}\n')
    mark_held(settled, content_age_h=0, dir_age_h=0, provenance=None)
    log = run_guard(
        home, RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=12,
    )
    assert (runs / "quiet-held").is_dir()
    assert not (archive / "quiet-held").exists()
    assert " HELD quiet-held (no provenance)" in log
    assert "held=1" in sweep_line(log)


def test_no_markers_no_held_accounting(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    settled = make_tree(runs, "plain-run", 5,
                        content_age_h=0, dir_age_h=0)
    (settled / "checkpoint.json").write_text('{"exit_code": 0}\n')
    log = run_guard(
        home, RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=12,
    )
    assert (archive / "plain-run").is_dir()
    assert "HELD" not in log
    assert "held=" not in sweep_line(log)


def test_knob_zero_is_inert(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 5, content_age_h=0, dir_age_h=0)
    make_tree(archive, "old-a", 40, content_age_h=10, dir_age_h=30)
    make_tree(archive, "old-b", 40, content_age_h=10, dir_age_h=20)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB=0,
    )
    assert (archive / "old-a").is_dir()
    assert (archive / "old-b").is_dir()
    assert "BUDGET" not in log
    assert "budget=" not in sweep_line(log)


def test_budget_ties_break_by_entry_name(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 1, content_age_h=0, dir_age_h=0)
    make_tree(archive, "e-old", 4, content_age_h=10, dir_age_h=2000)
    make_tree(archive, "tie-a", 4, content_age_h=10, dir_age_h=1000)
    make_tree(archive, "tie-b", 4, content_age_h=10, dir_age_h=1000)
    make_tree(archive, "e-new", 4, content_age_h=10, dir_age_h=10)
    # make_tree stamps each dir as it goes; the tied pair
    # needs one identical stamp, set explicitly.
    tie_t = time.time() - 1000 * HOUR
    for name in ("tie-a", "tie-b"):
        os.utime(archive / name, (tie_t, tie_t))
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB="8M",
    )
    pruned = [ln.split("BUDGET-PRUNED ")[1].split(" ")[0]
              for ln in log.splitlines() if "BUDGET-PRUNED" in ln]
    assert pruned == ["e-old", "tie-a", "tie-b"]
    assert (archive / "e-new").is_dir()


def test_second_invocation_exits_on_the_lock(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    settled = make_tree(runs, "settled-run", 1,
                        content_age_h=10, dir_age_h=10)
    (settled / "checkpoint.json").write_text('{"exit_code": 0}\n')
    lock = home / "runs-guard.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        log = run_guard(home)
    finally:
        os.close(fd)
    assert log == ""
    assert (runs / "settled-run").is_dir()
    log = run_guard(home)
    assert not (runs / "settled-run").exists()
    assert "ARCHIVED settled-run" in log


def test_find_timeout_bounds_a_wide_tree(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    wide = runs / "wide"
    for i in range(60):
        d = wide / f"d{i}"
        d.mkdir(parents=True)
        for j in range(100):
            (d / f"f{j}").touch()
    old = time.time() - 10 * HOUR
    for p in wide.rglob("*"):
        os.utime(p, (old, old))
    os.utime(wide, (old, old))
    started = time.monotonic()
    log = run_guard(home, RUNS_GUARD_FIND_TIMEOUT="0.05")
    assert time.monotonic() - started < 60
    assert not wide.exists()
    assert "ARCHIVED wide" in log


def test_deep_tree_with_fresh_content_is_kept(tmp_path):
    home = tmp_path / "agent"
    runs = home / "runs"
    p = runs / "deep"
    for i in range(120):
        p = p / f"l{i}"
    p.mkdir(parents=True)
    (p / "fresh.txt").touch()
    old = time.time() - 10 * HOUR
    os.utime(runs / "deep", (old, old))
    log = run_guard(home)
    assert (runs / "deep").is_dir()
    assert "ARCHIVED deep" not in log


def test_log_rotates_at_the_cap(tmp_path):
    home = tmp_path / "agent"
    (home / "runs").mkdir(parents=True)
    prior = "x" * 10240 + "\n"
    (home / "runs-guard.log").write_text(prior)
    log = run_guard(home, RUNS_GUARD_LOG_MAX_KB=4)
    assert (home / "runs-guard.log.1").read_text() == prior
    assert " SWEEP " in log and len(log) < 1024
