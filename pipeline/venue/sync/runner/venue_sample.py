"""Venue-state sampler leaf: the probe payload, its parser, the store.
One SSH exec per local venue per cycle runs the probe payload
(build_probe_command) on the venue and prints line-based facts:
the container's pid occupancy, its cgroup memory reading, the
"""

import importlib.util as _tunables_ilu
import json
import os
import sys
from pathlib import Path

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

# Declared pid budgets by venue shape id, used only when the
# venue's live pids.max cannot be read (the probe reports it
# whenever the cgroup files answer, and the live value always
TEMPLATE_LOCAL_PIDS = 4096
FALLBACK_LOCAL_PIDS = 1024
DEFAULT_PIDS_BY_SHAPE = {
    "local": TEMPLATE_LOCAL_PIDS,
    "local-compact": TEMPLATE_LOCAL_PIDS,
}

# Byte bound on a venue's retained sample log. An append rides
# the staged-write seam as one combined write of the retained
# tail plus the new line, and the transport under that seam
MAX_STORE_BYTES = 2 * 1024 * 1024

# The probe payload's embedded interpreter script. It mirrors
# parse_stat / parse_statm / sum_tree_cpu / sum_tree_rss below:
# the venue side cannot import this module (it runs as a lone
_PROBE_SCRIPT = """\
import os
import sys
from pathlib import Path


def read_first(paths):
    for candidate in paths:
        try:
            return Path(candidate).read_text().strip()
        except OSError:
            continue
    return None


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


def main():
    current = read_first(
        ["/sys/fs/cgroup/pids.current", "/sys/fs/cgroup/pids/pids.current"])
    limit = read_first(
        ["/sys/fs/cgroup/pids.max", "/sys/fs/cgroup/pids/pids.max"])
    if current is None or limit is None:
        print("ERR pids cgroup files unreadable")
    print("PIDS {} {}".format(
        current if current is not None else "?",
        limit if limit is not None else "?"))

    print("CORES {}".format(os.cpu_count() or "?"))

    mem_current = read_first(
        ["/sys/fs/cgroup/memory.current",
         "/sys/fs/cgroup/memory/memory.usage_in_bytes"])
    mem_limit = read_first(
        ["/sys/fs/cgroup/memory.max",
         "/sys/fs/cgroup/memory/memory.limit_in_bytes"])
    if mem_current is None or mem_limit is None:
        print("ERR memory cgroup files unreadable")
    print("MEM {} {}".format(
        mem_current if mem_current is not None else "?",
        mem_limit if mem_limit is not None else "?"))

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

    def tree_ticks(root):
        total = 0
        stack = [root]
        seen = set()
        while stack:
            pid = stack.pop()
            if pid in seen:
                continue
            seen.add(pid)
            total += stats.get(pid, 0)
            stack.extend(children.get(pid, []))
        return total

    def tree_rss_bytes(root):
        total = 0
        stack = [root]
        seen = set()
        while stack:
            pid = stack.pop()
            if pid in seen:
                continue
            seen.add(pid)
            total += resident.get(pid, 0) * page_size
            stack.extend(children.get(pid, []))
        return total

    def disk_used_kb(path):
        try:
            st = os.statvfs(path)
        except OSError:
            return None
        return (st.f_blocks - st.f_bfree) * st.f_frsize // 1024

    root_kb = disk_used_kb("/")
    if root_kb is not None:
        print("DISK root {}".format(root_kb))
    workspace_kb = disk_used_kb("/workspace")
    if workspace_kb is not None:
        print("DISK workspace {}".format(workspace_kb))

    runs = Path.home() / "runs"
    try:
        run_dirs = sorted(p for p in runs.iterdir() if p.is_dir())
    except OSError:
        run_dirs = []
    for run_dir in run_dirs:
        stamp = run_dir / "root.pid"
        if not stamp.exists():
            continue
        try:
            root = int(stamp.read_text().strip())
        except (OSError, ValueError):
            print("ERR {} root.pid unreadable".format(run_dir.name))
            continue
        alive = 1 if root in stats else 0
        ticks = tree_ticks(root) if alive else 0
        rss = tree_rss_bytes(root) if alive else 0
        print("JOB {} {} {} {} {}".format(run_dir.name, root, alive, ticks, rss))


main()
"""


def build_probe_command() -> str:
    """The single SSH exec payload: run the embedded reader on
    the venue and print the PIDS / MEM / DISK / JOB / ERR lines
    parse_sample consumes."""
    return "python3 - <<'VENUE_SAMPLE_EOF'\n" + _PROBE_SCRIPT + "VENUE_SAMPLE_EOF\n"


def parse_stat(text: str):
    """One /proc/<pid>/stat line -> (pid, (ppid, utime, stime)).
    The comm field may contain spaces and parentheses, so the
    fixed fields are read after the last ')': the remainder
    """
    rparen = text.rfind(")")
    head = text[: text.find(" ")] if " " in text else ""
    if rparen < 0 or not head.isdigit():
        return None
    fields = text[rparen + 2 :].split()
    if len(fields) < 13:
        return None
    try:
        ppid = int(fields[1])
        utime = int(fields[11])
        stime = int(fields[12])
    except ValueError:
        return None
    return int(head), (ppid, utime, stime)


def sum_tree_cpu(stat_by_pid: dict, roots=None) -> dict:
    """Sum utime+stime over each root's whole descendant tree.
    stat_by_pid maps pid -> (ppid, utime, stime). With roots
    given, returns {root: ticks} for exactly those roots (a root
    """
    children = {}
    for pid, (ppid, _utime, _stime) in stat_by_pid.items():
        children.setdefault(ppid, []).append(pid)
    if roots is None:
        roots = [
            pid
            for pid, (ppid, _u, _s) in stat_by_pid.items()
            if ppid not in stat_by_pid
        ]
    sums = {}
    for root in roots:
        total = 0
        stack = [root]
        seen = set()
        while stack:
            pid = stack.pop()
            if pid in seen:
                continue
            seen.add(pid)
            entry = stat_by_pid.get(pid)
            if entry is not None:
                total += entry[1] + entry[2]
            stack.extend(children.get(pid, []))
        sums[root] = total
    return sums


def parse_statm(text: str):
    """One /proc/<pid>/statm line -> resident pages.
    statm's fields are page counts: total program size
    first, resident set size second. Returns None for a
    """
    fields = text.split()
    if len(fields) < 2:
        return None
    try:
        return int(fields[1])
    except ValueError:
        return None


def sum_tree_rss(resident_by_pid: dict, stat_by_pid: dict, roots=None) -> dict:
    """Sum resident pages over each root's whole descendant
    tree.
    The tree's shape comes from stat_by_pid (pid -> (ppid,
    """
    children = {}
    for pid, (ppid, _utime, _stime) in stat_by_pid.items():
        children.setdefault(ppid, []).append(pid)
    if roots is None:
        roots = [
            pid
            for pid, (ppid, _u, _s) in stat_by_pid.items()
            if ppid not in stat_by_pid
        ]
    sums = {}
    for root in roots:
        total = 0
        stack = [root]
        seen = set()
        while stack:
            pid = stack.pop()
            if pid in seen:
                continue
            seen.add(pid)
            total += resident_by_pid.get(pid, 0)
            stack.extend(children.get(pid, []))
        sums[root] = total
    return sums


def declared_pids(shape_id):
    """The declared pid budget for a shape id, or None."""
    if shape_id is None:
        return None
    return DEFAULT_PIDS_BY_SHAPE.get(shape_id)


def pids_capacity_face(sample: dict, shape_id=None) -> dict:
    """The venue's pid capacity with its basis stamped
    (envelope.declared_capacity's form): the sample's live
    pids_max when it was readable ("live"), else the
    """
    live = sample.get("pids_max")
    if live is not None:
        return {"pids": live, "pids_basis": "live"}
    declared = declared_pids(shape_id)
    if declared is not None:
        return {"pids": declared, "pids_basis": "declared"}
    if isinstance(shape_id, str) and (shape_id == "local" or shape_id.startswith("local-")):
        return {"pids": FALLBACK_LOCAL_PIDS, "pids_basis": "fallback"}
    return {"pids": None, "pids_basis": None}


def effective_pids_capacity(sample: dict, shape_id=None):
    """The venue's pid capacity: the sample's live pids_max
    when it was readable, else the declared budget for the
    shape, else the labelled local fallback, else None.
    """
    return pids_capacity_face(sample, shape_id)["pids"]


KB_PER_GB = 1048576


def _gb(kb):
    """Used KB -> GB at the surface's one decimal, or None
    for a missing reading."""
    if kb is None:
        return None
    return round(kb / KB_PER_GB, 1)


def load_disk_thresholds(var_dir) -> dict:
    """Per-target disk budgets from the untracked seed
    (var/disk-thresholds.json): {target: {"warn_gb": ...,
    "stop_gb": ...}} — each instance's DISK_WARN_GB /
    """
    try:
        data = json.loads((Path(var_dir) / "disk-thresholds.json").read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    budgets = {}
    for target, entry in data.items():
        if not isinstance(entry, dict):
            continue
        warn = entry.get("warn_gb")
        stop = entry.get("stop_gb")
        if isinstance(warn, (int, float)) and isinstance(stop, (int, float)):
            budgets[str(target)] = {"warn_gb": warn, "stop_gb": stop}
    return budgets


def disk_block(sample: dict, thresholds):
    """One sample's disk block for the state surface, or
    None when the venue carries no budget (thresholds
    missing) or the probe read no root store.
    """
    if not thresholds:
        return None
    root_gb = _gb(sample.get("disk_root_used_kb"))
    if root_gb is None:
        return None
    warn = thresholds["warn_gb"]
    stop = thresholds["stop_gb"]
    if root_gb >= stop:
        state = "stop"
    elif root_gb >= warn:
        state = "warn"
    else:
        state = "ok"
    return {
        "root_used_gb": root_gb,
        "workspace_used_gb": _gb(sample.get("disk_workspace_used_kb")),
        "warn_gb": warn,
        "stop_gb": stop,
        "state": state,
    }


def carried_disk_block(prev_state):
    """The disk block an unreachable state carries: the
    previous state file's block, stamped with the last
    successful sample's time as disk_sampled_at — a venue
    """
    if not isinstance(prev_state, dict):
        return None
    block = prev_state.get("disk")
    if not isinstance(block, dict):
        return None
    carried = dict(block)
    stamp = block.get("disk_sampled_at") or prev_state.get("sampled_at")
    if stamp is not None:
        carried["disk_sampled_at"] = stamp
    return carried


def carried_jobs_block(prev_state):
    """The jobs an unreachable state carries: the previous
    state file's jobs, each re-verdicted "unreachable" —
    a dark venue reads with its jobs held at their last
    """
    if not isinstance(prev_state, dict):
        return []
    jobs = prev_state.get("jobs")
    if not isinstance(jobs, list):
        return []
    carried = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        held = dict(job)
        held["verdict"] = "unreachable"
        carried.append(held)
    return carried


def unreachable_since(prev_state, at):
    """When the venue went dark: the previous state's own
    unreachable_since when it was already dark — the anchor
    is the FIRST dark sample, not the latest — else this
    """
    if isinstance(prev_state, dict) and prev_state.get("state") == "unreachable":
        since = prev_state.get("unreachable_since")
        if since is not None:
            return since
    return at


def _int_or_none(token):
    try:
        return int(token)
    except (TypeError, ValueError):
        return None


def parse_sample(text: str, venue: str, at) -> dict:
    """Probe output -> the sample dict.
    {venue, at, pids_current, pids_max, cores,
    memory_current_bytes, memory_max_bytes, jobs: [{run_id, root_pid, tree_alive,
    """
    sample = {
        "venue": venue,
        "at": at,
        "pids_current": None,
        "pids_max": None,
        "cores": None,
        "memory_current_bytes": None,
        "memory_max_bytes": None,
        "disk_root_used_kb": None,
        "disk_workspace_used_kb": None,
        "jobs": [],
        "errors": [],
    }
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        kind = parts[0]
        if kind == "PIDS" and len(parts) == 3:
            sample["pids_current"] = _int_or_none(parts[1])
            if parts[2] != "max":
                sample["pids_max"] = _int_or_none(parts[2])
        elif kind == "CORES" and len(parts) == 2:
            sample["cores"] = _int_or_none(parts[1])
        elif kind == "MEM" and len(parts) == 3:
            sample["memory_current_bytes"] = _int_or_none(parts[1])
            if parts[2] != "max":
                sample["memory_max_bytes"] = _int_or_none(parts[2])
        elif kind == "DISK" and len(parts) == 3 and parts[1] in ("root", "workspace"):
            sample[f"disk_{parts[1]}_used_kb"] = _int_or_none(parts[2])
        elif kind == "JOB" and len(parts) in (5, 6):
            root_pid = _int_or_none(parts[2])
            cpu_ticks = _int_or_none(parts[4])
            rss_bytes = _int_or_none(parts[5]) if len(parts) == 6 else None
            if root_pid is None or cpu_ticks is None or parts[3] not in ("0", "1"):
                continue
            if len(parts) == 6 and rss_bytes is None:
                continue
            sample["jobs"].append(
                {
                    "run_id": parts[1],
                    "root_pid": root_pid,
                    "tree_alive": parts[3] == "1",
                    "cpu_ticks": cpu_ticks,
                    "rss_bytes": rss_bytes,
                }
            )
        elif kind == "ERR":
            sample["errors"].append(line[4:].strip())
    return sample


# --- declared backoff for DOWN / stale / absent targets ---
# Register N-3, priced by the tailscale plan: a target that
# does not answer is re-read on a doubling interval from the


def next_interval_s(current, *, live: bool):
    """The interval after one reading: the floor when the
    target answered live; double the standing interval
    (from the floor when none stands) capped at BACKOFF_CAP_S"""
    if live:
        return tunables.value("sample_backoff_floor_s")
    base = current if isinstance(current, (int, float)) and current > 0 else tunables.value("sample_backoff_floor_s")
    return min(tunables.value("sample_backoff_cap_s"), base * tunables.value("sample_backoff_factor"))


def backoff_stamp(previous, *, live: bool, at_epoch):
    """One target's next-read stamp after a reading at
    at_epoch: {interval_s, next_read_at, live}. previous is
    the standing stamp dict or None. This stamp is the"""
    current = previous.get("interval_s") if isinstance(previous, dict) else None
    interval = next_interval_s(current, live=live)
    return {
        "interval_s": interval,
        "next_read_at": None if at_epoch is None else at_epoch + interval,
        "live": bool(live),
    }


def backoff_due(stamp, at_epoch) -> bool:
    """Whether a target carrying stamp is due a read at
    at_epoch: no stamp, or a stamp with no next_read_at, is
    always due."""
    if not isinstance(stamp, dict):
        return True
    due_at = stamp.get("next_read_at")
    if due_at is None or at_epoch is None:
        return True
    return at_epoch >= due_at


class SampleStore:
    """JSON-lines sample store: var/venue-samples-<target>.jsonl
    under the venue root, one line per sample.
    Appends ride the foundation seam's staged_write (read the
    """

    def __init__(self, root=None, writer=None):
        if root is not None:
            self._root = Path(root)
        else:
            self._root = self._default_root()
        self._writer = writer
        self._writer_tried = writer is not None

    @staticmethod
    def _foundation():
        from .foundation import REPO, staged_write

        return REPO, staged_write

    def _default_root(self):
        repo, _ = self._foundation()
        return repo / "var"

    def _platform_staged_write(self):
        if not self._writer_tried:
            self._writer_tried = True
            try:
                _, self._writer = self._foundation()
            except Exception:
                self._writer = None
        return self._writer

    def _staged_write(self, path, data: bytes):
        staged = self._platform_staged_write()
        if staged is None:
            raise RuntimeError(
                "SampleStore has no writer: the foundation seam is "
                "unavailable in this load context — pass writer= "
                "(the bin and the package context resolve it from "
                ".foundation)"
            )
        staged(path, data)

    def path_for(self, target: str) -> Path:
        return self._root / f"venue-samples-{target}.jsonl"

    def backoff_path_for(self, target: str) -> Path:
        return self._root / f"venue-sample-backoff-{target}.json"

    def load_backoff(self, target: str):
        """The target's standing next-read stamp, or None
        when none stands or it does not parse."""
        try:
            data = json.loads(self.backoff_path_for(str(target)).read_text())
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def save_backoff(self, target: str, stamp: dict) -> Path:
        """Persist one target's next-read stamp through the
        same staged-write seam as the samples."""
        path = self.backoff_path_for(str(target))
        path.parent.mkdir(parents=True, exist_ok=True)
        self._staged_write(path, (json.dumps(stamp, sort_keys=True) + "\n").encode())
        return path

    def append(self, sample: dict) -> Path:
        path = self.path_for(str(sample["venue"]))
        path.parent.mkdir(parents=True, exist_ok=True)
        line = (json.dumps(sample, sort_keys=True) + "\n").encode()
        lines = path.read_bytes().splitlines(keepends=True) if path.exists() else []
        lines.append(line)
        total = sum(len(kept) for kept in lines)
        while total > MAX_STORE_BYTES and len(lines) > 2:
            total -= len(lines.pop(0))
        self._staged_write(path, b"".join(lines))
        return path

    def history(self, venue: str) -> list:
        """The venue's full sample history, oldest first;
        [] when the store holds none. Malformed lines are
        skipped."""
        path = self.path_for(str(venue))
        if not path.exists():
            return []
        samples = []
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                samples.append(json.loads(line))
            except ValueError:
                continue
        return samples

    def last_two(self, venue: str) -> list:
        """The venue's last two samples, oldest first; fewer
        when the store holds fewer, [] when it holds none.
        Malformed lines are skipped."""
        return self.history(venue)[-2:]
