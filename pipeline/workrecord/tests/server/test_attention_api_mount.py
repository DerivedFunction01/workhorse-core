"""Mount-shell tests: the folded attention routes on the wire. test_attention_api proves the payload forms in-process through attention_api's own _jsonable normalization; this suite proves the mounted form: the routes registered by attention_api.mount on the platform serving core, answered through the workbench shell's own reply seam (server/serving.build_mount's reply/body pair, rebuilt here in its exact form, since build_mount itself takes the single-instance lock and starts the watchdog and cannot run in a test process).
The specimen is the cutover defect: a live action_rules catalog row carries an `at` stamp; build_registries passes catalog rows through raw and assemble_state's decode restores the stamp as a datetime, so the payload is sound in-process but the shell's plain-JSON serializer throws on it, and GET /api/v1/registries answered 500 on the wire while every in-process parity check passed. The fixture carries that row (a proposal action rule with an `at`), the specimen check pins that the unnormalized payload really carries the datetime, and the mounted checks dispatch through Router/Mount dispatch, so the reply serialization itself is under test.
The routes' clock is pinned at the parity instant through the module's own _now seam, so the mounted registries body diffs exact against the :8797 form. The proof runs in a fresh interpreter (the test_attention_api form): the server package reads its config at import. Offline, isolated, temp-dir only.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WORKRECORD_ROOT = Path(__file__).resolve().parents[2]

DRIVER = r'''
import copy
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

base = Path(sys.argv[1])
root = Path(sys.argv[2])
sys.path.insert(0, str(root))
sys.path.insert(0, str(root.parent))

NOW = datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc)
EVIDENCE_AT = "2026-11-30T16:00:00+00:00"
SPECIMEN_AT = datetime(2026, 11, 13, 5, 6, 45,
                       tzinfo=timezone.utc)
SPECIMEN_RULE = {
    "id": "tap-mount-specimen",
    "match": {"handle": "@attention", "kind": "push_needed"},
    "verb": "push", "mode": "shadow",
    "created_from": "proposal", "at": SPECIMEN_AT}
FRESHNESS_OK = {
    "verdict": "current", "binding_state": "live-seat",
    "bound_chat": "chat-alpha", "seat_chat": "chat-alpha",
    "last_evidence": {"kind": "posting", "at": EVIDENCE_AT,
                      "ref": "@alpha:t:1"},
    "declaration_age_days": 3, "cause": None,
}
DIGEST_PAYLOAD = {
    "contract": "api/1",
    "generated_at": "2026-11-30T16:59:00+00:00",
    "window": {"next_at": "2026-11-30T17:30:00+00:00",
               "times": ["07:30", "12:30", "17:30"],
               "tz": None,
               "enabled_times": ["07:30", "12:30", "17:30"]},
    "include": {"decisions": True, "waiting": True, "fyi": True},
    "sections": [], "expired": [], "programmes": [],
    "stalls": [], "staffing": {}, "topics": [],
    "parked_plans": [],
}

result = {}


def check(name, fn):
    try:
        result[name] = {"ok": bool(fn())}
    except Exception as exc:
        result[name] = {"ok": False,
                        "detail": f"{type(exc).__name__}: {exc}"}


# The fixture state, in production shapes (the
# test_attention_api fixture), plus the specimen: a
# proposal action rule carrying its `at` stamp, the
# live row form that reached the wire at cutover.
from attention.infra import attstore
from attention.services.writes import freshness, ingest, writes

state = attstore.empty_state()
writes.register_handler(state, {
    "handle": "@alpha", "label": "Alpha",
    "thread_id": "chat-alpha"})
writes.register_handler(state, {
    "handle": "@beta", "label": "Beta",
    "thread_id": "chat-beta"})
ingest.upsert_item(state, {
    "handle": "@alpha", "source_ref": "t:1",
    "kind": "defect", "title": "Broken thing",
    "status_code": "WORKING"}, NOW)
ingest.upsert_item(state, {
    "handle": "@beta", "source_ref": "t:2",
    "kind": "followup", "title": "Follow up later",
    "status_code": None}, NOW)
freshness.record_freshness(state, "@alpha", FRESHNESS_OK, NOW)
state["handler_status"]["@alpha"] = {
    "at": NOW, "posted_by": "test", "provenance": "offer",
    "status_code": "WORKING", "summary": "On it",
    "done": [], "refs": []}
state["digest_assembly"] = {
    "fingerprint": "fx-1", "assembled_at": NOW,
    "push_facts": {}, "payload": copy.deepcopy(DIGEST_PAYLOAD)}
state["action_rules"].append(copy.deepcopy(SPECIMEN_RULE))

base.mkdir(parents=True, exist_ok=True)
source = base / "attention-state.json"
source.write_text(json.dumps(state, cls=attstore._Encoder),
                  encoding="utf-8")
legacy_state = attstore.AttentionStateStore(source).load_state()

# The fixture config installed before the server
# package imports, then the B1 migration into the
# store the mounted routes serve (attention_api's
# ATTN_DB under the fixture state dir).
state_dir = base / "state"
state_dir.mkdir(parents=True, exist_ok=True)
cfg = {"workspace_root": str(base), "sweep_roots": [str(base)],
       "state_dir": str(state_dir)}
cfg_path = state_dir / "config.json"
cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
os.environ["WB_VIEWER_CONFIG"] = str(cfg_path)

from lib.attention import migrate as mig
from server import attention_api as api
from server import serving as shell
from server.common import MAX_BODY, ApiError

db = api.ATTN_DB
mig.migrate(source, db)

# The routes serve the current instant by default; pin
# the module's clock seam at the parity instant so the
# mounted bodies diff exact against the :8797 forms.
api._now = lambda now: NOW

# The shell, in build_mount's exact reply/body form,
# on the platform serving core build_mount binds.
core = shell.serving
mount = None


def not_found(request):
    err = ApiError(
        404, f"no route: {'/' + '/'.join(request.parts)}")
    return mount.json_reply(
        err.status, err.payload,
        content_type="application/json; charset=utf-8")


def error_mapper(exc):
    if isinstance(exc, ApiError):
        return mount.json_reply(
            exc.status, exc.payload,
            content_type="application/json; charset=utf-8")
    return None


mount = core.Mount("workbench", core.Router(),
                   dumps=shell._dumps,
                   error_mapper=error_mapper,
                   not_found=not_found)


def reply(status, payload):
    return mount.json_reply(
        status, payload,
        content_type="application/json; charset=utf-8")


def body(request) -> dict:
    if len(request.body) > MAX_BODY:
        raise ApiError(413, "body too large")
    if not request.body:
        return {}
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        raise ApiError(400, "body must be JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


api.mount(mount.router, reply=reply, body=body)


def call(method, path, payload=None):
    raw = (b"" if payload is None
           else json.dumps(payload).encode("utf-8"))
    resp = mount.dispatch(core.Request(method, path, {}, raw))
    return resp.status, json.loads(resp.body.decode("utf-8"))


def served(payload):
    """The :8797 shell's normalization: _jsonable, then
    the JSON round trip the wire applies."""
    return json.loads(json.dumps(api._jsonable(payload)))


_CATALOG_ORDER = (("status_codes", "code"), ("fields", "name"),
                  ("wait_classes", "name"), ("templates", "kind"),
                  ("item_kinds", "kind"), ("action_rules", "id"),
                  ("handlers", "handle"))


def canonical_registries(payload):
    payload = copy.deepcopy(payload)
    for key, field in _CATALOG_ORDER:
        payload[key] = sorted(
            payload[key], key=lambda row: str(row.get(field)))
    return payload


from attention.services.reads import model


def specimen_carries_datetime():
    # The unnormalized registries payload — the exact
    # value mount hands the shell's serializer — carries
    # the specimen row's `at` as a datetime. Without it
    # this suite would pass vacuously over the defect.
    raw = api.registries(db, now=NOW)
    rows = {row["id"]: row for row in raw["action_rules"]}
    return isinstance(rows["tap-mount-specimen"]["at"],
                      datetime)


def mounted_registries_parity():
    status, payload = call("GET", "/api/v1/registries")
    legacy = model.build_registries(legacy_state, NOW)
    return (status == 200
            and canonical_registries(payload)
            == canonical_registries(served(legacy)))


def mounted_reads_ok():
    status, payload = call("GET", "/api/v1/glance")
    if status != 200 or payload != served(api.glance(db, now=NOW)):
        return False
    status, payload = call("GET", "/api/v1/digest")
    if status != 200 or payload != DIGEST_PAYLOAD:
        return False
    status, payload = call("GET", "/api/v1/handlers/@alpha")
    return (status == 200
            and payload["label"] == "Alpha"
            and payload["thread_id"] == "chat-alpha")


def mounted_handler_detail_404():
    status, payload = call("GET", "/api/v1/handlers/@ghost")
    return (status == 404
            and payload == {"error": "No such handler."})


def mounted_writes_ok():
    status, entry = call("POST", "/api/v1/handlers", {
        "handle": "@gamma", "label": "Gamma",
        "thread_id": "chat-gamma"})
    if status != 201 or entry["handle"] != "@gamma":
        return False
    status, ack = call(
        "POST", "/api/v1/handlers/@gamma/freshness",
        dict(FRESHNESS_OK, bound_chat="chat-gamma",
             seat_chat="chat-gamma"))
    if status != 201 or ack != {
            "contract": "api/1", "handle": "@gamma",
            "verdict": "current", "recorded": True}:
        return False
    status, payload = call("GET", "/api/v1/registries")
    rows = {h["handle"]: h for h in payload["handlers"]}
    return (status == 200
            and rows["@gamma"]["freshness"]["verdict"]
            == "current")


def mounted_presence_write():
    # The presence write the fold's table was missing:
    # a declaration lands, the glance reads it back, a
    # return-to-schedule post hands the state back to
    # the schedule, and an unknown mode refuses 422 with
    # field errors, leaving the state untouched.
    status, view = call("POST", "/api/v1/presence", {
        "mode": "away",
        "expires_at": "2999-01-01T00:00:00+00:00",
        "expectation": ""})
    if status != 200 or view["mode"] != "away" \
            or view["basis"] != "manual":
        return False
    status, payload = call("GET", "/api/v1/glance")
    if status != 200 or payload["presence"]["mode"] != "away":
        return False
    status, view = call("POST", "/api/v1/presence", {
        "mode": "active", "expires_at": None, "expectation": ""})
    if status != 200 or view["basis"] != "schedule":
        return False
    status, err = call("POST", "/api/v1/presence", {
        "mode": "bogus", "expires_at": None, "expectation": ""})
    if status != 422 or "field_errors" not in err:
        return False
    status, payload = call("GET", "/api/v1/glance")
    return (status == 200
            and payload["presence"]["basis"] == "schedule")


def mounted_presence_window_write():
    # The schedule write (the Settings editor's save):
    # the windows list lands, the served view's window
    # face and the schedule's mode follow it (the driver
    # instant, 17:00 UTC, stands inside the default
    # midday window and outside the posted one), a
    # backwards window refuses 422 with field errors,
    # and the stored schedule survives the refusal.
    status, view = call("POST", "/api/v1/presence-window", {
        "windows": [{"start": "18:00", "end": "19:00"}]})
    if status != 200:
        return False
    if view["window"]["windows"] != [{"start": "18:00", "end": "19:00"}]:
        return False
    if view["mode"] != "active" or view["basis"] != "schedule":
        return False
    status, err = call("POST", "/api/v1/presence-window", {
        "windows": [{"start": "19:00", "end": "18:00"}]})
    if status != 422 or "field_errors" not in err:
        return False
    status, payload = call("GET", "/api/v1/glance")
    return (status == 200
            and payload["presence"]["window"]["windows"]
            == [{"start": "18:00", "end": "19:00"}])


check("specimen_carries_datetime", specimen_carries_datetime)
check("mounted_registries_parity", mounted_registries_parity)
check("mounted_reads_ok", mounted_reads_ok)
check("mounted_handler_detail_404", mounted_handler_detail_404)
check("mounted_writes_ok", mounted_writes_ok)
check("mounted_presence_write", mounted_presence_write)
check("mounted_presence_window_write", mounted_presence_window_write)

print(json.dumps(result))
'''


def _python():
    venv = WORKRECORD_ROOT / ".venv" / "bin" / "python"
    return str(venv) if venv.is_file() else sys.executable


class AttentionApiMountTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name) / "fx"
        proc = subprocess.run(
            [_python(), "-c", DRIVER, str(base),
             str(WORKRECORD_ROOT)],
            capture_output=True, text=True, timeout=280)
        if proc.returncode != 0:
            raise AssertionError(
                f"driver failed:\n{proc.stdout}\n"
                f"{proc.stderr}")
        cls.result = json.loads(
            proc.stdout.strip().splitlines()[-1])

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def assertCheck(self, name):
        outcome = self.result[name]
        self.assertTrue(outcome["ok"],
                        f"{name}: {outcome.get('detail')}")

    def test_specimen_carries_datetime(self):
        self.assertCheck("specimen_carries_datetime")

    def test_mounted_registries_parity(self):
        self.assertCheck("mounted_registries_parity")

    def test_mounted_reads_ok(self):
        self.assertCheck("mounted_reads_ok")

    def test_mounted_handler_detail_404(self):
        self.assertCheck("mounted_handler_detail_404")

    def test_mounted_writes_ok(self):
        self.assertCheck("mounted_writes_ok")

    def test_mounted_presence_write(self):
        self.assertCheck("mounted_presence_write")


if __name__ == "__main__":
    unittest.main()
