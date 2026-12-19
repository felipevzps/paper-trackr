from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from paper_trackr.core import db_utils
from paper_trackr.core.pipeline import prepare_newsletter
from paper_trackr.core.email_renderer import render_email


class PipelineTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(db_utils, "DB_FILE", root / "db/articles.db"))
        self.enterContext(patch.object(db_utils, "HISTORY_FILE", root / "db/history.csv"))
        db_utils.init_db()
        self.articles = [
            dict(title=f"Paper {i}", abstract=f"Abstract {i}.", author=["Author"],
                 date=f"2025-01-0{i}", link=f"https://example.invalid/{i}", keyword=["private"])
            for i in range(1, 5)
        ]

    def test_provider_independent_id_association_and_deduplication(self):
        self.articles[1]["tldr"] = "Existing."
        provider = Mock()
        provider.summarize.return_value = {1: "First.", 2: "Overwrite.", 4: "Fourth.", 123: "Other."}
        rows = prepare_newsletter(self.articles, provider)
        provider.summarize.assert_called_once_with(
            {1: "Abstract 1.", 3: "Abstract 3.", 4: "Abstract 4."})
        self.assertEqual([(r["id"], r["tldr"]) for r in rows],
                         [(4, "Fourth."), (3, None), (2, "Existing."), (1, "First.")])
        self.assertEqual(prepare_newsletter(self.articles, provider), [])
        provider.summarize.assert_called_once()
        self.assertEqual(render_email(rows)[2].count("TL;DR"), 3)

    def test_email_prefers_journal_and_falls_back_to_source(self):
        self.articles[0].update(source="PubMed", journal="Science & Research")
        self.articles[1].update(source="MED", provider="EuropePMC", journal="Nature Methods")
        self.articles[2].update(source="bioRxiv")
        self.articles[3].update(source="PubMed", journal="   ")

        rows = prepare_newsletter(self.articles)
        html = render_email(rows)[2]

        self.assertIn(">Science &amp; Research", html)
        self.assertIn(">Nature Methods", html)
        self.assertIn(">bioRxiv", html)
        self.assertEqual(html.count(">PubMed"), 1)
        self.assertNotIn(">MED", html)

    def test_keep_concurrent_summary(self):
        def summarize(abstracts):
            db_utils.save_summaries({1: "Saved while waiting."})
            return {1: "Late result."}

        rows = prepare_newsletter(self.articles[:1], Mock(summarize=summarize))
        self.assertEqual(rows[0]["tldr"], "Saved while waiting.")

    def test_new_publications_are_classified_in_same_transaction(self):
        self.articles[0].update(source="PubMed", publication_types=["Journal Article"])
        self.articles[1].update(source="PPR", provider="EuropePMC")
        prepare_newsletter(self.articles[:2])
        with closing(db_utils.open_library()) as db:
            self.assertEqual(db.execute("""SELECT article_id, publication_type, published_at
                FROM article_classification ORDER BY article_id""").fetchall(),
                [(1, "journal_article", "2025-01-01"), (2, "preprint", "2025-01-02")])
