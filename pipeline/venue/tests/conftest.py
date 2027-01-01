"""The suite's /ops face is an in-process fake.
The lease foundation's writer seam performs its writes
through the scheduler /ops service, so a suite that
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
    """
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
CALLERS = {
    "venue": ["write-state"],
    "workhorse": ["write-state", "exec"],
}
_ENDPOINT_ENV = ("SCHEDULER_HOST", "SCHEDULER_PORT", "SCHED_OPS_TOKEN_DIR")


def _patch_ops_client(fake):
    """Bind the fake into every loaded client seam: the
    lease foundation's OPS_CLIENT and any loaded writer
    """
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
    # The serving form rides alongside: a subprocess the
    # suite spawns cannot be reached by the in-process
    # swap, so the fake also serves the wire protocol on
    # a loopback port, and harnesses that drive
    # subprocesses plant its coordinates (exported under
    # their own names, never the endpoint names, so the
    # fail-closed endpoint below still governs every
    # in-process real-client use).
    from ops_fake import OpsFakeServer

    server = OpsFakeServer(
        ops,
        {"workspace_root": str(basetemp), "capture_cap_bytes": 65536},
        token_dir,
        token_auth,
    ).start()
    fake_env = ("VENUE_OPS_FAKE_PORT", "VENUE_OPS_FAKE_TOKEN_DIR")
    saved_fake = {name: os.environ.get(name) for name in fake_env}
    os.environ["VENUE_OPS_FAKE_PORT"] = str(server.port)
    os.environ["VENUE_OPS_FAKE_TOKEN_DIR"] = str(token_dir)

    saved = {name: os.environ.get(name) for name in _ENDPOINT_ENV}
    os.environ["SCHEDULER_HOST"] = "127.0.0.1"
    os.environ["SCHEDULER_PORT"] = "0"
    os.environ["SCHED_OPS_TOKEN_DIR"] = str(token_dir)
    try:
        yield
    finally:
        server.stop()
        for name, value in saved_fake.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        for mod, original in patched:
            mod.OPS_CLIENT = original
