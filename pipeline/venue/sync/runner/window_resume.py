#!/usr/bin/env python3
"""Launch-window resume in place: a resumed run re-enters
its own upload window and skips the legs the prior attempt
already verified there, instead of replaying every leg.

The window's identity is the run's own upload directory
(run_dir.run_upload_dir, keyed by the run id), and a
resume keeps the run id — so the bytes a stalled window
landed stand in runs/<run_id> on the session, verified at
their landing by upload_one's probe. What a re-drive
lacked was any read of that standing evidence: execute's
window re-ran every upload leg from zero, so a stall
terminal that had carried nine of ten legs converted its
re-fire into a full replay of all ten (lane 02's stall
packet, item 4 — the counts battery's re-fires replayed
every part, parts skipped: zero).

The form here: on a resumed run only, the window's first
upload leg consults this leaf once — one bounded probe
exec reads the window directory's own evidence (every
file's size and SHA-256, the verify probe's own model,
walked over the run's directory) — and each leg whose
far-side copy matches its local size and hash exactly is
skipped, its skip stamped on the record's window_resume
face and its progress stamp advanced like a landed
file's. The unverified remainder rides the standing
upload legs unchanged.

The evidence discipline is the refusal family's: one
attempt, no retries — the read is an optimization, never
a gate. An unreadable answer (a stall, a refusal, noise)
reads as no evidence and the window falls back to
today's full form with the fallback named on the record
(window_resume.evidence: "unreadable"); a window that
does not stand reads "absent" the same way. Neither face
ever fails a launch. A fresh fire never consults the
leaf at all: execute constructs the face only on a record
dispatch stamped resumed, so the ordinary path is
byte-identical.

The seed and branch windows keep their own resume forms
(the chunked transfer skips per part on its far-side
hashes; the branch drive re-pins its clone) and are not
legs of this face: the legs here are execute's upload_one
legs — the runner script, the manifest uploads, and the
dispatch-staged extra uploads. Item 2's probe-before-
upload skip is the per-file form inside upload_one; this
face is the window-level one — one evidence read for the
whole window, taken before its first leg.
"""

import hashlib
import sys
import os
import subprocess

from .foundation import REPO, colab, json_object_from_output, now
from .run_dir import run_upload_dir
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
def read_window_evidence(session: str, run_id: str, heartbeat=None) -> "dict | None":
    """Read the run's window evidence from the session:
    every file standing in the run's upload directory,
    with its size and SHA-256 — the verify probe's model
    walked over the directory instead of pointed at one
    slot. Returns {"window": bool, "files": {slot:
    {"size", "sha256"}}} where a slot is the path relative
    to the session root (runs/<run_id>/<name>, the form
    upload_one addresses), or None when the read does not
    answer — a timeout, a nonzero return, an unreadable
    response: no evidence, never an error. One attempt
    under the standing probe timeout (VENUE_RUN_PROBE_
    TIMEOUT_S): a stalled channel converts to the full
    replay form at once, never into stacked retries
    against the stall the window died on."""
    rd = run_upload_dir(run_id)
    script = REPO / "var" / f"window-probe-{run_id}.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "import hashlib, json, os\n"
        "n = os.getcwd\n"
        "BASE = '/content' if n() == '/content' else n()\n"
        f"root = os.path.join(BASE, {rd!r})\n"
        "files = {}\n"
        "if os.path.isdir(root):\n"
        "    for dirpath, _dirs, names in os.walk(root):\n"
        "        for name in names:\n"
        "            p = os.path.join(dirpath, name)\n"
        "            h = hashlib.sha256()\n"
        "            with open(p, 'rb') as fh:\n"
        "                while c := fh.read(1024 * 1024):\n"
        "                    h.update(c)\n"
        "            files[os.path.relpath(p, BASE)] = {'size': os.path.getsize(p), 'sha256': h.hexdigest()}\n"
        "print(json.dumps({'window': os.path.isdir(root), 'files': files}))\n"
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
    if not isinstance(landed, dict) or not isinstance(landed.get("files"), dict):
        return None
    return landed


def verified_slots(evidence: "dict | None", expected: dict) -> set:
    """The pure compare: expected maps a slot to its
    (size, sha256); a slot is verified when the evidence
    carries it with both faces equal — a size match with
    foreign bytes is not verified (the B3-S3b rule the
    verify probe itself stands on). No evidence verifies
    nothing."""
    out = set()
    files = (evidence or {}).get("files") or {}
    for slot, (size, sha) in expected.items():
        landed = files.get(slot)
        if isinstance(landed, dict) and landed.get("size") == size and landed.get("sha256") == sha:
            out.add(slot)
    return out


class WindowResume:
    """A resumed window's skip face, held by execute for
    the window's duration: the evidence is read lazily at
    the first leg (after the run dir's create, so the
    directory the probe walks is the one the create just
    stood up) and consulted per leg. The first consult
    stamps the record's window_resume face — the evidence
    verdict (read / absent / unreadable) and, as legs
    skip, their slots — and witness-saves it, so the
    fallback is named on the record even when the window
    goes on to die in its remainder."""

    def __init__(self, rec: dict, session: str, run_id: str, beat, log):
        self.rec = rec
        self.session = session
        self.run_id = run_id
        self.beat = beat
        self.log = log
        self._evidence = None
        self._consulted = False

    def _consult(self) -> None:
        if self._consulted:
            return
        self._consulted = True
        self._evidence = read_window_evidence(self.session, self.run_id, heartbeat=self.beat)
        if self._evidence is None:
            face = "unreadable"
        elif not self._evidence.get("window"):
            face = "absent"
        else:
            face = "read"
        self.rec["window_resume"] = {"evidence": face, "skipped": []}
        self.beat.witness_save()

    def skip_if_verified(self, slot: str, name: str, src) -> bool:
        """True when the leg may be skipped: the window's
        evidence carries the slot with the local file's
        exact size and SHA-256. A skip stamps the slot on
        the record's window_resume face and advances the
        window's progress stamp exactly as a landed file's
        stamp advances it (the file, the cumulative bytes
        unmoved — the prior attempt already counted them —
        the stamp time), witness-saved through the beat, so
        a reader of the record alone sees the window move
        past the leg. Any doubt — no evidence, no slot, a
        size or hash mismatch, an unreadable local file —
        reads False and the leg rides the standing upload
        unchanged."""
        self._consult()
        if self._evidence is None:
            return False
        landed = (self._evidence.get("files") or {}).get(slot)
        if not isinstance(landed, dict):
            return False
        try:
            if landed.get("size") != src.stat().st_size:
                return False
            if landed.get("sha256") != hashlib.sha256(src.read_bytes()).hexdigest():
                return False
        except OSError:
            return False
        self.rec["window_resume"]["skipped"].append(slot)
        self.rec["upload_progress"] = {
            "file": name,
            "bytes_moved": self.rec["transport"].get("bytes_moved", 0),
            "at": now(),
        }
        self.beat.witness_save()
        self.log(f"window resume: {name} already verified in the run's window — upload skipped")
        return True
