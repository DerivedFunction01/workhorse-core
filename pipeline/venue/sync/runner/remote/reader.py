"""Parameterized remote runner, reader shape (venue-refresh
Step 12 remainder).

Checked in once; every checkpoint poll rides this file
instead of a per-run generated script under var/.
Parameters arrive as exec --env values: VENUE_REMOTE_OUT
(the run's out dir, relative to the session root) and
VENUE_OUTPUTS (JSON list of declared output names).
Prints the reader state as one JSON object: checkpoint,
heartbeat and launcher-log tails, exit stamp, results-push
verdict, payload pids, the cgroup-aware machine probe, and
each declared output's size/mtime.
"""

import json
import os
import subprocess
from pathlib import Path

remote_out = os.environ["VENUE_REMOTE_OUT"]
d = Path(remote_out)
ck = d / "checkpoint.json"
log = d / "heartbeat.log"
rp = d / "results-push.json"
jlog = Path(remote_out + ".log")
names = json.loads(os.environ["VENUE_OUTPUTS"])


def _stat(p):
    try:
        s = p.stat()
        return {"size": s.st_size, "mtime": s.st_mtime}
    except OSError:
        return None


def _ecode(p):
    try:
        return int(p.read_text().strip())
    except (OSError, ValueError):
        return None


def _mem_total():
    try:
        for ln in Path("/proc/meminfo").read_text().splitlines():
            if ln.startswith("MemTotal:"):
                return int(ln.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _cg_int(p):
    try:
        n = int(Path(p).read_text().strip())
        return n if 0 <= n < 2**60 else None
    except (OSError, ValueError):
        return None


def _mem_limit():
    v = _cg_int("/sys/fs/cgroup/memory.max")
    return v if v is not None else _cg_int("/sys/fs/cgroup/memory/memory.limit_in_bytes")


def _cpu_limit():
    try:
        parts = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if len(parts) == 2 and parts[0] != "max":
            return int(parts[0]) / int(parts[1])
    except (OSError, ValueError, ZeroDivisionError):
        pass
    q = _cg_int("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    p = _cg_int("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    return q / p if q and p else None


machine = {"nproc": os.cpu_count(), "mem_total_bytes": _mem_total(), "mem_limit_bytes": _mem_limit(), "cpu_limit": _cpu_limit()}
ecode = Path(remote_out + ".exit-code")
out = {"checkpoint": json.loads(ck.read_text()) if ck.exists() else None,
       "heartbeat_tail": log.read_text().strip().split("\n")[-3:] if log.exists() else [],
       "job_log_tail": jlog.read_text(errors="replace").strip().split("\n")[-5:] if jlog.exists() else [],
       "exit_stamp": _ecode(ecode),
       "results_push": json.loads(rp.read_text()) if rp.exists() else None,
       "job_pids": subprocess.run(["pgrep", "-f", remote_out], capture_output=True, text=True).stdout.split(),
       "heartbeat_pids": subprocess.run(["pgrep", "-f", "heartbeat_job"], capture_output=True, text=True).stdout.split(),
       "machine": machine,
       "outputs": {n: _stat(d / n) for n in names}}
print(json.dumps(out))
