"""B2 gate tests: the folded attention workers.

server/attention_workers carries the sensing system's
two supervised passes re-homed onto the B1 store
(lib/attention): measure_pass (the capacity collector's
pass, attention/capacity._capacity_pass) and digest_pass
(the digest assembly pass, attention/server._digest_pass).
Parity construction: one fixture state, built with the
legacy writers over the attstore skeleton (production
shapes, no live state file), is run both ways — the
:8797 way (the legacy passes over a MemoryStore) and the
workbench way (the B1 migration into a temp store + the
new workers) — and the landed rows are diffed.

Both digest passes and the folded measure pass run at
one pinned now. The legacy capacity pass takes no now —
it stamps its own wall clock — so goal_snapshot and
digest_wb_snapshot, the two landed snapshots carrying
the pass's own stamp, diff modulo their `at` stamps and
exact in every measured field; every other snapshot
diffs exact.

Isolation: the supervision registry and the workbench
goals file are env-pointed at temp files written by the
driver, the panel and workbench URLs point at a dead
port, the run records are fakes in a temp dir, and no
live file is copied. The proof runs in a fresh
interpreter (the test_attention_api form): the server
package reads its config at import, so the fixture
config must be installed before the import.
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
import hashlib
import json
import os
import re
import sys
import threading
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

result = {}


def check(name, fn):
    try:
        outcome = fn()
        if isinstance(outcome, tuple):
            ok, detail = outcome
            result[name] = {"ok": bool(ok), "detail": detail}
        else:
            result[name] = {"ok": bool(outcome)}
    except Exception as exc:
        result[name] = {"ok": False,
                        "detail": f"{type(exc).__name__}: {exc}"}


# Fixture config and isolation seams, installed before
# any import that reads them: the workbench server
# config, the supervision registry (read through the
# settings seam's env var), and the goals file the
# goals collector reads.
base.mkdir(parents=True, exist_ok=True)
state_dir = base / "state"
state_dir.mkdir(parents=True, exist_ok=True)
cfg = {"workspace_root": str(base), "sweep_roots": [str(base)],
       "state_dir": str(state_dir)}
cfg_path = state_dir / "config.json"
cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
os.environ["WB_VIEWER_CONFIG"] = str(cfg_path)

registry_path = base / "supervision-registry.json"
registry_path.write_text("[]", encoding="utf-8")
os.environ["ATTENTION_SUPERVISION_REGISTRY"] = str(registry_path)

goals_path = base / "goals.json"
goals_path.write_text(json.dumps({"goals": [
    {"slug": "prog-alpha", "posts": [
        {"owner_waiting": {
            "label": "Rule the thing",
            "commissioned_at": "2026-11-29T10:00:00+00:00",
            "declared_at": "2026-11-30T09:00:00+00:00"}}]},
]}), encoding="utf-8")
os.environ["WB_GOALS_FILE"] = str(goals_path)

# Fake run records in a temp dir: one running, one
# finished — the run-record measure's only disk input.
records_dir = base / "records"
records_dir.mkdir(parents=True, exist_ok=True)
(records_dir / "20261130T163000Z-r1.json").write_text(
    json.dumps({
        "id": "r1", "caller": "workhorse", "session": "flint-1",
        "state": "running",
        "started_at": "2026-11-30T16:30:00+00:00",
        "finished_at": None}), encoding="utf-8")
(records_dir / "20261130T160000Z-r2.json").write_text(
    json.dumps({
        "id": "r2", "caller": "specimen-lane",
        "session": "solar-2", "state": "finished",
        "started_at": "2026-11-30T16:00:00+00:00",
        "finished_at": "2026-11-30T16:20:00+00:00"}),
    encoding="utf-8")

# The fixture state, in production shapes: handlers
# registered, open and done items posted, a push item,
# one freshness verdict recorded, one rootless
# programme declared — all through the legacy writers
# over the attstore skeleton.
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
done_item = ingest.upsert_item(state, {
    "handle": "@alpha", "source_ref": "t:3",
    "kind": "action", "title": "Finished thing",
    "status_code": "WORKING"}, NOW)
writes.apply_triage(state, done_item["id"],
                    {"action": "done"}, NOW)
ingest.upsert_item(state, {
    "handle": "@alpha", "source_ref": "t:4",
    "kind": "push_needed", "title": "Push the ghost fix",
    "status_code": "BLOCKED-OWNER", "repo": "ghost-repo"}, NOW)
freshness.record_freshness(state, "@alpha", FRESHNESS_OK, NOW)
state["handler_status"]["@alpha"] = {
    "at": NOW, "posted_by": "test", "provenance": "offer",
    "status_code": "WORKING", "summary": "On it",
    "done": [], "refs": []}
state["programmes"] = [{
    "slug": "prog-alpha", "label": "Alpha programme",
    "handles": ["@alpha"], "retired": False}]

source = base / "attention-state.json"
source.write_text(json.dumps(state, cls=attstore._Encoder),
                  encoding="utf-8")

from attention import capacity as capacity_mod
from attention import server as attn_server
from attention.infra.store import MemoryStore
from attention.settings import Settings

# Panel and workbench at a dead port: every external
# read the collectors make fails fast and honestly.
settings = Settings(
    panel_url="http://127.0.0.1:9", panel_timeout_s=2.0,
    wb_url="http://127.0.0.1:9", wb_timeout_s=0.5,
    wb_collect_timeout_s=2.0,
    run_records_dir=records_dir,
    armed_dir=base / "armed",
    supervision_registry_path=registry_path,
    digest_max_age_s=60.0)


class CountingStore(MemoryStore):
    """A MemoryStore that counts its saves, so a pass
    that writes nothing is measured, not inferred."""

    def __init__(self, state):
        super().__init__(state)
        self.saves = 0

    def save_state(self, state):
        self.saves += 1
        super().save_state(state)


# The legacy way: the attstore-loaded fixture over a
# MemoryStore, the legacy capacity pass (its own wall
# clock), then the legacy digest pass at the pinned now.
legacy_state = attstore.AttentionStateStore(source).load_state()
legacy_store = CountingStore(legacy_state)
capacity_mod._capacity_pass(legacy_store, settings,
                            threading.Lock())
legacy_measured = legacy_store.load_state()
legacy_digest_ran = attn_server._digest_pass(
    legacy_store, settings, threading.Lock(), NOW)
legacy_final = legacy_store.load_state()

# The folded way: the B1 migration into a temp store,
# then the new workers at the pinned now.
from lib import attention as att
from lib.attention import migrate as mig
from server import attention_api as api
from server import attention_workers as workers

db = base / "attention.db"
mig.migrate(source, db)


def served(payload):
    """The :8797 shell's normalization: _jsonable, then
    the JSON round trip the wire applies."""
    return json.loads(json.dumps(api._jsonable(payload)))


def strip_at(value):
    if isinstance(value, dict):
        return {k: strip_at(v) for k, v in value.items()
                if k != "at"}
    if isinstance(value, list):
        return [strip_at(v) for v in value]
    return value


def store_view(db_path):
    """The whole store, fingerprinted: shape payload
    hashes and stored stamps, catalogs, items, handlers,
    kv — so a pass's writes are diffed, not sampled."""
    view = {"shapes": {}, "catalogs": {},
            "items": att.list_items(db_path,
                                    include_archived=True),
            "handlers": att.list_handlers(db_path),
            "kv": att.list_kv(db_path)}
    for name in att.list_shape_names(db_path):
        row = att.get_shape(db_path, name)
        view["shapes"][name] = {
            "sha": hashlib.sha256(
                row["payload_bytes"] or b"").hexdigest(),
            "stored_at": row["stored_at"]}
    for kind in att.CATALOG_KINDS:
        view["catalogs"][kind] = att.list_catalog(db_path, kind)
    return view


def changed_shapes(before, after):
    names = set(before["shapes"]) | set(after["shapes"])
    return sorted(
        n for n in names
        if before["shapes"].get(n) != after["shapes"].get(n))


def shape_payload(db_path, name):
    row = att.get_shape(db_path, name)
    return row["payload"] if row else None


view_before_measure = store_view(db)
measure_result = workers.measure_pass(db, settings=settings,
                                      now=NOW)
view_after_measure = store_view(db)
digest_result = workers.digest_pass(db, settings=settings,
                                    now=NOW)
view_after_digest = store_view(db)

MEASURE_KEYS = list(workers.MEASURE_SHAPE_KEYS)
AT_MODULO_KEYS = ("goal_snapshot", "digest_wb_snapshot")


def measure_shapes_parity():
    diffs = []
    for key in MEASURE_KEYS + ["capacity_pass_error"]:
        legacy_v = served(legacy_measured.get(key))
        folded_v = shape_payload(db, key)
        if key in AT_MODULO_KEYS:
            equal = strip_at(legacy_v) == strip_at(folded_v)
        else:
            equal = legacy_v == folded_v
        if not equal:
            diffs.append(key)
    return not diffs, f"diffing keys: {diffs}"


def programmes_catalog_parity():
    return (served(legacy_measured.get("programmes"))
            == att.list_catalog(db, "programmes"))


def digest_payloads_identical():
    legacy_payload = {
        k: v for k, v in
        (legacy_final["digest_assembly"]["payload"] or {}).items()
        if k != "generated_at"}
    folded_payload = {
        k: v for k, v in
        (shape_payload(db, "digest_assembly")["payload"]
         or {}).items()
        if k != "generated_at"}
    return legacy_payload == folded_payload


def staffing_rows_parity():
    return (served(legacy_final.get("staffing_rows"))
            == shape_payload(db, "staffing_rows"))


def digest_record_form():
    record = shape_payload(db, "digest_assembly")
    legacy_record = legacy_final["digest_assembly"]
    if not re.fullmatch(r"[0-9a-f]{64}",
                        record.get("fingerprint") or ""):
        return False, "fingerprint is not 64-hex"
    if record.get("assembled_at") != NOW.isoformat():
        return False, "assembled_at is not the pinned now"
    if record.get("push_facts") != served(
            legacy_record.get("push_facts")):
        return False, "push_facts differ from the legacy record's"
    expected = attn_server.digest_fingerprint(
        api.assemble_state(db))
    if record["fingerprint"] != expected:
        return False, "fingerprint does not match the assembled state"
    return True, ""


def measure_writes_only_its_own_rows():
    changed = changed_shapes(view_before_measure,
                             view_after_measure)
    own = set(MEASURE_KEYS) | {"capacity_pass_error"}
    rest_equal = all(
        view_before_measure[k] == view_after_measure[k]
        for k in ("catalogs", "items", "handlers", "kv"))
    return (set(changed) <= own
            and "digest_assembly" not in changed
            and "staffing_rows" not in changed
            and rest_equal), f"changed shapes: {changed}"


def digest_writes_only_its_own_rows():
    changed = changed_shapes(view_after_measure,
                             view_after_digest)
    rest_equal = all(
        view_after_measure[k] == view_after_digest[k]
        for k in ("catalogs", "items", "handlers", "kv"))
    return (set(changed) <= {"digest_assembly", "staffing_rows"}
            and rest_equal), f"changed shapes: {changed}"


def first_passes_land():
    return (measure_result["error"] is None
            and measure_result["programmes"] is False
            and {"capacity_snapshot", "capacity_error",
                 "goal_snapshot", "digest_wb_snapshot"}
            <= set(measure_result["written"])
            and legacy_digest_ran is True
            and digest_result is True)


check("measure_shapes_parity", measure_shapes_parity)
check("programmes_catalog_parity", programmes_catalog_parity)
check("digest_payloads_identical", digest_payloads_identical)
check("staffing_rows_parity", staffing_rows_parity)
check("digest_record_form", digest_record_form)
check("measure_writes_only_its_own_rows",
      measure_writes_only_its_own_rows)
check("digest_writes_only_its_own_rows",
      digest_writes_only_its_own_rows)
check("first_passes_land", first_passes_land)

# Second passes over both sides, nothing having changed.
legacy_store.saves = 0
capacity_mod._capacity_pass(legacy_store, settings,
                            threading.Lock())
legacy_second_saves = legacy_store.saves
legacy_second_digest = attn_server._digest_pass(
    legacy_store, settings, threading.Lock(), NOW)

view_before_second = store_view(db)
second_measure = workers.measure_pass(db, settings=settings,
                                      now=NOW)
view_after_second = store_view(db)
second_digest = workers.digest_pass(db, settings=settings,
                                    now=NOW)
view_after_second_digest = store_view(db)


def second_measure_writes_nothing():
    moved = changed_shapes(view_before_second, view_after_second)
    ok = (legacy_second_saves == 0
          and second_measure["written"] == []
          and moved == [])
    return ok, (f"legacy saves: {legacy_second_saves}; "
                f"folded written: {second_measure['written']}; "
                f"folded rows moved: {moved}")


def second_digest_is_fresh():
    return (legacy_second_digest is False
            and second_digest is False
            and changed_shapes(view_after_second,
                               view_after_second_digest) == [])


check("second_measure_writes_nothing",
      second_measure_writes_nothing)
check("second_digest_is_fresh", second_digest_is_fresh)


# A collector raising mid-pass: the legacy pass records
# the failure in capacity_pass_error and lands nothing
# else; the folded pass must land only that row.
from attention.services.measure import records as records_mod


def boom(*args, **kwargs):
    raise RuntimeError("boom")


err_source = base / "err-state.json"
err_source.write_text(source.read_text(encoding="utf-8"),
                      encoding="utf-8")
err_legacy_store = CountingStore(
    attstore.AttentionStateStore(err_source).load_state())
err_db = base / "err-attention.db"
mig.migrate(err_source, err_db)
err_view_before = store_view(err_db)
real_collect = records_mod.collect
records_mod.collect = boom
try:
    capacity_mod._capacity_pass(err_legacy_store, settings,
                                threading.Lock())
    err_result = workers.measure_pass(err_db,
                                      settings=settings, now=NOW)
finally:
    records_mod.collect = real_collect
err_legacy = err_legacy_store.load_state()
err_view_after = store_view(err_db)


def collector_failure_records_only_error():
    legacy_record = err_legacy.get("capacity_pass_error") or {}
    if legacy_record.get("error") != "RuntimeError: boom":
        return False, "legacy pass did not record the failure"
    legacy_rest = {k: v for k, v in served(err_legacy).items()
                   if k != "capacity_pass_error"}
    fixture_rest = {k: v for k, v in served(
        attstore.AttentionStateStore(err_source).load_state()
    ).items() if k != "capacity_pass_error"}
    if legacy_rest != fixture_rest:
        return False, "legacy failed pass landed other keys"
    if err_result["error"] != "RuntimeError: boom":
        return False, f"folded result: {err_result}"
    changed = changed_shapes(err_view_before, err_view_after)
    if changed != ["capacity_pass_error"]:
        return False, f"folded rows changed: {changed}"
    record = shape_payload(err_db, "capacity_pass_error")
    if record != {"at": NOW.isoformat(),
                  "error": "RuntimeError: boom"}:
        return False, f"folded error record: {record}"
    rest_equal = all(
        err_view_before[k] == err_view_after[k]
        for k in ("catalogs", "items", "handlers", "kv"))
    return rest_equal, "folded failed pass touched other rows"


check("collector_failure_records_only_error",
      collector_failure_records_only_error)

print(json.dumps(result))
'''


def _python():
    venv = WORKRECORD_ROOT / ".venv" / "bin" / "python"
    return str(venv) if venv.is_file() else sys.executable


class AttentionWorkersTest(unittest.TestCase):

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

    def test_measure_snapshot_shapes_parity(self):
        self.assertCheck("measure_shapes_parity")

    def test_measure_programmes_catalog_parity(self):
        self.assertCheck("programmes_catalog_parity")

    def test_digest_payloads_identical(self):
        self.assertCheck("digest_payloads_identical")

    def test_staffing_rows_parity(self):
        self.assertCheck("staffing_rows_parity")

    def test_digest_record_form(self):
        self.assertCheck("digest_record_form")

    def test_measure_pass_writes_only_its_own_rows(self):
        self.assertCheck("measure_writes_only_its_own_rows")

    def test_digest_pass_writes_only_its_own_rows(self):
        self.assertCheck("digest_writes_only_its_own_rows")

    def test_first_passes_land(self):
        self.assertCheck("first_passes_land")

    def test_second_measure_pass_writes_nothing(self):
        self.assertCheck("second_measure_writes_nothing")

    def test_second_digest_pass_is_fresh(self):
        self.assertCheck("second_digest_is_fresh")

    def test_collector_failure_records_only_error_row(self):
        self.assertCheck("collector_failure_records_only_error")


if __name__ == "__main__":
    unittest.main()
