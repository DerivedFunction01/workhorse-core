"""The suite's /ops face is an in-process fake.

The lease foundation's writer seam performs its writes
through the scheduler /ops service, so a suite that
exercises the seam needs the endpoint's logic to exist.
The fake (tests/ops_fake.py) is that logic — the genuine
ops.perform over the platform writer — bound into the
client seam in-process: no server stands, no socket is
opened, and the writes land rooted at the session's
basetemp, exactly where the old double rooted them. The
token home mirrors production's: one token file per
caller the suite's seams present — the lease foundation's
writer seam as "venue", the funnel writer route as
"workhorse" — and authentication is the server side's own
rule (only each token's SHA-256 is held; a match
authenticates the token's own caller with its scopes).

The suite is hermetic against the operator's endpoint
environment: an inherited SCHEDULER_HOST / SCHEDULER_PORT
/ SCHED_OPS_TOKEN_DIR never steers it. The fake installs
whenever the endpoint code is beside the suite and pins
its own token home for the session (the endpoint values
are pinned to a no-service face, since nothing dials).
One honest absence stands: in a standalone venue tree
(no scheduling package beside it) there is no endpoint
code to run, nothing is pinned, and the seam's own
standalone-layout fallback is what the suite exercises,
as before.
"""

import hashlib
import importlib
import os
import secrets
import sys
from pathlib import Path

import pytest

CHECKOUT = Path(__file__).resolve().parent.parent
_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)


@pytest.fixture(autouse=True)
def _runner_env_isolation():
    """The runner's env seams (VENUE_RUNNER_VAR,
    VENUE_RUNNER_HOME) are read on every call by the code
    under test, so a test that points one at its scratch
    state with a bare os.environ assignment leaks the
    pointing into every later test in the same worker
    process — the later tests' records, evidence, and rate
    tables silently redirect to a dead scratch dir.
    Snapshot both seams around every test and restore
    them after; a test's own setting stands for its own
    duration."""
    names = ("VENUE_RUNNER_VAR", "VENUE_RUNNER_HOME")
    saved = {name: os.environ.get(name) for name in names}
    yield
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


SCHEDULING_ROOT = CHECKOUT.parent / "scheduling"
# The callers the suite's writer seams present, with the
# scopes each is registered with: the lease foundation's
# seam writes as "venue"; the funnel writer route writes
# as "workhorse" (its token in production carries the
# write-state and exec scopes).
CALLERS = {
    "venue": ["write-state"],
    "workhorse": ["write-state", "exec"],
}
_ENDPOINT_ENV = ("SCHEDULER_HOST", "SCHEDULER_PORT", "SCHED_OPS_TOKEN_DIR")


def _patch_ops_client(fake):
    """Bind the fake into every loaded client seam: the
    lease foundation's OPS_CLIENT and any loaded writer
    route instance. Returns the (module, original) pairs
    the teardown restores."""
    patched = []
    sync_root = str(CHECKOUT / "sync")
    if sync_root not in sys.path:
        sys.path.insert(0, sync_root)
    try:
        foundation = importlib.import_module("lease.core.foundation")
    except Exception:  # noqa: BLE001 - seam absent in this layout
        foundation = None
    candidates = [foundation] if foundation is not None else []
    for mod in list(sys.modules.values()):
        if mod is None or mod is foundation:
            continue
        mod_file = (getattr(mod, "__file__", None) or "").replace("\\", "/")
        if mod_file.endswith("writer_route.py") or mod_file.endswith("/lease/core/foundation.py"):
            candidates.append(mod)
    for mod in candidates:
        if hasattr(mod, "OPS_CLIENT"):
            patched.append((mod, mod.OPS_CLIENT))
            mod.OPS_CLIENT = fake
    return patched


@pytest.fixture(scope="session", autouse=True)
def ops_client_fake(tmp_path_factory):
    # No inherited-endpoint branch: the operator's
    # SCHEDULER_* environment is deliberately not read
    # here — the fake installs on the endpoint code's
    # presence alone and pins its own values below.
    if not (SCHEDULING_ROOT / "server" / "serving" / "ops.py").exists():
        yield
        return
    sys.path.insert(0, str(SCHEDULING_ROOT))
    try:
        from server.serving import ops
    except Exception:  # noqa: BLE001 - no endpoint, no fake
        yield
        return
    from ops_fake import FakeOpsClient

    basetemp = tmp_path_factory.getbasetemp()
    token_dir = basetemp / "ops-fake-tokens"
    token_dir.mkdir(parents=True, exist_ok=True)
    token_auth = {}
    for caller, scopes in CALLERS.items():
        token = secrets.token_urlsafe(24)
        token_file = token_dir / f"{caller}.token"
        token_file.write_text(token + "\n", encoding="utf-8")
        os.chmod(token_file, 0o600)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        token_auth[digest] = (caller, scopes)

    fake = FakeOpsClient(
        ops,
        {"workspace_root": str(basetemp), "capture_cap_bytes": 65536},
        token_dir,
        token_auth,
    )
    patched = _patch_ops_client(fake)

    saved = {name: os.environ.get(name) for name in _ENDPOINT_ENV}
    os.environ["SCHEDULER_HOST"] = "127.0.0.1"
    os.environ["SCHEDULER_PORT"] = "0"
    os.environ["SCHED_OPS_TOKEN_DIR"] = str(token_dir)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        for mod, original in patched:
            mod.OPS_CLIENT = original
