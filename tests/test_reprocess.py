from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from paper_trackr.core import actions, db_utils, reprocess, summary_store
from paper_trackr.summarizers.scitldr import settings
from paper_trackr.summarizers.scitldr.backend import SciTLDRSummarizer
from paper_trackr.core import schema


class ReprocessingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.root / "database/articles.db"
        self.csv = self.db.with_name("history.csv")
        self.live = self.root / "newsletter/live.html"
        self.preview = self.live.with_name("paper-trackr-2025-02-03.html")
        self.enterContext(patch.object(db_utils, "DB_FILE", self.db))
        self.enterContext(patch.object(db_utils, "HISTORY_FILE", self.csv))
        self.enterContext(patch.object(reprocess, "NEWSLETTER_OUTPUT", self.live))
        self.enterContext(patch.object(settings, "SETTINGS", self.root / "config/summaries.json"))
        for func in ("run_search", "load_search_queries", "send_email", "get_email_config"):
            self.enterContext(patch.object(actions, func, side_effect=AssertionError))
        self.model = self.enterContext(patch.object(SciTLDRSummarizer, "summarize"))
        db_utils.init_db()
        for i in range(1, 4):
            db_utils.save_article(f"Paper {i}", "Author", "test", f"Abstract {i}.",
                                  f"https://example.org/{i}", ["private-topic"],
                                  "2024-12-31", "Legacy." if i == 1 else None)
        self.sql("UPDATE articles SET date_added='2025-02-03 12:00:00' WHERE id<3")
        self.history = self.csv.read_bytes()

    def sql(self, statement):
        with closing(sqlite3.connect(self.db)) as db, db:
            return db.execute(statement).fetchall()

    def cli(self, *options):
        with patch("sys.argv", ["paper-trackr", "summaries", "--date", "2025-02-03", *options]):
            actions.main()

    def test_read_only_preview_has_no_topics_or_delivery(self):
        before = self.db.read_bytes()
        self.live.parent.mkdir(mode=0o700)
        self.live.write_text("live")
        self.cli("--html")
        self.model.assert_not_called()
        page = self.preview.read_text()
        self.assertIn("3 FEBRUARY 2025", page)
        self.assertIn("RESEARCH DIGEST", page)
        self.assertIn("31 Dec 2024", page)
        self.assertLess(page.index("Legacy."), page.index("Abstract 1."))
        self.assertNotIn("Paper 3", page)
        self.assertNotIn("private-topic", page)
        self.assertEqual(self.live.read_text(), "live")
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(self.history, self.csv.read_bytes())

    def test_missing_and_cache_invalidation(self):
        self.model.return_value = {2: "Result."}
        self.cli("--missing")
        self.model.assert_called_once_with({2: "Abstract 2."})
        self.sql("UPDATE articles SET tldr=NULL WHERE id=2")
        self.cli("--missing")
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual(self.sql("SELECT tldr FROM articles ORDER BY id"),
                         [("Legacy.",), ("Result.",), (None,)])
        self.sql("UPDATE articles SET tldr=NULL WHERE id=2")
        self.cli("--missing", "--tldr-beam", "3")
        self.assertEqual(self.model.call_count, 2)
        self.sql("UPDATE articles SET tldr=NULL, abstract='Changed.' WHERE id=2")
        self.cli("--missing")
        self.model.assert_called_with({2: "Changed."})
        self.assertEqual(self.sql("SELECT count(*) FROM summary_versions"), [(3,)])
        self.assertEqual(self.csv.read_bytes(), self.history)

    def test_regeneration_saves_prior_text_and_survives_backup(self):
        self.model.return_value = {1: "Fresh.", 2: "Saved."}
        self.cli("--regenerate", "--html")
        self.assertIn("Fresh.", self.preview.read_text())
        self.assertEqual(self.sql("SELECT previous_tldr FROM summary_versions WHERE article_id=1"),
                         [("Legacy.",)])
        schema.snapshot(self.db, self.csv, 1)
        snap, = (self.root / "backups").iterdir()
        with closing(sqlite3.connect(snap / "articles.db")) as db:
            self.assertEqual(db.execute("SELECT summary, previous_tldr FROM summary_versions "
                                        "WHERE article_id=1").fetchone(), ("Fresh.", "Legacy."))

    def test_concurrent_edit_and_failed_inference_keep_existing_text(self):
        def edit(_):
            self.sql("UPDATE articles SET abstract='Revised.' WHERE id=2")
            return {2: "Obsolete."}
        self.model.side_effect = edit
        with self.assertRaises(SystemExit):
            self.cli("--regenerate", "--html")
        self.assertEqual(self.sql("SELECT tldr FROM articles ORDER BY id"), [("Legacy.",), (None,), (None,)])
        self.assertEqual(self.sql("SELECT count(*) FROM summary_versions"), [(0,)])
        self.assertIn("Legacy.", self.preview.read_text())
        self.assertIn("Revised.", self.preview.read_text())

    def test_cache_write_failure_rolls_back_article_update(self):
        self.sql("CREATE TRIGGER fail_save BEFORE INSERT ON summary_versions BEGIN SELECT RAISE(ABORT, 'fail'); END")
        self.model.return_value = {1: "Replacement."}
        with self.assertRaises(SystemExit):
            self.cli("--regenerate")
        self.assertEqual(self.sql("SELECT tldr FROM articles WHERE id=1"), [("Legacy.",)])

    def test_revision_and_provider_are_part_of_cache_key(self):
        row = db_utils.get_articles_by_publication_date([2])[0]
        provider = SciTLDRSummarizer()
        self.model.return_value = {2: "Generated."}
        summary_store.update([row], provider)
        self.sql("UPDATE articles SET tldr=NULL WHERE id=2")
        name, revision, options = provider.cache_identity
        self.assertFalse(summary_store._lookup([row], ("other", revision, options)))
        self.assertFalse(summary_store._lookup([row], (name, "new", options)))
