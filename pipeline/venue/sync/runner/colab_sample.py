"""Colab process read: the sampler's /proc walk, on the kernel channel.

The record-projection leg (lease lifecycle venue_state)
classifies Colab jobs from their run records — an evidence
clock, not a process quantity (the sampler conviction).
This leaf is the true cure's read: venue_sample's probe
payload form — one /proc snapshot, the full ppid map,
utime+stime and resident pages summed over each root's
descendant set, the root's presence as its liveness —
adapted to the channel a Colab session offers, the kernel
exec (colab exec -f, the funnel's form, as the lease pulse
rides it), and rooted where Colab runs stand: the run
directory /content/runs/<run_id>, its root.pid stamp the
membership the records carry, exactly as the local leg
reads Path.home()/runs. One exec takes the whole census
and reports every candidate it was asked for, in the
sampler's own line format (JOB, in parse_sample's field
order), so a job the read reaches carries the process
names — root_pid, tree_alive, cpu_ticks, rss_bytes — at
the session's own clock rate (the HZ line), and
venue_classify composes the process verdicts over it
exactly as it does for a local venue. One quantity,
fleet-wide, wherever the read stands.

The walk carries the local form's known exposure, stated
here as it is there in substance: membership is one
snapshot's ppid map, so a worker whose intermediate
parent exits reparents out of its root's descendant set
and its ticks fall out of the sum — the sum can understate
a tree, and a tree whose workers all reparented reads
frozen while it works. The corroboration seam downstream
(a wedged verdict licenses nothing without a fresh face)
is the standing guard against that understatement; the
read does not hide it.

The same exec reads each candidate's payload-progress
face: the run's own progress channel, its detached output
tree (the record's remote_out, a top-level tree beside
/content/runs) — the latest modification stamp over the
tree's files, the payload's heartbeat.log among them, and
a heartbeat.log standing in the run directory itself. The
face is carried on the sample as payload_progress_at (an
epoch, or absent when no stamp stands). What it may
decide is narrow, and named: it informs the sample and
the measures — a run whose record evidence froze while
its payload's stamps advance is readable as exactly that
(the d2d4 face) — and it decides nothing in the
classifier: no verdict composes from it, it is not death
evidence, and it corroborates no reap. The classifier
decides on the process quantity alone; a frozen tree
whose payload stamps advance still verdicts on its ticks,
and a reader pricing the pair reads both faces as they
stand.

The traffic bound is the caller's, and it is the parity
design's own bound kept: the projection leg's caller
(venue_state) issues at most one exec per session per
pass, only for the jobs past their progression grace, and
none when no candidate stands — this leaf is payload and
parser only and fires nothing. A candidate the read
cannot report — its run directory stands without a
root.pid (never launched, or the stamp lost), or the
directory does not stand at all — gets no JOB line: the
job keeps the projection's evidence face entire, and the
record's own settle machinery owns the absence. The
fallback is the interim, never a fabricated process face.

Stdlib-only, like its sibling leaf: the payload runs as a
lone exec script on the session and cannot import this
module, so the walk is spelled out there and the parser
is pinned here by fixtures.
"""

import json

# The walk over a candidate's output tree is bounded: the
# face needs the latest stamp, not a census, and a tree
# grown past this many entries has long since stamped
# later than any reader's doubt. The bound is the read's
# own, stated here, not a tuning around the tree.
_OUT_WALK_MAX_ENTRIES = 20000

# The probe payload's embedded interpreter script. It
# mirrors parse_colab_probe below and venue_sample's probe
# walk: the venue side cannot import this module (it runs
# as a lone kernel-exec payload), so the walk is spelled
# out there and the parser is pinned here by fixtures.
# The candidates (run ids and their records' remote_out
# names) ride in as one JSON literal the builder stamps
# over the __CANDIDATES_JSON__ token.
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
    ... or None} — the jobs past their grace, with the
    output tree each one's record names. The body is
    staged to a file and run through the funnel's exec
    form (colab exec -f), never a heredoc: the kernel
    channel takes a file, as the lease pulse's body does."""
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
    root pid, alive, cpu ticks, resident bytes) lands its
    job's process face; a PROGRESS line lands
    payload_progress_at on its run's entry — an entry a
    PROGRESS line alone creates carries the payload face
    and no process face, which is the honest shape of a
    run whose tree the read could not report but whose
    output tree stands. HZ lands the session's clock rate.
    ERR lines collect into errors; malformed lines are
    ignored, never fatal — kernel noise rides the same
    stdout, exactly as the sampler's parser tolerates it."""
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
