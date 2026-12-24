"""runs-guard.sh functional tests, run locally (bash + stdlib only).

The guard's contract: settled or quiet run dirs archive, expired
archive entries prune, quiet staging drops — and, when the plant
sets RUNS_WORKSPACE_BUDGET_GB, the archive answers to a workspace
budget: over-budget sweeps prune archive entries oldest-first
until the two runs estates fit, sparing any entry still inside
its post-settle grace and never touching the runs root. With the
knob unset or zero the budget leg is inert and the sweep is the
standing time rule alone.

Fixtures allocate real blocks (fallocate, dd fallback): the
budget's unit is GiB, so an over-budget fixture stands ~1.2 GB
for the life of one test. Run with the suite's scratch TMPDIR,
never a small tmpfs.

A tree or archive entry carrying a .runs-guard-hold file at
its root is held: no leg moves it — not the archive, not the
time prune, not the budget prune — and each sweep accounts it
on a HELD line and in the summary's held count. The marker's
existence is the whole signal; its first line is provenance.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
GUARD = REPO / "adapters" / "local" / "template" / "runs-guard.sh"

HOUR = 3600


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
    make_tree(runs, "live-run", 50, content_age_h=0, dir_age_h=0)
    make_tree(archive, "old-a", 350, content_age_h=10, dir_age_h=30)
    make_tree(archive, "old-b", 350, content_age_h=10, dir_age_h=20)
    make_tree(archive, "old-c", 350, content_age_h=10, dir_age_h=10)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB=1,
    )
    # ~1100M against a 1024M budget: the oldest entry alone
    # brings the mass back under it, so exactly one is taken.
    assert not (archive / "old-a").exists()
    assert (archive / "old-b").is_dir()
    assert (archive / "old-c").is_dir()
    assert (runs / "live-run").is_dir()
    pruned = [ln for ln in log.splitlines() if "BUDGET-PRUNED" in ln]
    assert len(pruned) == 1 and "old-a" in pruned[0]
    line = sweep_line(log)
    assert "budget=1G" in line and "budget-pruned=1" in line


def test_budget_leg_is_quiet_when_the_mass_fits(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 50, content_age_h=0, dir_age_h=0)
    make_tree(archive, "old-a", 200, content_age_h=10, dir_age_h=30)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB=1,
    )
    assert (archive / "old-a").is_dir()
    assert "BUDGET-PRUNED" not in log
    line = sweep_line(log)
    assert "budget=1G" in line and "budget-pruned=0" in line


def test_budget_never_takes_an_entry_inside_its_grace(tmp_path):
    home = tmp_path / "agent"
    runs, archive = home / "runs", home / "runs-archive"
    make_tree(runs, "live-run", 400, content_age_h=0, dir_age_h=0)
    # The grace entry carries the oldest dir stamp but fresh
    # content — a just-settled tree whose pull the keep
    # window protects. It must survive even though the mass
    # cannot fit without it.
    make_tree(archive, "grace-new", 700, content_age_h=0, dir_age_h=40)
    make_tree(archive, "old-eligible", 150, content_age_h=10, dir_age_h=20)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB=1,
    )
    assert (archive / "grace-new").is_dir()
    assert not (archive / "old-eligible").exists()
    assert (runs / "live-run").is_dir()
    pruned = [ln for ln in log.splitlines() if "BUDGET-PRUNED" in ln]
    assert len(pruned) == 1 and "old-eligible" in pruned[0]
    assert "budget-pruned=1" in sweep_line(log)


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
    make_tree(runs, "live-run", 50, content_age_h=0, dir_age_h=0)
    held_old = make_tree(archive, "held-old", 350,
                         content_age_h=10, dir_age_h=30)
    mark_held(held_old, content_age_h=10, dir_age_h=30)
    make_tree(archive, "old-b", 350, content_age_h=10, dir_age_h=20)
    make_tree(archive, "old-c", 350, content_age_h=10, dir_age_h=10)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB=1,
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
    make_tree(runs, "live-run", 50, content_age_h=0, dir_age_h=0)
    make_tree(archive, "old-a", 600, content_age_h=10, dir_age_h=30)
    make_tree(archive, "old-b", 600, content_age_h=10, dir_age_h=20)
    log = run_guard(
        home,
        RUNS_ARCHIVE_AFTER_HOURS=6, RUNS_ARCHIVE_KEEP_HOURS=72,
        RUNS_WORKSPACE_BUDGET_GB=0,
    )
    assert (archive / "old-a").is_dir()
    assert (archive / "old-b").is_dir()
    assert "BUDGET" not in log
    assert "budget=" not in sweep_line(log)
