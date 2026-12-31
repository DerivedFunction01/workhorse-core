#!/usr/bin/env python3
"""Launch-window resume in place: a resumed run re-enters
its own upload window and skips the legs the prior attempt
already verified there, instead of replaying every leg.
The window's identity is the run's own upload directory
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
    """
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
    """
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
    """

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
        """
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
