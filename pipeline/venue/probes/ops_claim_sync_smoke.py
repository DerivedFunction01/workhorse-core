"""Smoke: the lease CLI's claim-sync verbs round trip
through a real subprocess against the /ops double —
claim, foreign refusal, state read, release. This is
the tooling-layer form of the suite specimen that
needed a live endpoint for its child processes."""

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(VENUE.parent))
sys.path.insert(0, str(VENUE / "tests" / "fixtures"))
sys.path.insert(0, str(VENUE / "probes"))
import repo_fixture  # noqa: E402
import ops_double  # noqa: E402

T0 = datetime(2026, 11, 8, 15, 0, tzinfo=timezone.utc)
SESSION = "amber-otter-42"


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def _run_lease(env, root, *args):
    r = subprocess.run(
        [sys.executable, str(root / "bin" / "venue-lease"), *args],
        capture_output=True, text=True, env=env, timeout=120,
    )
    return r.returncode, (json.loads(r.stdout) if r.stdout.strip() else {})


def main() -> int:
    scratch = Path(tempfile.mkdtemp(prefix="ops-claim-sync-smoke-"))
    server, ops_env = ops_double.stand(scratch)
    try:
        home = scratch / "home"
        (home / ".config" / "colab-cli").mkdir(parents=True)
        token = home / ".config" / "colab-cli" / "token.json"
        token.write_text('{"refresh_token": "fake-test-token"}')
        (home / ".config" / "colab-cli" / "sessions.json").write_text("{}")
        root = repo_fixture.cli_repo(scratch / "repo", scratch / "var")
        env = dict(
            os.environ,
            HOME=str(home),
            COLAB_BIN=str(VENUE / "tests" / "fixtures" / "fake_colab.py"),
            FAKE_COLAB_STATE=str(scratch / "fake"),
            VENUE_RUNNER_VAR=str(scratch / "var"),
            VENUE_LEASE_ACTOR="smoke",
            **ops_env,
        )
        env.pop("VENUE_CALLER", None)
        var = scratch / "var"
        var.mkdir(parents=True, exist_ok=True)
        (var / f"lease-{SESSION}.json").write_text(json.dumps(
            {"session": SESSION, "caller": "alpha", "shape": "cpu-highram",
             "acquired_at": iso(T0), "deadline": iso(T0 + timedelta(hours=8)), "jobs": []}))
        checks = []
        rc, out = _run_lease(env, root, "claim-sync", SESSION, "--caller", "alpha")
        checks.append(("claim", rc == 0 and out.get("action") == "sync-claimed"))
        rc, out = _run_lease(env, root, "claim-sync", SESSION, "--caller", "beta")
        checks.append(("foreign refusal", rc == 1 and out.get("action") == "sync-claim-refused-claim" and out.get("holder") == "alpha"))
        rc, out = _run_lease(env, root, "state", "--part", "records")
        entry = next((e for e in out.get("records", []) if e.get("session") == SESSION), None)
        checks.append(("state serves claim", rc == 0 and entry is not None and entry["sync_claim"]["caller"] == "alpha"))
        rc, out = _run_lease(env, root, "release-sync", SESSION, "--caller", "beta")
        checks.append(("foreign release refused", rc == 1 and out.get("action") == "sync-release-refused"))
        rc, out = _run_lease(env, root, "release-sync", SESSION, "--caller", "alpha")
        checks.append(("holder release", rc == 0 and out.get("action") == "sync-released"))
        rc, out = _run_lease(env, root, "release-sync", SESSION, "--caller", "alpha")
        checks.append(("release with no claim", rc == 0 and out.get("action") == "sync-no-claim"))
        failed = [name for name, ok in checks if not ok]
        for name, ok in checks:
            print(f"{'PASS' if ok else 'FAIL'} {name}")
        print("SMOKE " + ("FAIL: " + ", ".join(failed) if failed else "PASS"))
        return 1 if failed else 0
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    sys.exit(main())
