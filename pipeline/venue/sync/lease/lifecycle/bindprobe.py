"""The bind gate's probe seam (venue unification, W5
item 5): the verdict the lifecycle's adoption gate
consults, and the pinned candidate's refusal form.
The probe is the Colab adapter's (sync/runner/
"""

import importlib
import sys
import types

from ..core import foundation
from ..sessions import keepalive, sessions

_COLAB_ADAPTER_MODULE = False  # False = untried, None = unavailable in this process


def _colab_adapter_module():
    """The runner package's colab_adapter module, when it
    rides in this process (the venue-run entries load it;
    the lease-only entries never do)."""
    global _COLAB_ADAPTER_MODULE
    if _COLAB_ADAPTER_MODULE is False:
        _COLAB_ADAPTER_MODULE = sys.modules.get("runner.colab_adapter")
        if _COLAB_ADAPTER_MODULE is None and sys.modules.get("runner") is not None:
            try:
                _COLAB_ADAPTER_MODULE = importlib.import_module("runner.colab_adapter")
            except Exception:  # noqa: BLE001 — the gate keeps its own probe
                _COLAB_ADAPTER_MODULE = None
    return _COLAB_ADAPTER_MODULE


def bind_probe(colab, repo, session) -> dict:
    """One bind verdict for the gate, in the lease's own
    {live, result, detail} wire."""
    module = _colab_adapter_module()
    if module is not None:
        try:
            pkg = types.SimpleNamespace(
                bind_probe=keepalive.bind_probe,
                live_sessions=sessions.live_sessions,
                absent_since=foundation.absent_since,
                ABSENT_CONFIRM_S=foundation.absent_confirm_s(),
                foundation=foundation)
            verdict = module.ColabAdapter(colab_fn=colab, repo=repo, lease_pkg=pkg).probe(session)
            return verdict.as_dict() if hasattr(verdict, "as_dict") else dict(verdict)
        except Exception:  # noqa: BLE001 — fall back to the lease's own probe
            pass
    return keepalive.bind_probe(colab, repo, session)


def pin_refusal(prefer_session, session, probe, cand) -> dict:
    """The pinned candidate's bind refusal: a route-blocked
    verdict names its episode (pin-route-blocked — the
    caller waits on the approval rather than re-pinning
    """
    if probe.get("result") == "route-blocked":
        return {
            "action": "pin-unavailable",
            "session": prefer_session,
            "reason": f"pin-route-blocked: {session} cannot bind — {probe.get('detail') or 'the route to the session is blocked'}",
            "probe": probe,
            "record": cand,
        }
    return {
        "action": "pin-unavailable",
        "session": prefer_session,
        "reason": f"pin-lineage-unhealthy: {session} failed the bind probe ({probe['result']})",
        "probe": probe,
        "record": cand,
    }
