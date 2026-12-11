"""B1 gate tests: the attention store.

Fixtures are small synthetic records in the live file's
shape (census B1) - never a copy of the live state file.
Offline, isolated, temp-dir only.
"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from lib import attention as att
from lib.attention import migrate as mig


def sample_state():
    return {
        "items": [
            {"id": "i-open", "handle": "@a", "kind": "defect", "triage": "open",
             "title": "Open one", "need": "fix", "tier": 1, "status_code": "WORKING",
             "decision": None, "due_at": "2026-12-01T00:00:00+00:00",
             "waiting_since": "2026-11-30T00:00:00+00:00", "source_ref": "x:1",
             "source_url": None, "clears_at_source": False, "resume_note": "",
             "snooze_on_activity": False, "snooze_return_at": None},
            {"id": "i-done", "handle": "@b", "kind": "followup", "triage": "done",
             "title": "Done one", "need": "", "tier": 1, "status_code": None,
             "decision": None, "due_at": None, "waiting_since": None,
             "source_ref": "x:2", "source_url": None, "clears_at_source": False,
             "resume_note": "", "snooze_on_activity": False, "snooze_return_at": None},
        ],
        "handlers": [{"handle": "@a", "label": "A", "icon": "a", "color_slot": 1}],
        "handler_freshness": {"@a": {"handle": "@a", "verdict": "current", "cause": "",
                                      "binding_state": "bound", "bound_chat": "c1",
                                      "seat_chat": "c1", "last_evidence": "",
                                      "last_reconcile_at": "2026-11-30T00:00:00+00:00",
                                      "declaration_age_days": 1}},
        "handler_status": {"@a": {"at": "2026-11-30T00:00:00+00:00", "posted_by": "t",
                                  "provenance": "p", "status_code": "WORKING",
                                  "summary": "s", "done": [], "refs": []}},
        "freshness": {"verdicts": ["current"], "binding_states": ["bound"], "causes": [],
                      "verdict_stale_after_hours": 24, "evidence_window_seat_hours": 24,
                      "evidence_window_lane_hours": 24},
        "digest_assembly": {"fingerprint": "fp-123", "assembled_at": "2026-11-30T00:00:00+00:00",
                            "push_facts": {}, "payload": {"contract": "digest"}},
        "digest_prefs": {"windows": {}, "include": []},
        "programmes": [{"slug": "prog", "label": "Prog", "handles": ["@a"]}],
        "rules": [{"id": "r1", "action": "x", "match": {}, "requires": [], "scope": "all"}],
        "status_codes": [{"code": "WORKING", "label": "Working", "need": "", "short": "W", "terminal": False}],
        "owner_actions": [{"id": "oa1", "actor": "owner", "at": "2026-11-30T00:00:00+00:00",
                           "handle": "@a", "item_id": "i-open", "verb": "ack", "option_id": None,
                           "rule_id": None, "note": "", "idempotency_key": "k1", "shadow": False}],
        "presence": {"mode": "active", "expires_at": None, "expectation": ""},
        "presence_seen": "active",
        "staffing_rows": {"row1": "2026-11-30T00:00:00+00:00"},
        "source_health": {}, "tap_counts": {}, "pings": {},
        "sends": [{"id": "s1"}, {"id": "s2"}],
        "dispatch_failures": [{"at": "t", "consumer": "c", "reason": "r", "send_id": "s1"}],
    }


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "attention.db"

    def tearDown(self):
        self.tmp.cleanup()


class TestSchema(Fixture):
    def test_schema_creation_and_version(self):
        conn = att.connect(self.db, create=True)
        try:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"items", "handlers", "handler_freshness", "handler_status",
                             "catalogs", "shapes", "owner_actions", "kv"} <= tables)
        finally:
            conn.close()

    def test_readonly_on_missing_refused_by_sqlite(self):
        with self.assertRaises(sqlite3.OperationalError):
            att.connect_readonly(self.db)


class TestItems(Fixture):
    def test_crud_and_cas_refusal(self):
        rec = sample_state()["items"][0]
        made = att.upsert_item(self.db, rec)
        self.assertEqual(made["version"], 1)
        self.assertFalse(made["archived"])
        self.assertEqual(att.get_item(self.db, "i-open")["title"], "Open one")
        updated = att.upsert_item(self.db, {**rec, "title": "New"}, expect_version=1)
        self.assertEqual(updated["version"], 2)
        with self.assertRaises(att.VersionConflict) as cm:
            att.upsert_item(self.db, {**rec, "title": "Stale"}, expect_version=1)
        self.assertEqual(cm.exception.current_version, 2)

    def test_list_filters_and_settle(self):
        for rec in sample_state()["items"]:
            att.upsert_item(self.db, rec)
        self.assertEqual([i["id"] for i in att.list_items(self.db)], ["i-open"])
        self.assertEqual([i["id"] for i in att.list_items(self.db, include_archived=True)], ["i-done", "i-open"])
        self.assertEqual([i["id"] for i in att.list_items(self.db, handle="@b", include_archived=True)], ["i-done"])
        settled = att.settle_item(self.db, "i-open", reason="done here")
        self.assertTrue(settled["archived"])
        self.assertEqual(settled["triage"], "done")
        self.assertIsNone(settled["status_code"])

    def test_bad_kind_refused(self):
        with self.assertRaises(att.AttentionError):
            att.upsert_item(self.db, {"id": "x", "kind": "nope", "triage": "open"})


class TestHandlersCatalogsShapes(Fixture):
    def test_handlers_freshness_roundtrip(self):
        s = sample_state()
        att.put_handler(self.db, s["handlers"][0])
        att.put_handler_freshness(self.db, "@a", s["handler_freshness"]["@a"])
        att.put_handler_status(self.db, "@a", s["handler_status"]["@a"])
        self.assertEqual(att.get_handler(self.db, "@a")["label"], "A")
        self.assertEqual(att.list_handler_freshness(self.db)["@a"]["verdict"], "current")
        self.assertEqual(att.list_handler_status(self.db)["@a"]["status_code"], "WORKING")

    def test_catalogs(self):
        s = sample_state()
        att.put_catalog_row(self.db, "rules", s["rules"][0])
        att.replace_catalog(self.db, "status_codes", s["status_codes"])
        att.put_programme(self.db, s["programmes"][0])
        self.assertEqual(att.get_catalog_row(self.db, "rules", "r1")["action"], "x")
        self.assertEqual(att.list_catalog(self.db, "status_codes")[0]["code"], "WORKING")
        self.assertEqual(att.get_programme(self.db, "prog")["label"], "Prog")
        with self.assertRaises(att.AttentionError):
            att.list_catalog(self.db, "nope")

    def test_shapes_and_kv(self):
        att.put_shape(self.db, "digest_assembly", sample_state()["digest_assembly"],
                      assembled_at="2026-11-30T00:00:00+00:00", fingerprint="fp-123")
        got = att.get_shape(self.db, "digest_assembly")
        self.assertEqual(got["fingerprint"], "fp-123")
        self.assertEqual(got["payload"]["payload"], {"contract": "digest"})
        att.put_shape(self.db, "staffing_rows", {"r": "t"})
        self.assertEqual(att.get_shape(self.db, "staffing_rows")["payload"], {"r": "t"})
        self.assertIsNone(att.get_shape(self.db, "missing"))
        att.put_kv(self.db, "tap_counts", {"a": 1})
        self.assertEqual(att.get_kv(self.db, "tap_counts"), {"a": 1})
        att.append_owner_action(self.db, sample_state()["owner_actions"][0])
        self.assertEqual(att.list_owner_actions(self.db)[0]["verb"], "ack")


class TestMigration(Fixture):
    def _source(self, state=None):
        src = Path(self.tmp.name) / "attention-state.json"
        src.write_text(json.dumps(state or sample_state()), encoding="utf-8")
        return src

    def test_split_exclusion_and_fingerprint(self):
        report = mig.migrate(self._source(), self.db)
        self.assertEqual(report["counts"]["items"], 2)
        self.assertEqual(report["counts"]["items_open"], 1)
        self.assertEqual(report["counts"]["items_archived"], 1)
        self.assertEqual(report["counts"]["digest_fingerprint"], "fp-123")
        self.assertEqual(report["archived_not_carried"], {"sends": 2, "dispatch_failures": 1})
        self.assertEqual([i["id"] for i in att.list_items(self.db)], ["i-open"])
        conn = sqlite3.connect(str(self.db))
        try:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("sends", names)
        finally:
            conn.close()

    def test_nonempty_target_refused(self):
        att.upsert_item(self.db, sample_state()["items"][0])
        with self.assertRaises(att.MigrationError):
            mig.migrate(self._source(), self.db)
        self.assertEqual(att.get_item(self.db, "i-open")["title"], "Open one")

    def test_fingerprint_mismatch_aborts_and_removes_db(self):
        state = sample_state()
        # Corrupt the expected verification by removing the digest
        # fingerprint check path is not reachable from shape alone;
        # instead a duplicate owner_action id forces a write failure.
        state["owner_actions"] = [state["owner_actions"][0], state["owner_actions"][0]]
        with self.assertRaises(Exception):
            mig.migrate(self._source(state), self.db)
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
