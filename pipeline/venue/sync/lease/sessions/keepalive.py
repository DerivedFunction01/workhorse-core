import json
import sys
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ..core import foundation
from . import sessions, health
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
# The heartbeat read is deliberately short-bounded: the file
# channel can stall indefinitely, so a stall degrades the age to
# unknown (None) instead of wedging status/state reads behind it.
HEARTBEAT_READ_TIMEOUT_S = 10


def heartbeat_age(colab, repo: Path, session: str) -> float | None:
    """Seconds since the keepalive's last heartbeat, via the file channel.
    None when there is no readable heartbeat (loop never ran, log gone,
    or the download failed) — including a download that stalls past
    """
    dest = foundation.var_dir(repo) / "keepalive-tail.log"
    try:
        r = colab("download", "-s", session, "/content/keepalive.log", str(dest), timeout=HEARTBEAT_READ_TIMEOUT_S)
        if r.returncode != 0 or not dest.exists():
            return None
        lines = dest.read_text(errors="replace").strip().split("\n")
        ts = json.loads(lines[-1])["ts"]
        return max(0.0, datetime.now(timezone.utc).timestamp() - float(ts))
    except Exception:  # noqa: BLE001
        return None


def prime_session_host(colab, repo: Path, session: str) -> dict:
    """One cheap session-targeting call through the funnel, made by an
    initiating entry point right after an acquire changed the host
    (initiation-time approval plan, Step 2): the attempt itself is
    """
    try:
        age = heartbeat_age(colab, repo, session)
    except Exception:  # noqa: BLE001
        return {"primed": False}
    return {"primed": True, "heartbeat_age_s": round(age, 1) if age is not None else None}


# The keepalive launch is bounded and non-raising for the same
# reason: its upload rides the stall-prone file channel. A failed
# launch is a result ("launch-failed"), never an exception — the
KEEPALIVE_UPLOAD_TIMEOUT_S = 30
KEEPALIVE_LAUNCH_TIMEOUT_S = 90


def ensure_keepalive(colab, repo: Path, session: str) -> dict:
    """Launch the detached keepalive loop on the session (single-instance
    on the VM side; safe to call repeatedly). The loop exists because an
    idle Colab runtime is reaped — the first away lease died at ~3 h —
    """
    cfg = foundation.load_config(repo).get("keepalive", {})
    if not cfg.get("enabled"):
        return {"keepalive": "disabled"}
    try:
        colab("upload", "-s", session, str(foundation.snippet_path(repo, "lease/keepalive.py")), "/content/keepalive.py", timeout=KEEPALIVE_UPLOAD_TIMEOUT_S)
    except Exception:  # noqa: BLE001
        return {"keepalive": "launch-failed", "stage": "upload"}
    launcher = foundation.var_dir(repo) / "launch-keepalive.py"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    max_cycles = env.get("KEEPALIVE_MAX_CYCLES", "0")
    interval = env.get("KEEPALIVE_INTERVAL_SECONDS", str(cfg.get("interval_seconds", 60)))
    foundation.staged_write(launcher, (
        "import os, subprocess\n"
        "env = dict(os.environ)\n"
        f"env.update({{'COLAB_RELEASE_TAG': 'keepalive', 'KEEPALIVE_MAX_CYCLES': '{max_cycles}', 'KEEPALIVE_INTERVAL_SECONDS': '{interval}'}})\n"
        "subprocess.Popen(['nohup', 'python3', 'keepalive.py'], stdout=open('keepalive.out', 'w'), stderr=subprocess.STDOUT, start_new_session=True, env=env)\n"
        "print('keepalive launched')\n"
    ).encode())
    try:
        r = colab("exec", "-s", session, "--timeout", "120", "-f", str(launcher), timeout=KEEPALIVE_LAUNCH_TIMEOUT_S)
    except Exception:  # noqa: BLE001
        return {"keepalive": "launch-failed", "stage": "launch"}
    return {"keepalive": "launched" if r.returncode == 0 else "launch-failed", "stdout_tail": r.stdout.strip()[-120:]}


# --- the held-session hold: bounded exec-probe form ---
# Survival is kernel activity, not a control-plane read:
# a heartbeat file read does not reset idle reclamation,
# an exec does (the reaper's kernel pulse is the pattern
# of record). The hold below is the only kept-session
# survival form: real exec probes on a 240 s interval
# with 30 s jitter, a 25-minute active hold, a 5-minute
# no-probe grace, a 30-minute hard cap, and an automated
# safety-stop on cap or grace expiry. heartbeat_age above
# survives as a reporting read only (state faces); no
# survival decision reads it.
HOLD_PROBE_INTERVAL_S = 240
HOLD_PROBE_JITTER_S = 30
HOLD_ACTIVE_S = 25 * 60
HOLD_GRACE_S = 5 * 60
HOLD_CAP_S = 30 * 60


def exec_fresh(colab, repo: Path, session: str) -> tuple[bool, str]:
    """Exec-class freshness: one kernel pulse; the session
    reads fresh exactly when its kernel answers (ok) or is
    positively busy executing (busy). This replaces the
    heartbeat-read freshness on every survival path."""
    result = kernel_pulse(colab, repo, session)
    return (result in ("ok", "busy"), result)


def hold_session(colab, repo: Path, session: str, *, clock=None,
                 sleep=None, rng=None, probe=None) -> dict:
    """Hold one session inside the bounded exec-probe form
    and stop on the bound: probes ride kernel_pulse (an
    exec, never a read) every HOLD_PROBE_INTERVAL_S plus
    uniform jitter; the hold ends "cap" at HOLD_CAP_S,
    "grace-expired" when no probe has succeeded for
    HOLD_GRACE_S, and "active-done" when the active hold
    completes with the final probe inside grace. The
    safety-stop is automated: this function returns, and
    no probe is issued past the cap."""
    import random
    import time as _time

    clock = clock or _time.monotonic
    sleep = sleep or _time.sleep
    rng = rng or random
    probe = probe or (lambda: kernel_pulse(colab, repo, session))
    start = clock()
    last_ok = None
    probes = 0
    while True:
        elapsed = clock() - start
        if elapsed >= HOLD_CAP_S:
            return {"session": session, "held_s": round(elapsed, 1),
                    "probes": probes, "stopped": "cap"}
        if last_ok is not None and elapsed - last_ok > HOLD_GRACE_S:
            return {"session": session, "held_s": round(elapsed, 1),
                    "probes": probes, "stopped": "grace-expired"}
        if last_ok is None and elapsed > HOLD_GRACE_S:
            return {"session": session, "held_s": round(elapsed, 1),
                    "probes": probes, "stopped": "grace-expired"}
        result = probe()
        probes += 1
        if result in ("ok", "busy"):
            last_ok = clock() - start
            if last_ok >= HOLD_ACTIVE_S:
                return {"session": session, "held_s": round(last_ok, 1),
                        "probes": probes, "stopped": "active-done"}
        sleep(HOLD_PROBE_INTERVAL_S + rng.uniform(0, HOLD_PROBE_JITTER_S))


def kernel_pulse(colab, repo: Path, session: str) -> str:
    """One trivial execution in the session's kernel. The detached
    keepalive loop cannot produce kernel activity, and lease #2 died at
    ~6 h with the loop beating perfectly — so the reaper pulses the
    """
    pulse = foundation.var_dir(repo) / "lease-pulse.py"
    pulse.parent.mkdir(parents=True, exist_ok=True)
    foundation.staged_write(pulse, "__lease_pulse__ = 'ok'\nprint('lease pulse')\n".encode())
    try:
        r = colab("exec", "-s", session, "--timeout", "60", "-f", str(pulse), timeout=90)
        return "ok" if r.returncode == 0 else "failed"
    except subprocess.TimeoutExpired:
        return "busy"
    except Exception:  # noqa: BLE001
        return "failed"


# The bind probe's bounds: one exec, tight against the launch
# channel's own timeouts (120 s remote / 300 s client at the
# run-dir stage) — a channel that cannot answer an inert
BIND_PROBE_REMOTE_TIMEOUT_S = 20
BIND_PROBE_TIMEOUT_S = 30


# A transport reset aborts one HTTP attempt, not the
# channel: the CLI's connection to the session endpoint
# can be reset mid-request by the tunnel or the front
BIND_PROBE_RESET_SIGNATURES = (
    "ConnectionResetError",
    "Connection reset",
    "Connection aborted",
    "RemoteDisconnected",
    "Remote end closed connection",
)


def _bind_probe_attempt(colab, probe: Path, session: str) -> tuple[str, str]:
    try:
        r = colab("exec", "-s", session, "--timeout", str(BIND_PROBE_REMOTE_TIMEOUT_S), "-f", str(probe), timeout=BIND_PROBE_TIMEOUT_S)
        result = "ok" if r.returncode == 0 else "failed"
        detail = "" if r.returncode == 0 else (r.stderr or r.stdout or "").strip()[-200:]
    except subprocess.TimeoutExpired:
        result, detail = "busy", "probe exec timed out locally; kernel executing"
    except Exception as exc:  # noqa: BLE001
        result, detail = "failed", f"{type(exc).__name__}: {exc}"[:200]
    return result, detail


def bind_probe(colab, repo: Path, session: str) -> dict:
    """Prove a session's kernel channel answers before a launch
    binds to it (adoption-liveness cure): the
    session list reads a renewed lease alive while its
    """
    probe = foundation.var_dir(repo) / "bind-probe.py"
    probe.parent.mkdir(parents=True, exist_ok=True)
    foundation.staged_write(probe, "__bind_probe__ = 'ok'\nprint('bind probe')\n".encode())
    result, detail = _bind_probe_attempt(colab, probe, session)
    if result == "failed" and any(sig in detail for sig in BIND_PROBE_RESET_SIGNATURES):
        result, detail = _bind_probe_attempt(colab, probe, session)
        if result == "ok":
            detail = "ok after one reset retry"
    live = result in ("ok", "busy")
    health.append_launch_outcome(repo, session, "bind", live, f"{result}: {detail}" if detail else result)
    return {"live": live, "result": result, "detail": detail}


def _capture_session_host(repo: Path, rec: dict, origin: str, spool_on_first: bool) -> bool:
    """Record the session's current tunnel host on the lease record
    (initiation-time approval plan). A host is born at exactly
    three moments — a fresh
    """
    host = sessions.session_host(rec.get("session") or "")
    if not host:
        return False
    previous = rec.get("host")
    if previous == host:
        return False
    rec["host"] = host
    if previous is not None or spool_on_first:
        event = {"kind": "approval-needed", "shape": rec.get("shape"), "session": rec.get("session"), "host": host, "previous_host": previous, "origin": origin}
        if rec.get("caller"):
            # The approval announcement names whose work the host
            # serves (caller-attribution plan) — present only when
            # the record carries a caller, so unattributed births
            event["caller"] = rec["caller"]
        foundation.append_reaper_event(repo, event)
    return True
