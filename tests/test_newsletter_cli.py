"""Exercise --tldr without using live feeds, SMTP or a model download."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from paper_trackr.core import actions, db_utils, email_renderer


class NewsletterTests(unittest.TestCase):
    def run_newsletter(self, enabled=True, error=None):
        article = dict(title="Paper", abstract="Original abstract.", author=["Author"],
                       link="https://example.org/paper", date="2026-01-01", keyword=["test"])
        argv = ["paper-trackr", "--dry-run", "--save_html"]
        if enabled:
            argv.append("--tldr")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "newsletter.html"
            with (
                patch("sys.argv", argv),
                patch("paper_trackr.summarizers.scitldr.settings.SETTINGS", root / "summaries.json"),
                patch.object(actions, "load_search_queries", return_value=[]),
                patch.object(actions, "run_search", return_value=[article]),
                patch.object(actions, "send_email") as send,
                patch.object(db_utils, "DB_FILE", root / "db" / "articles.db"),
                patch.object(db_utils, "HISTORY_FILE", root / "history.csv"),
                patch.object(email_renderer, "NEWSLETTER_OUTPUT", output),
                patch("paper_trackr.summarizers.scitldr.backend.subprocess.run", side_effect=error) as run,
            ):
                run.return_value.stdout = '[{"id":1,"text":"A & B."}]'
                db_utils.init_db()
                actions.main()
                send.assert_not_called()
                self.assertEqual(run.call_count, int(enabled))
                row, = db_utils.get_articles_by_publication_date([1])
                return row["tldr"], output.read_text(encoding="utf-8")

    def test_save_summary_and_escape_html(self):
        summary, html = self.run_newsletter()
        self.assertEqual(summary, "A & B.")
        self.assertLess(html.index("A &amp; B."), html.index("Original abstract."))

    def test_worker_failure_keeps_abstract(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("worker", 1)):
            with self.subTest(error=error):
                summary, html = self.run_newsletter(error=error)
                self.assertIsNone(summary)
                self.assertNotIn("tl;dr", html.lower())
                self.assertIn("Original abstract.", html)

    def test_disabled_by_default(self):
        summary, html = self.run_newsletter(enabled=False)
        self.assertIsNone(summary)
        self.assertIn("Original abstract.", html)
