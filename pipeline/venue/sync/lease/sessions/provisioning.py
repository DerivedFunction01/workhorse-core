"""Session provisioning: the Chromium OS-library ensure.
A fresh Colab image carries no Chromium runtime libraries, so
every Playwright e2e leg on a new session fails at launch with
a missing shared library until someone provisions the session
"""

import importlib.util as _ilu
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..core import foundation

# The paths spine (paths.py at the package root) owns
# the root derivation; bound by path — the bootstrap form.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent.parent.parent / "paths.py"
)
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

_tunables_spec = _ilu.spec_from_file_location(
    "pipeline_venue_tunables", Path(__file__).resolve().parent.parent.parent.parent / "tunables.py")
tunables = _ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

# A failed attempt (or one whose verdict never landed) may be
# retried once this long has passed since the attempt stamp.
REMOTE_VERDICT = "/content/provision-verdict.json"


def pre_claim_plant_refusal(local_path) -> "str | None":
    """The pre-claim plant verdict (venue-refresh Step 2):
    an unhealthy git-identity plant at the source checkout
    refuses before claim, naming its state — never as a"""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "venue_git_identity", _paths.GIT_IDENTITY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    health = mod.plant_health(local_path)
    if health["healthy"]:
        return None
    return (
        f"plant health: the git identity plant at {local_path} stands "
        f"{health['state']} — the claim refuses until the plant is healthy "
        "(a complete repo-local user.name + user.email pair at the checkout)"
    )


def _enabled(repo: Path) -> bool:
    """Provisioning is on unless the lease config's
    provisioning block explicitly disables it — the seam a
    fixture or an operator uses to keep the ensure (and its
    """
    block = foundation.load_config(repo).get("provisioning")
    return not (isinstance(block, dict) and block.get("enabled") is False)


def _stamp_path(repo: Path, session: str) -> Path:
    return foundation.var_dir(repo) / f"provision-{session}.json"


def read_stamp(repo: Path, session: str) -> dict:
    """The session's provisioning stamp, {} when none exists."""
    try:
        return json.loads(_stamp_path(repo, session).read_text())
    except (OSError, ValueError):
        return {}


def _write_stamp(repo: Path, session: str, stamp: dict) -> None:
    foundation.staged_write(_stamp_path(repo, session), json.dumps(stamp).encode())


DENYLIST_REMOTE_DIR = "/content/pipeline/platform/state"
DENYLIST_NAMES = ("denylist.txt", "denylist.repo.txt")


def _denylist_sources(repo: Path) -> list:
    """The provisioned lists as they stand runner-side: the
    env-named platform file (STARTER_DENYLIST_FILE) or the
    repo's platform state file, plus the repo layer beside it.
    """
    import os

    state_dir = Path(repo) / "pipeline" / "platform" / "state"
    named = foundation.env.get("STARTER_DENYLIST_FILE")
    platform = Path(named) if named else state_dir / DENYLIST_NAMES[0]
    return [platform, state_dir / DENYLIST_NAMES[1]]


def ensure_denylist_plant(colab, repo: Path, session: str) -> dict:
    """Plant the provisioned denylists at a fresh session's
    root state, where the results-push leg reads them: a
    generation minted without the plant refuses every bound"""
    stamp = read_stamp(repo, session)
    if stamp.get("denylist") == "planted":
        return {"denylist": "planted"}
    sources = [p for p in _denylist_sources(repo) if p.is_file()]
    if not sources:
        return {"denylist": "unprovisioned"}
    now_ts = datetime.now(timezone.utc).timestamp()
    attempted = foundation.epoch(stamp.get("denylist_attempted_at"))
    if attempted is not None and now_ts - attempted < tunables.value("provision_retry_after_s"):
        return {"denylist": "pending"}
    stamp = {**stamp, "denylist_attempted_at": datetime.now(timezone.utc).isoformat()}
    _write_stamp(repo, session, stamp)
    launcher = foundation.var_dir(repo) / "plant-denylist.py"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    foundation.staged_write(launcher, (
        "import os\n"
        f"os.makedirs({DENYLIST_REMOTE_DIR!r}, exist_ok=True)\n"
        "print('state dir ready')\n"
    ).encode())
    try:
        r = colab("exec", "-s", session, "--timeout", "60", "-f", str(launcher), timeout=tunables.value("provision_launch_timeout_s"))
        if r.returncode != 0:
            return {"denylist": "launch-failed", "stage": "mkdir"}
        for source in sources:
            r = colab("upload", "-s", session, str(source), f"{DENYLIST_REMOTE_DIR}/{source.name}", timeout=tunables.value("provision_upload_timeout_s"))
            if r.returncode != 0:
                return {"denylist": "launch-failed", "stage": "upload"}
    except Exception:  # noqa: BLE001
        return {"denylist": "launch-failed", "stage": "upload"}
    _write_stamp(repo, session, {**stamp, "denylist": "planted"})
    return {"denylist": "planted"}


def _ensure_chromium(colab, repo: Path, session: str) -> dict:
    """Launch the provisioning payload if this session needs it.
    Returns a small status dict for the acquire result:
    {"provisioning": "ok"} when a verdict already reads ok or
    """
    if not _enabled(repo):
        return {"provisioning": "disabled"}
    stamp = read_stamp(repo, session)
    if stamp.get("chromium") in ("ok", "installed"):
        return {"provisioning": stamp["chromium"]}
    now_ts = datetime.now(timezone.utc).timestamp()
    attempted = foundation.epoch(stamp.get("attempted_at"))
    if attempted is not None and now_ts - attempted < tunables.value("provision_retry_after_s"):
        return {"provisioning": "pending"}
    try:
        colab("upload", "-s", session, str(foundation.snippet_path(repo, "lease/session_provision.py")), "/content/session_provision.py", timeout=tunables.value("provision_upload_timeout_s"))
    except Exception:  # noqa: BLE001
        return {"provisioning": "launch-failed", "stage": "upload"}
    launcher = foundation.var_dir(repo) / "launch-provision.py"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    foundation.staged_write(launcher, (
        "import subprocess\n"
        "subprocess.Popen(['nohup', 'python3', 'session_provision.py', '--out', 'provision-verdict.json'], stdout=open('provision.out', 'w'), stderr=subprocess.STDOUT, start_new_session=True)\n"
        "print('provisioning launched')\n"
    ).encode())
    _write_stamp(repo, session, {"attempted_at": datetime.now(timezone.utc).isoformat(), "state": "launched"})
    try:
        r = colab("exec", "-s", session, "--timeout", "120", "-f", str(launcher), timeout=tunables.value("provision_launch_timeout_s"))
    except Exception:  # noqa: BLE001
        return {"provisioning": "launch-failed", "stage": "launch"}
    if r.returncode != 0:
        return {"provisioning": "launch-failed", "stage": "launch"}
    return {"provisioning": "launched"}


def ensure_provisioning(colab, repo: Path, session: str) -> dict:
    """The acquire/adopt provisioning ensure: the Chromium
    libraries and the session-root denylist plant, each
    stamped once per generation on the session's stamp.
    """
    if not _enabled(repo):
        return {"provisioning": "disabled"}
    out = _ensure_chromium(colab, repo, session)
    out.update(ensure_denylist_plant(colab, repo, session))
    return out


def reconcile_provisioning(colab, repo: Path, session: str) -> dict:
    """Fold a landed verdict into the session's stamp.
    Called from read paths (the served state composes it): one
    bounded download when an attempt is outstanding and no
    """
    stamp = read_stamp(repo, session)
    if not stamp or stamp.get("chromium") in ("ok", "installed"):
        return stamp
    dest = foundation.var_dir(repo) / f"provision-verdict-{session}.json"
    try:
        r = colab("download", "-s", session, REMOTE_VERDICT, str(dest), timeout=tunables.value("provision_verdict_read_timeout_s"))
        if r.returncode != 0 or not dest.exists():
            return stamp
        verdict = json.loads(dest.read_text())
    except Exception:  # noqa: BLE001
        return stamp
    stamp = {**stamp, **verdict, "state": "verdict"}
    _write_stamp(repo, session, stamp)
    return stamp
