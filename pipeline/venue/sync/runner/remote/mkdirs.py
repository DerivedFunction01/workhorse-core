"""Parameterized remote runner, run-dir shape (venue-refresh Step 12).

Checked in once; every run-dir create/exists exec rides this
file instead of a per-run generated script under var/.
Parameters arrive as exec --env values: VENUE_RELS (JSON list
of directories, relative to the session root) and VENUE_MODE
("create" prints {"ok": true}; "exists" prints {"exists": bool}).
"""

import json
import os

n = os.getcwd
BASE = "/content" if n() == "/content" else n()
rels = json.loads(os.environ["VENUE_RELS"])
mode = os.environ.get("VENUE_MODE", "create")

if mode == "exists":
    print(json.dumps({"exists": all(os.path.isdir(os.path.join(BASE, rel)) for rel in rels)}))
else:
    for rel in rels:
        os.makedirs(os.path.join(BASE, rel), exist_ok=True)
    print(json.dumps({"ok": True}))
