"""Specimen test: the capacity snapshot's `at` stamp in
the assembled state view.

The cutover Stage 5(d) conviction: over the live store
the folded digest pass silently landed nothing, because
services/measure/staffing.build_staffing subtracts the
capacity snapshot's top-level `at` from `now` unparsed —
in the legacy in-memory state that field is the datetime
its writer stamped (`"at": now`), while the fold's
assemble_state served the shape payloads JSON-native
(the goal_snapshot compare discipline), so the stored
ISO string reached the subtraction and every digest
pass raised TypeError inside its containment.

The B2 parity fixture never convicted this: its panel
is a dead port, so no capacity snapshot ever landed in
its store and build_staffing always took the unavailable
path. This specimen seeds the snapshot directly into a
migrated store, in the live store form (an ISO-string
`at` over two sessions), and pins both sides of the
assembly seam: the capacity `at` arrives as a datetime
(build_staffing builds, digest_pass lands a fresh
assembly), and the goal snapshot's nested declaration
stamps stay strings (the compare discipline the
JSON-native round-trip exists for).

Isolation, in the sibling driver form: a fresh
interpreter, env-pointed config/registry/goals, dead
panel and workbench ports, fake run records, no live
file copied.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WORKRECORD_ROOT = Path(__file__).resolve().parents[2]

DRIVER = r'''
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
SNAPSHOT_AT = "2026-11-30T16:55:00+00:00"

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

from attention.infra import attstore
from attention.services.writes import ingest, writes

state = attstore.empty_state()
writes.register_handler(state, {
    "handle": "@alpha", "label": "Alpha",
    "thread_id": "chat-alpha"})
ingest.upsert_item(state, {
    "handle": "@alpha", "source_ref": "t:1",
    "kind": "defect", "title": "Broken thing",
    "status_code": "WORKING"}, NOW)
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

from attention import server as attn_server
from attention.settings import Settings

settings = Settings(
    panel_url="http://127.0.0.1:9", panel_timeout_s=2.0,
    wb_url="http://127.0.0.1:9", wb_timeout_s=0.5,
    wb_collect_timeout_s=2.0,
    run_records_dir=records_dir,
    armed_dir=base / "armed",
    supervision_registry_path=registry_path,
    digest_max_age_s=60.0)

from lib import attention as att
from lib.attention import migrate as mig
from server import attention_api as api
from server import attention_workers as workers

db = base / "attention.db"
mig.migrate(source, db)

# The specimen, in the live store form: the capacity
# snapshot the collector landed, read back off the
# store — its top-level `at` an ISO string — and the
# goal snapshot carrying the declaration stamps the
# compare discipline holds as strings.
att.put_shape(db, "capacity_snapshot", {
    "at": SNAPSHOT_AT,
    "sessions": [{"session": "flint-1"}, {"session": "solar-2"}],
    "session_runs": {"flint-1": 1, "solar-2": 0},
    "idle_since": {}, "specs": []})
att.put_shape(db, "goal_snapshot", {
    "prog-alpha": {
        "at": SNAPSHOT_AT,
        "owner_waiting": [{
            "goal": "prog-alpha", "label": "Rule the thing",
            "commissioned_at": "2026-11-29T10:00:00+00:00",
            "declared_at": "2026-11-30T09:00:00+00:00"}]}})


def capacity_at_is_datetime():
    assembled = api.assemble_state(db)
    at = assembled["capacity_snapshot"]["at"]
    return (isinstance(at, datetime)
            and at == datetime(2026, 11, 30, 16, 55,
                               tzinfo=timezone.utc)), repr(at)


def goal_stamps_stay_strings():
    assembled = api.assemble_state(db)
    waiting = assembled["goal_snapshot"]["prog-alpha"]["owner_waiting"]
    return (isinstance(waiting[0]["commissioned_at"], str)
            and isinstance(waiting[0]["declared_at"], str)
            and isinstance(
                assembled["goal_snapshot"]["prog-alpha"]["at"],
                str)), repr(waiting)


def staffing_builds_over_assembled_state():
    from attention.services.measure import staffing
    built = staffing.build_staffing(
        api.assemble_state(db), settings, NOW)
    return built["available"] is True, repr(built.get("reason"))


def digest_pass_lands_fresh_assembly():
    ran = workers.digest_pass(db, settings=settings, now=NOW)
    if ran is not True:
        return False, f"digest_pass returned {ran}"
    row = att.get_shape(db, "digest_assembly")
    record = row["payload"] if row else None
    if not record or not record.get("payload"):
        return False, f"digest_assembly row: {record}"
    if record.get("assembled_at") != NOW.isoformat():
        return False, f"assembled_at: {record.get('assembled_at')}"
    expected = attn_server.digest_fingerprint(api.assemble_state(db))
    if record.get("fingerprint") != expected:
        return False, "fingerprint is not the store-form fingerprint"
    return True, ""


check("capacity_at_is_datetime", capacity_at_is_datetime)
check("goal_stamps_stay_strings", goal_stamps_stay_strings)
check("staffing_builds_over_assembled_state",
      staffing_builds_over_assembled_state)
check("digest_pass_lands_fresh_assembly",
      digest_pass_lands_fresh_assembly)

print(json.dumps(result))
'''


def _python():
    venv = WORKRECORD_ROOT / ".venv" / "bin" / "python"
    return str(venv) if venv.is_file() else sys.executable


class AttentionSnapshotDecodeTest(unittest.TestCase):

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

    def test_capacity_at_arrives_as_datetime(self):
        self.assertCheck("capacity_at_is_datetime")

    def test_goal_snapshot_stamps_stay_strings(self):
        self.assertCheck("goal_stamps_stay_strings")

    def test_staffing_builds_over_assembled_state(self):
        self.assertCheck("staffing_builds_over_assembled_state")

    def test_digest_pass_lands_fresh_assembly(self):
        self.assertCheck("digest_pass_lands_fresh_assembly")


if __name__ == "__main__":
    unittest.main()
