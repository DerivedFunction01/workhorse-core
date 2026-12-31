"""B3 gate tests: the folded attention API surface. server/attention_api serves the :8797 payload forms from the workbench attention store (lib/attention). Parity construction: one fixture state, built with the legacy writers over the attstore skeleton (production shapes, no live state file), is served two ways, the :8797 way (AttentionStateStore.load_state plus the read-model builders, exactly as attention/server.py's routes call them) and the workbench way (the B1 migration into a temp store plus attention_api), and the served payloads are diffed.
One known delta, by B1 store design: catalog rows list in id order from the store (list_catalog ORDER BY id) where the file state lists them in seed order, so the registries diff canonicalizes the catalog arrays by their id field on both sides; every row's content and every other payload field diff exact.
The proof runs in a fresh interpreter (a driver script, the test_feeds_document_cache form): the server package reads its config at import, so the fixture config must be installed before the import, and a subprocess keeps this suite's in-process server tests untouched by the second config. Offline, isolated, temp-dir only.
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


# The fixture state, in production shapes: handlers
# registered, items posted, one freshness verdict
# recorded — all through the legacy writers over the
# attstore skeleton.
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

base.mkdir(parents=True, exist_ok=True)
source = base / "attention-state.json"
source.write_text(json.dumps(state, cls=attstore._Encoder),
                  encoding="utf-8")
legacy_state = attstore.AttentionStateStore(source).load_state()

# The workbench side: the fixture config installed
# before the server package imports, then the B1
# migration into the temp store.
state_dir = base / "state"
state_dir.mkdir(parents=True, exist_ok=True)
cfg = {"workspace_root": str(base), "sweep_roots": [str(base)],
       "state_dir": str(state_dir)}
cfg_path = state_dir / "config.json"
cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
os.environ["WB_VIEWER_CONFIG"] = str(cfg_path)

from lib.attention import migrate as mig
from server import attention_api as api
from server.common import ApiError

db = base / "attention.db"
mig.migrate(source, db)

from attention.errors import Validation
from attention.services.reads import derive, model
from attention.settings import Settings

settings = Settings()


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


def registries_parity():
    legacy = model.build_registries(legacy_state, NOW)
    folded = api.registries(db, now=NOW)
    return (canonical_registries(served(legacy))
            == canonical_registries(served(folded)))


def glance_parity():
    legacy = model.build_glance(legacy_state, settings, NOW, {})
    return served(legacy) == served(api.glance(db, now=NOW))


def digest_parity():
    # The :8797 digest route serves the stored
    # assembly's payload when one has landed.
    legacy = legacy_state["digest_assembly"]["payload"]
    return served(legacy) == served(api.digest(db, now=NOW))


def handler_detail_parity():
    derived = derive.derive_for(legacy_state, settings, "@alpha", NOW)
    legacy = model.build_handler(
        legacy_state, settings, NOW, "@alpha", derived, {})
    folded = api.handler_detail("@alpha", db, now=NOW)
    return served(legacy) == served(folded)


def handler_detail_404():
    try:
        api.handler_detail("@ghost", db, now=NOW)
    except ApiError as exc:
        return exc.status == 404
    return False


def legacy_freshness_errors(payload):
    probe = copy.deepcopy(legacy_state)
    try:
        freshness.record_freshness(probe, "@alpha", payload, NOW)
    except Validation as exc:
        return exc.field_errors
    return None


def freshness_refusal(payload):
    try:
        api.record_freshness("@alpha", payload, db, now=NOW)
    except ApiError as exc:
        return (exc.status == 422
                and exc.payload.get("field_errors")
                == legacy_freshness_errors(payload))
    return False


def freshness_vocabulary_refusal():
    bad = dict(FRESHNESS_OK, verdict="bogus",
               binding_state="bogus", cause="bogus-cause")
    return freshness_refusal(bad)


def freshness_retired_without_cause_refused():
    bad = dict(FRESHNESS_OK, verdict="retired-with-cause",
               cause=None)
    return freshness_refusal(bad)


def freshness_unknown_handler_404():
    try:
        api.record_freshness("@ghost", FRESHNESS_OK, db, now=NOW)
    except ApiError as exc:
        return exc.status == 404
    return False


def round_trip():
    rt = base / "roundtrip.db"
    status, entry = api.register_handler(
        {"handle": "@gamma", "label": "Gamma",
         "thread_id": "chat-gamma"}, rt)
    if status != 201 or entry != {
            "handle": "@gamma", "label": "Gamma",
            "color_slot": 1, "icon": "dot",
            "thread_id": "chat-gamma", "ui_surface": False,
            "retired": False}:
        return False
    view = api.handler_detail("@gamma", rt, now=NOW)
    if (view["label"] != "Gamma"
            or view["thread_id"] != "chat-gamma"
            or view["items"] != []):
        return False
    rows = {h["handle"]: h
            for h in api.registries(rt, now=NOW)["handlers"]}
    if rows["@gamma"]["label"] != "Gamma":
        return False
    # No verdict written yet: serves unresolvable, never
    # current — the :8797 freshness_view form.
    if rows["@gamma"]["freshness"]["verdict"] != "unresolvable":
        return False
    status, ack = api.record_freshness(
        "@gamma",
        dict(FRESHNESS_OK, bound_chat="chat-gamma",
             seat_chat="chat-gamma",
             last_evidence={"kind": "run", "at": EVIDENCE_AT,
                            "ref": "run-1"}),
        rt, now=NOW)
    if status != 201 or ack != {
            "contract": "api/1", "handle": "@gamma",
            "verdict": "current", "recorded": True}:
        return False
    rows = {h["handle"]: h
            for h in api.registries(rt, now=NOW)["handlers"]}
    fresh = rows["@gamma"]["freshness"]
    return (fresh["verdict"] == "current"
            and fresh["bound_chat"] == "chat-gamma"
            and fresh["last_evidence"]["ref"] == "run-1")


def register_validation_refusal():
    rt = base / "roundtrip.db"
    try:
        api.register_handler({"handle": "@x"}, rt)
    except ApiError as exc:
        return (exc.status == 422
                and exc.payload.get("field_errors") == [
                    {"field": "label", "message": "is required"}])
    return False


def agent_item_round_trip():
    from lib import attention as att

    payload = {
        "handle": "@alpha", "source_ref": "t:agent-1",
        "kind": "defect", "title": "Posted via the agent route",
        "status_code": "WORKING"}
    status, item = api.agent_item_post(payload, db, now=NOW)
    if status != 201 or item["title"] != payload["title"]:
        return False
    # The ingest dedupe: a re-post of the same handle +
    # source_ref updates the one item, never a second.
    status, again = api.agent_item_post(payload, db, now=NOW)
    if status != 201 or again["id"] != item["id"]:
        return False
    rows = [row for row in att.list_items(db, include_archived=True)
            if row.get("source_ref") == "t:agent-1"]
    if len(rows) != 1:
        return False
    status, resolved = api.agent_item_resolve(item["id"], {}, db)
    return status == 200 and resolved["id"] == item["id"]


def agent_item_resolve_missing_404():
    try:
        api.agent_item_resolve("no-such-item", {}, db)
    except ApiError as exc:
        return exc.status == 404
    return False


check("registries_parity", registries_parity)
check("glance_parity", glance_parity)
check("digest_parity", digest_parity)
check("handler_detail_parity", handler_detail_parity)
check("handler_detail_404", handler_detail_404)
check("freshness_vocabulary_refusal", freshness_vocabulary_refusal)
check("freshness_retired_without_cause_refused",
      freshness_retired_without_cause_refused)
check("freshness_unknown_handler_404", freshness_unknown_handler_404)
check("round_trip", round_trip)
check("register_validation_refusal", register_validation_refusal)
check("agent_item_round_trip", agent_item_round_trip)
check("agent_item_resolve_missing_404",
      agent_item_resolve_missing_404)

print(json.dumps(result))
'''


def _python():
    venv = WORKRECORD_ROOT / ".venv" / "bin" / "python"
    return str(venv) if venv.is_file() else sys.executable


class AttentionApiTest(unittest.TestCase):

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

    def test_registries_parity(self):
        self.assertCheck("registries_parity")

    def test_glance_parity(self):
        self.assertCheck("glance_parity")

    def test_digest_parity(self):
        self.assertCheck("digest_parity")

    def test_handler_detail_parity(self):
        self.assertCheck("handler_detail_parity")

    def test_handler_detail_unknown_refuses_404(self):
        self.assertCheck("handler_detail_404")

    def test_freshness_vocabulary_refusal(self):
        self.assertCheck("freshness_vocabulary_refusal")

    def test_freshness_retired_without_cause_refused(self):
        self.assertCheck("freshness_retired_without_cause_refused")

    def test_freshness_unknown_handler_refuses_404(self):
        self.assertCheck("freshness_unknown_handler_404")

    def test_handler_create_read_round_trip(self):
        self.assertCheck("round_trip")

    def test_agent_item_round_trip(self):
        self.assertCheck("agent_item_round_trip")

    def test_agent_item_resolve_missing_404(self):
        self.assertCheck("agent_item_resolve_missing_404")

    def test_register_handler_validation_refusal(self):
        self.assertCheck("register_validation_refusal")


if __name__ == "__main__":
    unittest.main()
