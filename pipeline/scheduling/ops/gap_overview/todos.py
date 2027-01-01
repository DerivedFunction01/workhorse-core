"""The gap overview's todos measures, split from
bin/gap-overview along the file's own seams; the bin
re-exports every name here.
"""

import json
import os
import shutil
from pathlib import Path
from .core import (REPO_ROOT, TERMINAL_TODO_STATES, parse_iso, project_roots, read_json, todo_measure)


def boot_stamps(st):
    """The VM boot stamps the stall measure prices
    its miss windows against, from the boots store
    (serve-boots.json's form: a list of stamps or of
    records carrying one, or a mapping with a boots
    list). An absent or unreadable store names no
    boots — the channel read then rests on the stamp
    tool alone, an honest absence."""
    try:
        data = read_json(st["boots"])
    except (OSError, json.JSONDecodeError):
        return []
    entries = data.get("boots") if isinstance(data, dict) else data
    stamps = []
    for entry in entries or []:
        raw = entry
        if isinstance(entry, dict):
            raw = next(
                (entry.get(key) for key in
                 ("booted_at", "booted", "at", "ts", "time")
                 if entry.get(key)),
                None,
            )
        stamp = parse_iso(raw)
        if stamp is not None:
            stamps.append(stamp)
    return stamps


def _stamp_answering(tool):
    """The stamp tool answering: resolvable on PATH,
    or — for the tool this repo ships — present at
    its repo-tree home (pipeline/workrecord/<tool>).
    The serve environment's PATH carries no
    workrecord dir, so a PATH-only read reports the
    channel down on every pass while the tool stands
    in the tree; the tree is the tool's other home,
    and presence there is the same answering face."""
    if shutil.which(tool) is not None:
        return True
    if os.path.basename(tool) != tool:
        return False
    home = REPO_ROOT / "pipeline" / "workrecord" / tool
    return home.is_file() and os.access(home, os.X_OK)


def channel_health(st, now, window_start, boots):
    """The same-pass channel-health read for one
    miss window: the checkpoint stamp tool answering
    (GAP_OVERVIEW_STAMP_TOOL, default wb, resolved
    on PATH or at its repo-tree home — presence is
    the answering face this leg can read without
    driving the tool) and no boot inside the window.
    Healthy only when both stand."""
    tool = os.environ.get("GAP_OVERVIEW_STAMP_TOOL") or "wb"
    answering = _stamp_answering(tool)
    in_window = [
        stamp.isoformat() for stamp in boots
        if window_start is not None and window_start <= stamp <= now
    ]
    return {
        "stamp_tool": tool,
        "stamp_answering": answering,
        "boots_in_window": in_window,
        "healthy": answering and not in_window,
    }


def stall_reading(st, now, boots, basis, status, stop, root):
    """One flagged todo's stall determination: the
    channel-health read over its miss window plus
    the work-evidence read this leg can take at
    measure time (todo status and stop, worktree
    presence). main adds the run-evidence leg from
    the same pass's runs section before the
    overview stands. Determined only when the
    channel is healthy and the line is neither
    done nor held by its declared stop."""
    health = channel_health(st, now, basis, boots)
    reasons = []
    if not health["stamp_answering"]:
        reasons.append("stamp-tool-not-answering")
    if health["boots_in_window"]:
        reasons.append("boot-inside-miss-window")
    done = (status or "").strip().lower() in TERMINAL_TODO_STATES
    if done:
        reasons.append("line-done")
    if stop:
        reasons.append("held-by-declared-stop")
    return {
        "determined": health["healthy"] and not done and not stop,
        "reasons": reasons,
        "channel_health": health,
        "work_evidence": {
            "todo_status": status,
            "held_by_stop": bool(stop),
            "worktree_present": bool(root and Path(root).is_dir()),
            "run_evidence_fresh": None,
        },
    }


def measure_todos(st, now):
    """Flagged doing todos past their cadence, declared
    stops as intake, and per-program coverage counts."""
    flagged = []
    stops = []
    coverage = {}
    boots = boot_stamps(st)
    roots = project_roots(st["repos_registry"])
    armed_files = sorted(st["armed"].glob("*.json"))
    for path in armed_files:
        try:
            row = read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        programme = row.get("programme") or row.get("project") or "?"
        cov = coverage.setdefault(
            programme, {"armed": 0, "doing": 0, "flagged": 0}
        )
        cov["armed"] += 1
        root = roots.get(row.get("project") or "")
        todo_path = None
        if root:
            todo_path = (
                Path(root)
                / ".plans"
                / (row.get("bundle") or "")
                / "todos"
                / f"{row.get('todo')}.md"
            )
        if todo_path is None or not todo_path.exists():
            # The armed row's own tree: the workbench
            # harness arms its rows under its own project
            # name, which the repos registry need not
            # carry, and a repo root need not carry its
            # plans at its top. The todo file the harness
            # itself reads stands under the armed store's
            # own workrecord tree; the measure reads it
            # there before it reads the row blind.
            own = (
                Path(st["armed"]).parent
                / ".plans"
                / (row.get("bundle") or "")
                / "todos"
                / f"{row.get('todo')}.md"
            )
            if own.exists():
                todo_path = own
        status, newest, stop = (
            todo_measure(todo_path)
            if todo_path
            else (None, None, None)
        )
        # The todo file is the live record; the armed
        # row's status is the snapshot taken when the
        # row was armed. When the file carries a status
        # it governs the doing count — a row whose todo
        # has since completed is not doing work, however
        # the row still reads. The row's status is the
        # fallback only when the file cannot speak (no
        # resolvable path, an absent file, or a file
        # carrying no status line).
        if status is not None:
            if status != "doing":
                continue
        elif row.get("status") != "doing":
            continue
        cov["doing"] += 1
        cadence_s = int(row.get("cadence_minutes") or 15) * 60
        basis = newest or parse_iso(row.get("armed_at"))
        age_s = (now - basis).total_seconds() if basis else None
        item_id = f"todo:{row.get('project')}:{row.get('todo')}"
        if stop:
            parsed = None
            try:
                parsed = json.loads(stop)
            except json.JSONDecodeError:
                parsed = None
            stops.append(
                {
                    "id": item_id,
                    "programme": programme,
                    "stop": parsed,
                    "stop_raw_present": parsed is None,
                }
            )
        if age_s is not None and age_s > cadence_s:
            cov["flagged"] += 1
            flagged.append(
                {
                    "kind": "todo",
                    "id": item_id,
                    "programme": programme,
                    "project": row.get("project"),
                    "todo": row.get("todo"),
                    "title": row.get("title"),
                    "age_s": int(age_s),
                    "bound_s": cadence_s,
                    "last_progress_at": basis.isoformat()
                    if basis
                    else None,
                    "todo_status": status,
                    "source": str(todo_path) if todo_path else None,
                    "stall": stall_reading(
                        st, now, boots, basis, status, stop, root
                    ),
                }
            )
    return flagged, stops, coverage


def measure_lanes(st):
    """Declared stops and coverage from lane status
    records: every registered repo whose root carries a
    lanes/ directory contributes its lane files (the
    population of programs whose lanes work from lane
    goal files, not armed todos). A lane file's stop line
    is intake in the todo form — same parse, same entry
    shape, a lane: id. Lane checkpoint aging stays with
    each program's own watcher; this leg carries the
    stop intake and the population census only."""
    stops = []
    coverage = {}
    try:
        data = read_json(st["repos_registry"])
    except (OSError, json.JSONDecodeError):
        return stops, coverage
    seen_roots = set()
    for key, entry in sorted((data.get("repos") or {}).items()):
        root = entry.get("root")
        if not root or root in seen_roots:
            continue
        lanes_dir = Path(root) / "lanes"
        if not lanes_dir.is_dir():
            continue
        seen_roots.add(root)
        cov = coverage.setdefault(key, {"lanes": 0, "lanes_stopped": 0})
        for path in sorted(lanes_dir.glob("*.md")):
            cov["lanes"] += 1
            _status, _newest, stop = todo_measure(path)
            if not stop:
                continue
            cov["lanes_stopped"] += 1
            parsed = None
            try:
                parsed = json.loads(stop)
            except json.JSONDecodeError:
                parsed = None
            stops.append(
                {
                    "id": f"lane:{key}:{path.stem}",
                    "programme": key,
                    "stop": parsed,
                    "stop_raw_present": parsed is None,
                }
            )
    return stops, coverage


