"""Exercise a newsletter without real searches, credentials, model downloads or SMTP."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from paper_trackr.core import actions, db_utils, mailer, email_renderer
from paper_trackr.summarizers.scitldr import settings


class CleanInstallTests(unittest.TestCase):
    def test_search_and_export_without_email_setup(self):
        from paper_trackr.core import configure_email

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            account = root / "config/accounts.yml"
            output = root / "newsletter.html"
            article = dict(title="Study", abstract="Complete abstract.", author=["Author"],
                           link="https://example.org/1", date="2026-01-01", keyword=["topic"])
            with (
                patch.object(db_utils, "DB_FILE", root / "database/articles.db"),
                patch.object(db_utils, "HISTORY_FILE", root / "history.csv"),
                patch.object(settings, "SETTINGS", root / "config/summaries.json"),
                patch.object(configure_email, "ACCOUNTS_FILE", account),
                patch.object(configure_email, "native_store", side_effect=AssertionError),
                patch.object(email_renderer, "NEWSLETTER_OUTPUT", output),
                patch.object(actions, "load_search_queries", return_value=[]),
                patch.object(actions, "run_search", return_value=[article]),
                patch.object(mailer.smtplib, "SMTP_SSL") as smtp,
                patch.object(sys, "argv", ["paper-trackr", "--days", "3", "--save_html"]),
            ):
                db_utils.init_db()
                actions.main()
                smtp.assert_not_called()
                self.assertFalse(account.exists())
                self.assertIn(article["abstract"], output.read_text())
                self.assertEqual(db_utils.get_articles_by_publication_date([1])[0]["title"], "Study")

    def test_newsletter_delivery_and_web_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = StringIO()
            output = root / "newsletter.html"
            article = dict(title="Test article", abstract="Scientific abstract.", author=["Researcher"],
                           link="https://example.org/paper", date="2026-01-01", keyword=["topic"])
            query = dict(keywords=["topic"], authors=[], sources=["PubMed"])
            secret = "private-" + "fixture-canary"
            sender, recipient = "sender@example.invalid", "reader@example.invalid"
            with (
                patch.object(db_utils, "DB_FILE", root / "database/articles.db"),
                patch.object(db_utils, "HISTORY_FILE", root / "history.csv"),
                patch.object(settings, "SETTINGS", root / "config/summaries.json"),
                patch.object(email_renderer, "NEWSLETTER_OUTPUT", output),
                patch.object(actions, "load_search_queries", return_value=[query]),
                patch.object(actions, "search_pubmed", return_value=[article]),
                patch.object(actions, "get_email_config", return_value=(sender, secret, [{"email": recipient}])),
                patch.object(mailer.smtplib, "SMTP_SSL") as smtp,
                patch("paper_trackr.summarizers.scitldr.backend.subprocess.run",
                      side_effect=FileNotFoundError(secret)),
                patch("socket.socket.connect", side_effect=AssertionError("unexpected network")),
                redirect_stdout(log), redirect_stderr(log),
            ):
                db_utils.init_db()
                with patch.object(sys, "argv", ["paper-trackr", "configure", "--tldr"]):
                    actions.main()
                with patch.object(sys, "argv", ["paper-trackr", "--save_html"]):
                    actions.main()
                    actions.main()
                delivery = smtp.return_value.__enter__.return_value.sendmail
                delivery.assert_called_once()
                page = output.read_text()
                self.assertIn(article["abstract"], page)
                self.assertNotIn(secret, delivery.call_args.args[2])
                for private in (secret, sender, recipient):
                    self.assertNotIn(private, page + log.getvalue())


if __name__ == "__main__":
    unittest.main()
