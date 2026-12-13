from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from paper_trackr.core import db_utils
from paper_trackr.core.pipeline import prepare_newsletter
from paper_trackr.core.renderer import generate_article_html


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
        self.assertEqual(generate_article_html(rows).count("tl;dr:"), 3)

    def test_keep_concurrent_summary(self):
        def summarize(abstracts):
            db_utils.save_summaries({1: "Saved while waiting."})
            return {1: "Late result."}

        rows = prepare_newsletter(self.articles[:1], Mock(summarize=summarize))
        self.assertEqual(rows[0]["tldr"], "Saved while waiting.")
