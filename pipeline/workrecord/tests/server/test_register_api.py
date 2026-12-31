"""S1 gate tests: the register endpoint round-trip and the boot test. Round-trip: every route of server/register_api answers against a scratch DB through the module's own handler functions (the attention_api test form), including the refusals crossing as ApiError with their status intact.
Boot test (plan section 4 S1's named proof): init_store on a missing DB, the register answers empty and correct; the DB deleted, init again, the same empty answers, with no manual step anywhere in the sequence.
"""
import tempfile
import unittest
from pathlib import Path

from server import register_api
from server.common import ApiError


class RegisterApiCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "register.db"

    def tearDown(self):
        self.tmp.cleanup()


class BootTests(RegisterApiCase):
    def test_boot_on_missing_db_answers_empty(self):
        register_api.init_store(self.db)
        self.assertTrue(self.db.exists())
        self.assertEqual(register_api.programmes(self.db),
                         {"programmes": []})
        self.assertEqual(register_api.items({}, self.db),
                         {"items": []})

    def test_boot_after_delete_answers_empty_again(self):
        register_api.create_item(
            {"programme": "prog-a", "title": "Doomed",
             "actor": "test"}, self.db)
        self.assertEqual(
            len(register_api.items({}, self.db)["items"]), 1)
        self.db.unlink()
        register_api.init_store(self.db)
        self.assertEqual(register_api.programmes(self.db),
                         {"programmes": []})
        self.assertEqual(register_api.items({}, self.db),
                         {"items": []})


class RoundTripTests(RegisterApiCase):
    def test_full_lifecycle_over_the_endpoint(self):
        status, payload = register_api.ensure_programme(
            {"slug": "prog-a", "actor": "measure"}, self.db)
        self.assertEqual(status, 201)
        status, payload = register_api.create_item(
            {"id": "R-1", "programme": "prog-a",
             "title": "Corpus remainder one",
             "source_ref": "gaps:R-1", "actor": "seed"}, self.db)
        self.assertEqual(status, 201)
        self.assertEqual(payload["item"]["state"], "ready")

        payload = register_api.claim_item(
            "R-1", {"lane": "lane-a", "actor": "lane-a"}, self.db)
        self.assertEqual(payload["item"]["state"], "claimed")
        with self.assertRaises(ApiError) as ctx:
            register_api.claim_item(
                "R-1", {"lane": "lane-b", "actor": "lane-b"}, self.db)
        self.assertEqual(ctx.exception.status, 409)

        payload = register_api.checkpoint_item(
            "R-1", {"actor": "lane-a",
                    "checkpoint_due": "2026-12-02T12:00:00+00:00"},
            self.db)
        self.assertEqual(payload["item"]["state"], "doing")

        with self.assertRaises(ApiError) as ctx:
            register_api.transition_item(
                "R-1", {"to": "blocked_verified", "actor": "lane-a"},
                self.db)
        self.assertEqual(ctx.exception.status, 400)

        payload = register_api.transition_item(
            "R-1", {"to": "done", "actor": "lane-a",
                    "evidence_ref": "run:9"}, self.db)
        self.assertEqual(payload["item"]["state"], "done")

        events = register_api.item_events("R-1", self.db)["events"]
        self.assertEqual([e["kind"] for e in events],
                         ["created", "claimed", "checkpoint", "done"])
        programmes = register_api.programmes(self.db)["programmes"]
        self.assertEqual(programmes[0]["counts"]["done"], 1)

    def test_missing_item_404(self):
        with self.assertRaises(ApiError) as ctx:
            register_api.item_detail("ghost", self.db)
        self.assertEqual(ctx.exception.status, 404)

    def test_items_filter_by_programme_and_state(self):
        register_api.create_item(
            {"id": "a", "programme": "prog-a", "title": "A"}, self.db)
        register_api.create_item(
            {"id": "b", "programme": "prog-b", "title": "B"}, self.db)
        rows = register_api.items({"programme": "prog-a"}, self.db)
        self.assertEqual([i["id"] for i in rows["items"]], ["a"])
        rows = register_api.items({"state": "done"}, self.db)
        self.assertEqual(rows["items"], [])


if __name__ == "__main__":
    unittest.main()
