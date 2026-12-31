#!/usr/bin/env python3
"""The launch window's batched verify (stall packet
item 3): one probe exec per window prices every plain
leg, instead of one probe exec per leg per phase.
The fork, decided on the tree's evidence: the plain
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
    """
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
    """
    return isinstance(reading, dict) and reading.get("size") == size and reading.get("sha256") == sha


def _verify_error(dest_name, reading, size, sha) -> str:
    """The standing verify faces for a reading that
    differs — probe_slot's mismatch strings exactly, so
    a batched verdict and a per-leg verdict read
    """
    landed_size = reading.get("size") if isinstance(reading, dict) else None
    if landed_size != size:
        return f"upload verify: {dest_name} landed at {landed_size} bytes, expected {size}"
    return f"upload verify: {dest_name} landed with sha256 {reading.get('sha256')}, expected {sha} — the slot holds foreign bytes"


class WindowBatch:
    """A fresh window's batched-verify face, held by
    execute for the window's duration and consulted by
    upload_one per plain leg: the pre read is lazy at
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
        """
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
        """
        self._pending.append(
            {"slot": slot, "probe": probe, "dest_name": dest_name, "size": size,
             "sha": sha, "window_started": window_started, "budget_s": budget_s})

    def finish(self, heartbeat=None):
        """Settle every deferred leg's verify and return
        the first failure's standing error string, or
        None. With a post reading: each leg journals its
        """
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
    """
    # manifest_shape and payload_clone are imported at
    # call time, on the launch front end's own precedent:
    # this module's load surface stays the stub-foundation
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
