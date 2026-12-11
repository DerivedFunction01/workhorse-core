"""S1 gate tests: the work register store and writer.

The plan's §2 mechanics, each pinned: autoinit on a
missing DB, program space auto-create, validated
transitions, blocked_verified's citation requirement,
the claim compare-and-swap (one winner, prereq guard),
succession's ready event on close, and the audit
events riding every write. Offline, isolated,
temp-dir only.
"""
import tempfile
import unittest
from pathlib import Path

from lib import register as reg


class RegisterCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "state" / "register.db"

    def tearDown(self):
        self.tmp.cleanup()

    def create(self, item_id="row-1", programme="prog-a", **kw):
        payload = {"id": item_id, "programme": programme,
                   "title": f"Item {item_id}"}
        payload.update(kw)
        return reg.create_item(self.db, payload, actor="test")


class AutoinitTests(RegisterCase):
    def test_missing_db_answers_empty(self):
        self.assertFalse(self.db.exists())
        self.assertEqual(reg.list_programmes(self.db), [])
        self.assertEqual(reg.list_items(self.db), [])
        self.assertTrue(self.db.exists())

    def test_programme_space_autocreates_on_write(self):
        self.create()
        programmes = reg.list_programmes(self.db)
        self.assertEqual([p["slug"] for p in programmes], ["prog-a"])
        self.assertEqual(programmes[0]["open"], 1)
        self.assertEqual(programmes[0]["ready"], 1)

    def test_ensure_programme_idempotent(self):
        reg.ensure_programme(self.db, "prog-a")
        reg.ensure_programme(self.db, "prog-a")
        self.assertEqual(len(reg.list_programmes(self.db)), 1)


class CreateTests(RegisterCase):
    def test_explicit_id_collision_refuses(self):
        self.create()
        with self.assertRaises(reg.RegisterError) as ctx:
            self.create()
        self.assertEqual(ctx.exception.status, 409)

    def test_missing_prereq_refuses(self):
        with self.assertRaises(reg.RegisterError) as ctx:
            self.create(prereq_ids=["ghost"])
        self.assertEqual(ctx.exception.status, 400)

    def test_minted_id_form(self):
        item = reg.create_item(
            self.db, {"programme": "prog-a", "title": "Minted"},
            actor="test")
        self.assertTrue(item["id"].startswith("reg-"))
        self.assertEqual(item["state"], "ready")
        self.assertTrue(item["claimable"])


class ClaimTests(RegisterCase):
    def test_claim_cas_one_winner(self):
        self.create()
        won = reg.claim(self.db, "row-1", "lane-a", actor="lane-a")
        self.assertEqual(won["state"], "claimed")
        self.assertEqual(won["claim_lane"], "lane-a")
        with self.assertRaises(reg.RegisterError) as ctx:
            reg.claim(self.db, "row-1", "lane-b", actor="lane-b")
        self.assertEqual(ctx.exception.status, 409)

    def test_prereq_guard_blocks_claim(self):
        self.create("base")
        self.create("dep", prereq_ids=["base"])
        dep = reg.get_item(self.db, "dep")
        self.assertFalse(dep["claimable"])
        with self.assertRaises(reg.RegisterError) as ctx:
            reg.claim(self.db, "dep", "lane-a", actor="lane-a")
        self.assertEqual(ctx.exception.status, 409)

    def test_succession_ready_event_on_close(self):
        self.create("base")
        self.create("dep", prereq_ids=["base"])
        reg.claim(self.db, "base", "lane-a", actor="lane-a")
        reg.checkpoint(self.db, "base", actor="lane-a",
                       checkpoint_due="2026-12-02T12:00:00+00:00")
        reg.transition(self.db, "base", "done", actor="lane-a",
                       evidence_ref="run:1")
        dep = reg.get_item(self.db, "dep")
        self.assertTrue(dep["claimable"])
        kinds = [e["kind"] for e in reg.list_events(self.db, "dep")]
        self.assertEqual(kinds, ["created", "ready"])
        claimed = reg.claim(self.db, "dep", "lane-b", actor="lane-b")
        self.assertEqual(claimed["state"], "claimed")


class TransitionTests(RegisterCase):
    def test_illegal_transition_refuses(self):
        self.create()
        with self.assertRaises(reg.RegisterError) as ctx:
            reg.transition(self.db, "row-1", "done", actor="test")
        self.assertEqual(ctx.exception.status, 409)

    def test_blocked_verified_requires_citation(self):
        self.create()
        reg.claim(self.db, "row-1", "lane-a", actor="lane-a")
        with self.assertRaises(reg.RegisterError) as ctx:
            reg.transition(self.db, "row-1", "blocked_verified",
                           actor="lane-a")
        self.assertEqual(ctx.exception.status, 400)
        blocked = reg.transition(
            self.db, "row-1", "blocked_verified", actor="lane-a",
            citation="owner message 2026-12-02: hold this row")
        self.assertEqual(blocked["state"], "blocked_verified")
        events = reg.list_events(self.db, "row-1")
        self.assertEqual(
            events[-1]["detail"]["citation"],
            "owner message 2026-12-02: hold this row")

    def test_checkpoint_needs_claim(self):
        self.create()
        with self.assertRaises(reg.RegisterError) as ctx:
            reg.checkpoint(self.db, "row-1", actor="lane-a")
        self.assertEqual(ctx.exception.status, 409)

    def test_done_stamps_closed_and_counts(self):
        self.create()
        reg.claim(self.db, "row-1", "lane-a", actor="lane-a")
        done = reg.transition(self.db, "row-1", "done", actor="lane-a")
        self.assertIsNotNone(done["closed_at"])
        counts = reg.list_programmes(self.db)[0]["counts"]
        self.assertEqual(counts["done"], 1)
        self.assertEqual(reg.list_programmes(self.db)[0]["open"], 0)

    def test_defer_and_release_round_trip(self):
        self.create()
        reg.transition(self.db, "row-1", "deferred", actor="test")
        back = reg.transition(self.db, "row-1", "ready", actor="test")
        self.assertEqual(back["state"], "ready")
        self.assertTrue(back["claimable"])


if __name__ == "__main__":
    unittest.main()
