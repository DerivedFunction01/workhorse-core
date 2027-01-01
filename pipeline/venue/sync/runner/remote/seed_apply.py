"""Parameterized remote runner, bundle-seed apply shape
(venue-refresh Step 12 remainder).
Checked in once; every bundle seed apply rides this file
instead of a per-run generated script under var/."""

import os
import subprocess

run_dir = os.environ["VENUE_RUN_DIR"]
argv = [
    "python3",
    f"{run_dir}/apply_bundle_remote.py",
    f"{run_dir}/{os.environ['VENUE_BUNDLE_NAME']}",
    f"{run_dir}/{os.environ['VENUE_DEST']}",
    "--origin-url",
    os.environ["VENUE_ORIGIN_URL"],
]
_name = os.environ.get("VENUE_USER_NAME")
_email = os.environ.get("VENUE_USER_EMAIL")
if _name and _email:
    argv += ["--user-name", _name, "--user-email", _email]
r = subprocess.run(argv, capture_output=True, text=True)
print(r.stdout)
print(r.stderr[-500:])
