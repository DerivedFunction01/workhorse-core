"""The Colab session lifecycle carrier (venue-refresh Step 16).
Session lifecycle — acquire-or-adopt, extend, stop, session
census — rides the official google-colab-cli and its own
session state: the census reads the CLI's state file"""

import json
from pathlib import Path

import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def cli_state_path() -> Path:
    """The CLI's own session-state file (sync/cli.py's
    SESSIONS home): the one census source."""
    return Path.home() / ".config" / "colab-cli" / "sessions.json"


def census(state_path: Path | None = None) -> dict | None:
    """The CLI's session state as a name -> entry map, or
    None when the state is unreadable: missing, empty,
    unparseable, or not a map. None is unknown, never"""
    path = state_path if state_path is not None else cli_state_path()
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if not data.strip():
        return None
    try:
        parsed = json.loads(data)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def census_names(state_path: Path | None = None) -> list[str] | None:
    state = census(state_path)
    return sorted(state) if state is not None else None


def acquire_or_adopt(colab, session: str, shape_args=(), timeout: int | None = None,
                     adopt: bool = True, state_path: Path | None = None) -> dict:
    """Adopt the named session when the CLI's census
    carries it, else create it with `colab new` under the
    given shape args. An unreadable census refuses both:"""
    if timeout is None:
        timeout = tunables.value("cli_create_timeout_s")
    names = census_names(state_path)
    if names is None:
        return {"action": "census-unknown", "session": session}
    if adopt and session in names:
        return {"action": "adopted", "session": session, "carrier": "google-colab-cli"}
    try:
        r = colab(*(["new", "-s", session] + list(shape_args)), timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - the carrier face, never a raise
        return {"action": "create-failed", "session": session, "error": f"{type(exc).__name__}: {exc}"[:300]}
    if r.returncode != 0 and "already" not in (r.stdout + r.stderr):
        return {"action": "create-failed", "session": session,
                "error": (r.stderr or r.stdout).strip()[-300:]}
    return {"action": "created", "session": session, "carrier": "google-colab-cli"}


def extend_session(colab, session: str, state_path: Path | None = None) -> dict:
    """The CLI form of extension: presence on the CLI's
    census, verified at the call. The CLI has no TTL verb;
    the deadline the extension moves is the lease record's"""
    names = census_names(state_path)
    if names is None:
        return {"action": "extend-unknown", "session": session}
    if session not in names:
        return {"action": "extend-absent", "session": session}
    return {"action": "extended", "session": session, "carrier": "google-colab-cli"}


def stop_session(colab, session: str, timeout: int | None = None) -> dict:
    """Stop one session through the CLI verb, with the
    funnel's explicit timeout. Never raises."""
    if timeout is None:
        timeout = tunables.value("cli_stop_timeout_s")
    try:
        r = colab("stop", "-s", session, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return {"action": "stop-failed", "session": session, "error": f"{type(exc).__name__}: {exc}"[:300]}
    if r.returncode != 0:
        return {"action": "stop-failed", "session": session,
                "error": (r.stderr or r.stdout).strip()[-300:]}
    return {"action": "stopped", "session": session, "carrier": "google-colab-cli"}
