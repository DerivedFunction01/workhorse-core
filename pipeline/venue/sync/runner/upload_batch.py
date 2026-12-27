#!/usr/bin/env python3
"""The launch window's batched verify (stall packet
item 3): one probe exec per window prices every plain
leg, instead of one probe exec per leg per phase.

The fork, decided on the tree's evidence: the plain
path's verify multiplicity could be cured by batching
the verify, or by folding plain legs under the chunked
transfer wholesale now that item 1 makes the routing
declarable. The fold is refused on the transfer's own
numbers: a chunked upload spends at least three execs
per leg — the part-hash probe, the reassemble, the
cleanup — plus a local part copy and a far-side
reassemble rewrite, for any part count, so a single-part
leg pays three execs against the plain path's two probe
execs and a two-part leg (a 48 MiB counts part) pays
three execs and two uploads against one upload and two
probes. The fold reduces the exec count for no leg in
the plain population; it raises it for every one. The
split therefore stands as items 1 and 2 already imply
it: legs over the plain threshold and legs declared
route: transfer ride the transfer, whose part-hash
probe already reads every part in one exec and whose
verify is its reassemble; plain legs batch here.

The form: execute prices a fresh window's plain legs
once (slot, size, SHA-256 — the verify probe's model)
and builds this face. The first plain leg consults it:
one probe exec reads every priced slot, a leg whose
slot already holds its verified bytes takes item 2's
skip on the batched reading, and a leg whose reading
mismatches uploads under item 2's retry discipline
with its verify deferred. After the window's last
plain leg, finish() reads the uploaded legs' slots in
one more probe exec and journals each leg's standing
verdict from the batched reading. A fresh window's
probe exec count is therefore two, however many plain
legs it carries.

The disciplines are the standing ones, unchanged: the
skip is item 2's (hash-keyed, journaled on the
launch-health journal naming the skip); a mismatch at
the post read fails with probe_slot's own error faces,
journaled per leg; the retry is upload_with_retries
entire. The batched reads themselves ride the evidence
discipline of item 4's window read — one attempt under
the standing probe timeout, no retries: a batched read
that does not answer is no evidence, never an error.
On no evidence at the pre read the face abstains and
every leg rides item 2's per-leg form entire; on no
evidence at the post read, each deferred leg falls
back to its own probe_slot verify, so no leg is ever
left unverified because a batched read failed. A leg
the face did not price (a sealed-byte leg, whose
shipped bytes are not the on-disk file's; a leg over
the chunk threshold, which rides the transfer) is
never consulted and rides the standing form.

A resumed window never builds this face: item 4's
resume face owns the re-entered window's evidence,
and its unverified remainder rides the per-leg form.
The seed and branch windows keep their own forms, as
they do under item 4.
"""

import hashlib
import sys
import os
import subprocess
from pathlib import Path

from .foundation import REPO, colab, json_object_from_output, lease
from .run_dir import run_upload_dir
from .upload_plain import probe_slot
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
def read_slots(session, tag, phase, slots, heartbeat=None):
    """One probe exec reading every named slot's size
    and SHA-256 — the verify probe's model pointed at
    the window's leg list instead of one slot. Returns
    {slot: {"size", "sha256"}} (a slot that does not
    stand reads size and sha256 None), or None when the
    read does not answer — a timeout, a nonzero return,
    an unreadable response: no evidence, never an
    error. One attempt under the standing probe timeout
    (VENUE_RUN_PROBE_TIMEOUT_S), the evidence discipline
    of window_resume's read: a stalled channel converts
    to the caller's fallback at once, never into stacked
    retries against the stall. The script is named per
    window and phase, on the per-leg probe's own rule:
    a channel that stages a file by name and keeps the
    first copy it saw runs this window's script for this
    phase, never another window's."""
    script = REPO / "var" / f"upload-probe-{tag}-batch-{phase}.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "import hashlib, json, os\n"
        f"SLOTS = {list(slots)!r}\n"
        "out = {}\n"
        "for p in SLOTS:\n"
        "    if os.path.exists(p):\n"
        "        h = hashlib.sha256()\n"
        "        with open(p, 'rb') as fh:\n"
        "            while c := fh.read(1024 * 1024):\n"
        "                h.update(c)\n"
        "        out[p] = {'size': os.path.getsize(p), 'sha256': h.hexdigest()}\n"
        "    else:\n"
        "        out[p] = {'size': None, 'sha256': None}\n"
        "print(json.dumps(out))\n"
    )
    if heartbeat is not None:
        heartbeat()
    timeout = int(env.get("VENUE_RUN_PROBE_TIMEOUT_S", "300"))
    try:
        r = colab("exec", "-s", session, "--timeout", "120", "-f", str(script), timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    if r.returncode != 0:
        return None
    try:
        landed = json_object_from_output(r.stdout)
    except ValueError:
        return None
    if not isinstance(landed, dict):
        return None
    return landed


def _matches(reading, size, sha) -> bool:
    """The pure compare, on the verify probe's own rule:
    a slot is verified when the reading carries it with
    size and SHA-256 both equal — a size match with
    foreign bytes is not verified (the B3-S3b rule)."""
    return isinstance(reading, dict) and reading.get("size") == size and reading.get("sha256") == sha


def _verify_error(dest_name, reading, size, sha) -> str:
    """The standing verify faces for a reading that
    differs — probe_slot's mismatch strings exactly, so
    a batched verdict and a per-leg verdict read
    identically on the record and in the journal."""
    landed_size = reading.get("size") if isinstance(reading, dict) else None
    if landed_size != size:
        return f"upload verify: {dest_name} landed at {landed_size} bytes, expected {size}"
    return f"upload verify: {dest_name} landed with sha256 {reading.get('sha256')}, expected {sha} — the slot holds foreign bytes"


class WindowBatch:
    """A fresh window's batched-verify face, held by
    execute for the window's duration and consulted by
    upload_one per plain leg: the pre read is lazy at
    the first priced leg (after the run dir's create, so
    the slots it reads are the window's own), and the
    deferred verifies settle at finish(), which execute
    calls after the window's last plain leg — before
    the seed and branch windows spend the channel, so a
    verify failure fails the window before their work.
    """

    def __init__(self, session, tag, legs, heartbeat=None):
        self.session = session
        self.tag = tag
        self.heartbeat = heartbeat
        # slot -> (dest_name, size, sha256): the window's
        # priced plain legs, priced by window_batch from
        # the local sources before the first leg ships.
        self.legs = dict(legs)
        self._pre = None  # None: unread; False: no evidence; dict: the readings
        self._pending = []  # deferred legs, in ship order

    def _pre_readings(self):
        if self._pre is None:
            readings = read_slots(self.session, self.tag, "pre", sorted(self.legs), self.heartbeat)
            self._pre = readings if readings is not None else False
        return self._pre

    def pre_verdict(self, slot, size, sha):
        """This leg's disposition from the batched pre
        read: "skip" (the slot already holds the leg's
        verified bytes — item 2's skip), "upload" (the
        reading differs — the leg uploads and defers its
        verify), or None when the face abstains for this
        leg: the leg was not priced, or the pre read
        answered nothing. On None the caller runs the
        standing per-leg form entire."""
        if slot not in self.legs:
            return None
        readings = self._pre_readings()
        if readings is False:
            return None
        return "skip" if _matches(readings.get(slot), size, sha) else "upload"

    def defer(self, slot, probe, dest_name, size, sha, window_started, budget_s):
        """Register an uploaded leg for the batched post
        verify, carrying everything its per-leg fallback
        needs (the leg's own probe file and the window
        clocks probe_slot consults) so finish()'s
        fallback is the standing discipline entire."""
        self._pending.append(
            {"slot": slot, "probe": probe, "dest_name": dest_name, "size": size,
             "sha": sha, "window_started": window_started, "budget_s": budget_s})

    def finish(self, heartbeat=None):
        """Settle every deferred leg's verify and return
        the first failure's standing error string, or
        None. With a post reading: each leg journals its
        verdict (stage "probe", its dest_name as the
        detail, exactly probe_slot's journaling) and a
        mismatch yields its standing error. With no post
        reading: each leg falls back to its own
        probe_slot verify under the standing discipline,
        and the first failure returns at once — the
        sequential form the per-leg path has always run.
        No deferred legs: no read, no error."""
        beat = self.heartbeat if heartbeat is None else heartbeat
        if not self._pending:
            return None
        readings = read_slots(self.session, self.tag, "post", [leg["slot"] for leg in self._pending], beat)
        if readings is not None:
            first_error = None
            for leg in self._pending:
                reading = readings.get(leg["slot"])
                if _matches(reading, leg["size"], leg["sha"]):
                    lease.append_launch_outcome(REPO, self.session, "probe", True, leg["dest_name"])
                else:
                    lease.append_launch_outcome(REPO, self.session, "probe", False, leg["dest_name"])
                    if first_error is None:
                        first_error = _verify_error(leg["dest_name"], reading, leg["size"], leg["sha"])
            return first_error
        for leg in self._pending:
            outcome, error, detail = probe_slot(self.session, leg["probe"], leg["dest_name"], leg["size"], leg["sha"], leg["window_started"], leg["budget_s"], beat)
            if outcome == "match":
                lease.append_launch_outcome(REPO, self.session, "probe", True, leg["dest_name"])
                continue
            lease.append_launch_outcome(REPO, self.session, "probe", False, detail)
            return error
        return None


def window_batch(session, job, ctx, script_src, remote_script, run_id, chunk_threshold, heartbeat=None):
    """Price a fresh window's plain legs and build their
    batch face, or None when the window carries no plain
    leg the face can price. The priced set is execute's
    upload_one leg set — the runner script, the manifest
    uploads, the dispatch-staged extra uploads — under
    the exclusions the pricing cannot stand behind: a
    payload-clone leg (it never reaches upload_one), a
    sealed-byte leg (its shipped bytes are the
    register's, not the on-disk file's, so a price taken
    from the file could skip bytes that were never
    shipped), a leg over the chunk threshold (it rides
    the transfer inside upload_one), and a leg whose
    local source does not stand (execute's own
    missing-upload failure names it at its turn). An
    unpriced leg is not a gap: upload_one consults the
    face per leg, and a leg the face did not price rides
    the standing per-leg form."""
    # manifest_shape and payload_clone are imported at
    # call time, on the launch front end's own precedent:
    # this module's load surface stays the stub-foundation
    # set (foundation, run_dir, upload_plain) the unit
    # suites carry, and the pricing helpers are needed
    # only here.
    from .manifest_shape import manifest_entry_path
    from .payload_clone import parse_payload_sources

    rd = run_upload_dir(run_id)
    sealed = (ctx or {}).get("sealed_upload_bytes") or {}
    clone_names = set(parse_payload_sources(job))
    legs = {}

    def _add(slot, dest_name, src):
        try:
            size = src.stat().st_size
            if size > chunk_threshold:
                return
            sha = hashlib.sha256(src.read_bytes()).hexdigest()
        except OSError:
            return
        legs[slot] = (dest_name, size, sha)

    if script_src is not None:
        script_src = Path(script_src)
        if script_src.is_file():
            _add(remote_script, remote_script, script_src)
    for extra in job.get("uploads", []):
        src = manifest_entry_path(job, extra, venue_root=REPO)
        if src.name in clone_names or src.name in sealed or not src.is_file():
            continue
        _add(f"{rd}/{src.name}", src.name, src)
    for extra_src, extra_dest in (ctx or {}).get("extra_uploads") or []:
        extra_src = Path(extra_src)
        if extra_src.is_file():
            _add(f"{rd}/{extra_dest}", extra_dest, extra_src)
    if not legs:
        return None
    return WindowBatch(session, run_id, legs, heartbeat=heartbeat)
