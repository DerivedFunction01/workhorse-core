"""Colab process read: the sampler's /proc walk, on the kernel channel.
The record-projection leg (lease lifecycle venue_state)
classifies Colab jobs from their run records — an evidence
clock, not a process quantity (the sampler conviction).
"""

import json

# The declared backoff (floor, doubling, cap, next-read
# stamp) has one home — venue_sample — and is re-exported
# here so a Colab sampling pass prices a dark session on
# the same schedule as a dark local target, never a second
# definition. The sibling loads by package import in the
# runner package and by file path in the standalone leaf
# context (the unit tests' module loader).
try:
    from .venue_sample import (
        BACKOFF_CAP_S,
        BACKOFF_FACTOR,
        BACKOFF_FLOOR_S,
        backoff_due,
        backoff_stamp,
        next_interval_s,
    )
except ImportError:  # standalone leaf load
    import importlib.util as _ilu
    from pathlib import Path as _P

    _spec = _ilu.spec_from_file_location(
        "venue_sample_sibling", _P(__file__).resolve().parent / "venue_sample.py"
    )
    _vs = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_vs)
    BACKOFF_CAP_S = _vs.BACKOFF_CAP_S
    BACKOFF_FACTOR = _vs.BACKOFF_FACTOR
    BACKOFF_FLOOR_S = _vs.BACKOFF_FLOOR_S
    backoff_due = _vs.backoff_due
    backoff_stamp = _vs.backoff_stamp
    next_interval_s = _vs.next_interval_s

# The walk over a candidate's output tree is bounded: the
# face needs the latest stamp, not a census, and a tree
# grown past this many entries has long since stamped
_OUT_WALK_MAX_ENTRIES = 20000

# The probe payload's embedded interpreter script. It
# mirrors parse_colab_probe below and venue_sample's probe
# walk: the venue side cannot import this module (it runs
_PROBE_SCRIPT = """\
import json
import os
from pathlib import Path

CANDIDATES = json.loads(__CANDIDATES_JSON__)


def stat_fields(text):
    rparen = text.rfind(")")
    if rparen < 0:
        return None
    fields = text[rparen + 2:].split()
    if len(fields) < 13:
        return None
    try:
        return int(fields[1]), int(fields[11]) + int(fields[12])
    except ValueError:
        return None


def statm_resident_pages(entry):
    try:
        fields = (entry / "statm").read_text().split()
        return int(fields[1])
    except (OSError, IndexError, ValueError):
        return 0


def latest_stamp(root, budget):
    latest = None
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            budget[0] -= 1
            if budget[0] < 0:
                return latest
            try:
                stamp = os.path.getmtime(os.path.join(dirpath, name))
            except OSError:
                continue
            if latest is None or stamp > latest:
                latest = stamp
    return latest


def main():
    try:
        hz = os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError):
        hz = None
    if hz:
        print("HZ {}".format(hz))

    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError):
        page_size = 4096

    stats = {}
    resident = {}
    children = {}
    proc = Path("/proc")
    try:
        entries = list(proc.iterdir())
    except OSError:
        entries = []
        print("ERR proc unreadable")
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            parsed = stat_fields((entry / "stat").read_text())
        except OSError:
            continue
        if parsed is None:
            continue
        ppid, ticks = parsed
        pid = int(entry.name)
        stats[pid] = ticks
        resident[pid] = statm_resident_pages(entry)
        children.setdefault(ppid, []).append(pid)

    def tree_sum(root, table, scale):
        total = 0
        stack = [root]
        seen = set()
        while stack:
            pid = stack.pop()
            if pid in seen:
                continue
            seen.add(pid)
            total += table.get(pid, 0) * scale
            stack.extend(children.get(pid, []))
        return total

    cwd = os.getcwd()
    base = Path("/content") if cwd == "/content" else Path(cwd)
    runs = base / "runs"
    for cand in CANDIDATES:
        run_id = cand["run_id"]
        run_dir = runs / run_id
        progress = None
        if run_dir.is_dir():
            heartbeat = run_dir / "heartbeat.log"
            if heartbeat.is_file():
                try:
                    progress = heartbeat.stat().st_mtime
                except OSError:
                    progress = None
            stamp = run_dir / "root.pid"
            if stamp.is_file():
                try:
                    root = int(stamp.read_text().strip())
                except (OSError, ValueError):
                    print("ERR {} root.pid unreadable".format(run_id))
                    root = None
                if root is not None:
                    alive = 1 if root in stats else 0
                    ticks = tree_sum(root, stats, 1) if alive else 0
                    rss = tree_sum(root, resident, page_size) if alive else 0
                    print("JOB {} {} {} {} {}".format(run_id, root, alive, ticks, rss))
        out_rel = cand.get("remote_out")
        if out_rel:
            out_dir = base / out_rel
            if out_dir.is_dir():
                stamp = latest_stamp(out_dir, [_OUT_WALK_MAX])
                if stamp is not None and (progress is None or stamp > progress):
                    progress = stamp
        if progress is not None:
            print("PROGRESS {} {}".format(run_id, int(progress)))


main()
"""


def build_colab_probe_script(candidates) -> str:
    """The kernel-exec payload's file body: the embedded
    reader with the candidate census stamped in.
    candidates is a list of {"run_id": ..., "remote_out":
    """
    payload = json.dumps(
        [
            {"run_id": str(c["run_id"]), "remote_out": c.get("remote_out")}
            for c in candidates
        ]
    )
    script = _PROBE_SCRIPT.replace("_OUT_WALK_MAX", str(_OUT_WALK_MAX_ENTRIES))
    return script.replace("__CANDIDATES_JSON__", repr(payload))


def _int_or_none(token):
    try:
        return int(token)
    except (TypeError, ValueError):
        return None


def parse_colab_probe(text: str) -> dict:
    """Probe output -> the read.
    {"hz": int or None, "jobs": {run_id: {...}}, "errors":
    [...]}. A JOB line (the sampler's field order: run id,
    """
    read = {"hz": None, "jobs": {}, "errors": []}
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        kind = parts[0]
        if kind == "HZ" and len(parts) == 2:
            hz = _int_or_none(parts[1])
            if hz:
                read["hz"] = hz
        elif kind == "JOB" and len(parts) == 6:
            root_pid = _int_or_none(parts[2])
            cpu_ticks = _int_or_none(parts[4])
            rss_bytes = _int_or_none(parts[5])
            if root_pid is None or cpu_ticks is None or rss_bytes is None:
                continue
            if parts[3] not in ("0", "1"):
                continue
            read["jobs"][parts[1]] = {
                "root_pid": root_pid,
                "tree_alive": parts[3] == "1",
                "cpu_ticks": cpu_ticks,
                "rss_bytes": rss_bytes,
            }
        elif kind == "PROGRESS" and len(parts) == 3:
            stamp = _int_or_none(parts[2])
            if stamp is None:
                continue
            entry = read["jobs"].setdefault(parts[1], {})
            entry["payload_progress_at"] = stamp
        elif kind == "ERR":
            read["errors"].append(line[4:].strip())
    return read
