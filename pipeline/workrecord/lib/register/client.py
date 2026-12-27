"""Work-register endpoint client (work-register plan
§4 S2).

The lane CLI and the scheduler-side consumers (the
gap-overview register source, the hourly roll-up) talk
to the register only through here: urllib over the
workbench endpoint, on the attention client's form.
The caller is attributed like the ops tokens: the
REGISTER_CALLER env names it, a caller the CLI passes
explicitly wins over the env, and an unattributed
write is refused here before it is sent — the audit
events carry the actor the caller claimed.
"""
import json
import sys
import os
import urllib.error
import urllib.request
import importlib.util as _env_importlib
_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_workrecord_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

DEFAULT_URL = "http://127.0.0.1:8902"
OPENER = urllib.request.build_opener()


class ClientError(Exception):
    def __init__(self, status, problem):
        self.status = status
        self.problem = problem
        super().__init__(
            f"register endpoint {status}: "
            f"{problem.get('error') or problem}")


def base_url() -> str:
    return env.get("REGISTER_URL", DEFAULT_URL).rstrip("/")


def caller_name(explicit: str | None = None) -> str:
    name = (explicit or "").strip() or \
        env.get("REGISTER_CALLER", "").strip()
    if not name:
        raise ClientError(0, {"error":
                              "unattributed call refused: pass a caller "
                              "or set REGISTER_CALLER"})
    return name


def request(method: str, path: str, payload: dict | None = None,
            *, caller: str | None = None) -> dict:
    if payload is not None and method in ("POST",):
        payload = {**payload, "actor": caller_name(caller)}
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(base_url() + path, data=data,
                                 method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with OPENER.open(req, timeout=10) as res:
            raw = res.read()
    except urllib.error.HTTPError as err:
        try:
            problem = json.loads(err.read())
        except ValueError:
            problem = {"error": err.reason}
        raise ClientError(err.code, problem) from err
    return json.loads(raw) if raw else {}


def list_programmes() -> dict:
    return request("GET", "/api/v1/register/programmes")


def ensure_programme(slug: str, *, caller=None) -> dict:
    return request("POST", "/api/v1/register/programmes",
                   {"slug": slug}, caller=caller)


def list_items(programme: str | None = None,
               state: str | None = None) -> dict:
    query = []
    if programme:
        query.append(f"programme={programme}")
    if state:
        query.append(f"state={state}")
    suffix = ("?" + "&".join(query)) if query else ""
    return request("GET", f"/api/v1/register/items{suffix}")


def get_item(item_id: str) -> dict:
    return request("GET", f"/api/v1/register/items/{item_id}")


def create_item(payload: dict, *, caller=None) -> dict:
    return request("POST", "/api/v1/register/items", payload,
                   caller=caller)


def claim(item_id: str, lane: str, checkpoint_due: str | None = None,
          *, caller=None) -> dict:
    return request("POST", f"/api/v1/register/items/{item_id}/claim",
                   {"lane": lane, "checkpoint_due": checkpoint_due},
                   caller=caller)


def checkpoint(item_id: str, checkpoint_due: str | None = None,
               note: str | None = None, *, caller=None) -> dict:
    return request(
        "POST", f"/api/v1/register/items/{item_id}/checkpoint",
        {"checkpoint_due": checkpoint_due, "note": note}, caller=caller)


def transition(item_id: str, to: str, citation: str | None = None,
               evidence_ref: str | None = None, *, caller=None) -> dict:
    return request(
        "POST", f"/api/v1/register/items/{item_id}/transition",
        {"to": to, "citation": citation, "evidence_ref": evidence_ref},
        caller=caller)


def close(item_id: str, evidence_ref: str | None = None,
          *, caller=None) -> dict:
    return transition(item_id, "done", evidence_ref=evidence_ref,
                      caller=caller)
