"""Parameterized remote runner, upload-verify shape (Step 12).

Checked in once; every upload verify probe rides this file
instead of a per-run generated script under var/. Parameters
arrive as exec --env values: VENUE_SLOTS (JSON list of slot
paths, relative to the session root when not absolute).
Prints {slot: {"size": int|null, "sha256": str|null}}.
"""

import hashlib
import json
import os

n = os.getcwd
BASE = "/content" if n() == "/content" else n()
slots = json.loads(os.environ["VENUE_SLOTS"])

out = {}
for p in slots:
    path = p if os.path.isabs(p) else os.path.join(BASE, p)
    if os.path.exists(path):
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            while c := fh.read(1024 * 1024):
                h.update(c)
        out[p] = {"size": os.path.getsize(path), "sha256": h.hexdigest()}
    else:
        out[p] = {"size": None, "sha256": None}
print(json.dumps(out))
