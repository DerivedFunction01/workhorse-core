"""F-18 specimens: the messages reads page by keyset,
seeded past the bound, proving each pass and read
acts on exactly the standing form's set."""

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from dispatch import messages as msg
from dispatch.messages import lifecycle
import testsupport

NOW = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)


def iso(dt):
    return dt.isoformat()


class PagingCase(unittest.TestCase):
    PAGE = 7

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir('wb-page-'))
        self.addCleanup(testsupport.release, self.tmp)
        self.db = self.tmp / "messages.db"
        if self.PAGE:
            patch = mock.patch.object(
                lifecycle, "_PAGE_SIZE", self.PAGE)
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, **kw):
        kw.setdefault("author", "owner")
        kw.setdefault("body", "x")
        return msg.create_message(self.db, **kw)

    def backdate(self, mid, **fields):
        self.update("messages", mid, **fields)

    def update(self, table, row_id, **fields):
        conn = sqlite3.connect(str(self.db))
        try:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(
                f"UPDATE {table} SET {sets} WHERE id = ?",
                (*fields.values(), row_id))
            conn.commit()
        finally:
            conn.close()

    def state(self, mid):
        return msg.get_message(self.db, mid)["state"]


class TestCleanupPaging(PagingCase):
    def test_drafts_purged_across_pages(self):
        old, fresh = [], []
        for i in range(25):
            m = self.make(project_slug="a")
            if i % 3 == 2:
                self.backdate(m["id"], updated_at=iso(
                    NOW - timedelta(days=6)))
                fresh.append(m["id"])
            else:
                self.backdate(m["id"], updated_at=iso(
                    NOW - timedelta(days=8)))
                old.append(m["id"])
        counts = msg.cleanup(self.db, known_slugs=["a"],
                             now=NOW)
        self.assertEqual(counts["drafts_purged"], len(old))
        for mid in old:
            with self.assertRaises(msg.MessageError):
                msg.get_message(self.db, mid)
        for mid in fresh:
            self.assertEqual(self.state(mid), "draft")

    def test_done_and_archived_across_pages(self):
        old_done, fresh_done, old_arch = [], [], []
        for i in range(28):
            m = self.make(project_slug="a", send=True)
            msg.fetch_unacked(self.db, "a")
            if i % 2 == 0:
                msg.mark_done(self.db, m["id"])
                if len(old_done) < 10:
                    self.backdate(m["id"], done_at=iso(
                        NOW - timedelta(days=35)))
                    old_done.append(m["id"])
                else:
                    self.backdate(m["id"], done_at=iso(
                        NOW - timedelta(days=10)))
                    fresh_done.append(m["id"])
            else:
                msg.archive_message(self.db, m["id"])
                self.backdate(m["id"], archived_at=iso(
                    NOW - timedelta(days=100)))
                old_arch.append(m["id"])
        counts = msg.cleanup(self.db, known_slugs=["a"],
                             now=NOW)
        self.assertEqual(counts["done_archived"],
                         len(old_done))
        self.assertEqual(counts["archived_purged"],
                         len(old_arch))
        for mid in old_done:
            self.assertEqual(self.state(mid), "archived")
        for mid in fresh_done:
            self.assertEqual(self.state(mid), "done")
        for mid in old_arch:
            with self.assertRaises(msg.MessageError):
                msg.get_message(self.db, mid)

    def test_orphans_across_pages(self):
        ghost, kept = [], []
        for i in range(20):
            slug = "ghost" if i % 2 == 0 else "a"
            m = self.make(project_slug=slug, send=True)
            (ghost if slug == "ghost" else kept).append(
                m["id"])
        counts = msg.cleanup(self.db, known_slugs=["a"],
                             now=NOW)
        self.assertEqual(counts["orphans_archived"],
                         len(ghost))
        for mid in ghost:
            self.assertEqual(self.state(mid), "archived")
        for mid in kept:
            self.assertEqual(self.state(mid), "sent")

    def test_cap_counts_whole_projects(self):
        policy = {**msg.DEFAULT_POLICY, "per_project_cap": 4}
        groups = {}
        for slug in ("a", "b", None):
            made = []
            for i in range(9):
                m = self.make(project_slug=slug, send=True)
                made.append((m["id"], i))
            groups[slug] = made
        msg.fetch_unacked(self.db)
        archived, stayed = [], []
        for slug, made in groups.items():
            done_ids = []
            for pos, (mid, i) in enumerate(made):
                if i == 8 or i % 3 == 2:
                    continue
                msg.mark_done(self.db, mid)
                self.backdate(mid, done_at=iso(
                    NOW - timedelta(days=20 - pos)))
                done_ids.append(mid)
            archived.extend(done_ids[:5])
            stayed.extend(done_ids[5:])
        counts = msg.cleanup(
            self.db, known_slugs=["a", "b"], policy=policy,
            now=NOW)
        self.assertEqual(counts["cap_archived"],
                         len(archived))
        for mid in archived:
            self.assertEqual(self.state(mid), "archived")
        for mid in stayed:
            self.assertEqual(self.state(mid), "done")

    def test_outbox_pruned_across_pages(self):
        stale = []
        for i in range(20):
            self.make(project_slug="a", send=True)
            if i % 3 != 2:
                stale.append(i + 1)
        conn = sqlite3.connect(str(self.db))
        try:
            rows = conn.execute(
                "SELECT id FROM outbox ORDER BY id"
            ).fetchall()
            for pos, (oid,) in enumerate(rows):
                days = 100 if pos % 3 != 2 else 1
                conn.execute(
                    "UPDATE outbox SET at = ? WHERE id = ?",
                    (iso(NOW - timedelta(days=days)), oid))
            conn.commit()
        finally:
            conn.close()
        counts = msg.cleanup(self.db, known_slugs=["a"],
                             now=NOW)
        self.assertEqual(counts["outbox_pruned"],
                         len(stale))
        self.assertEqual(msg.store_stats(self.db)
                         ["outbox_rows"], 20 - len(stale))


class TestReadPaging(PagingCase):
    def test_fetch_unacked_across_pages(self):
        sent = []
        for i in range(30):
            if i % 3 == 2:
                self.make(project_slug="a")
                continue
            m = self.make(project_slug="a", send=True)
            sent.append(m["id"])
        out = msg.fetch_unacked(self.db, "a")
        self.assertEqual([m["id"] for m in out], sent)
        for mid in sent:
            self.assertEqual(self.state(mid),
                             "acknowledged")
        self.assertEqual(msg.fetch_unacked(self.db, "a"),
                         [])

    def test_list_messages_across_pages(self):
        sent, drafts = [], []
        for i in range(22):
            if i % 2 == 0:
                m = self.make(project_slug="a", send=True)
                sent.append(m["id"])
            else:
                m = self.make(project_slug="a")
                drafts.append(m["id"])
        self.backdate(sent[0], sent_at=iso(
            NOW - timedelta(days=30)))
        got = msg.list_messages(self.db, state="sent")
        self.assertEqual([m["id"] for m in got], sent)
        got = msg.list_messages(self.db)
        self.assertEqual([m["id"] for m in got],
                         sorted(sent + drafts))
        badged = msg.list_messages(self.db, state="sent",
                                   badge_days=14, now=NOW)
        self.assertTrue(badged[0]["awaiting_pickup"])
        self.assertFalse(badged[1]["awaiting_pickup"])


class TestStandingBound(PagingCase):
    PAGE = None

    def test_cleanup_past_the_real_page_size(self):
        self.make(project_slug="a")
        old = iso(NOW - timedelta(days=8))
        conn = sqlite3.connect(str(self.db))
        try:
            conn.executemany(
                "INSERT INTO messages (project_slug,"
                " author, body, state, created_at,"
                " updated_at) VALUES ('a', 'owner', 'x',"
                " 'draft', ?, ?)", [(old, old)] * 210)
            conn.commit()
        finally:
            conn.close()
        counts = msg.cleanup(self.db, known_slugs=["a"],
                             now=NOW)
        self.assertEqual(counts["drafts_purged"], 210)


if __name__ == "__main__":
    unittest.main()
