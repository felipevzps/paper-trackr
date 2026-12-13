from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from paper_trackr.core import db_utils, schema
from paper_trackr.core.epmc_request import parse_epmc_results
from paper_trackr.core.identifiers import normalize_doi
from paper_trackr.core.pipeline import prepare_newsletter
from paper_trackr.core.pubmed_request import parse_pubmed_results


class IdentifierTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(db_utils, "DB_FILE", root / "db/articles.db"))
        self.enterContext(patch.object(db_utils, "HISTORY_FILE", root / "db/history.csv"))
        db_utils.init_db()

    def save(self, link, doi=None, title="Study"):
        return db_utils.save_article(title, "Author", "test", "Abstract.", link,
                                     ["test"], tldr="Summary.", doi=doi)

    def test_formats(self):
        for value in (" DOI:10.1234/A(B) ", "https://dx.doi.org/10.1234/A%28B%29?ref=x#part"):
            self.assertEqual(normalize_doi(value), "10.1234/a(b)")
        for value in ("https://example.org/10.1234/id", None, 123, "10.1234/a b",
                      "10.12/id", "https://[", "https://doi.org/10.1234/%FF"):
            self.assertIsNone(normalize_doi(value))

    def test_sources_share_one_summary(self):
        root = ET.fromstring("""<root><PubmedArticle><MedlineCitation><PMID>123</PMID>
          <Article><ArticleTitle>Original</ArticleTitle><Abstract><AbstractText>Abstract.</AbstractText></Abstract>
          <ArticleDate><Year>2026</Year></ArticleDate>
          <ELocationID EIdType="doi">10.1234/fallback</ELocationID></Article></MedlineCitation>
          <PubmedData><ArticleIdList><ArticleId IdType="doi">10.1234/ABC</ArticleId>
          </ArticleIdList></PubmedData></PubmedArticle></root>""")
        papers = parse_pubmed_results(root, ["test"])
        papers += parse_epmc_results([dict(source="PMC", id="PMC456", title="Updated",
                                           abstractText="New.", doi="doi:10.1234/abc")], ["test"])
        provider = Mock()
        provider.summarize.return_value = {1: "Summary."}
        self.assertEqual(len(prepare_newsletter(papers, provider)), 1)
        self.assertEqual(prepare_newsletter(papers[::-1], provider), [])
        provider.summarize.assert_called_once_with({1: "Abstract."})
        root.find(".//ArticleId").text = "invalid"
        self.assertEqual(parse_pubmed_results(root, [])[0]["doi"], "10.1234/fallback")

    def test_late_doi_learned_by_pmid(self):
        self.save("http://www.ncbi.nlm.nih.gov/pubmed/123")
        self.assertIsNone(self.save("https://pubmed.ncbi.nlm.nih.gov/123/?x", "10.1234/a", "New"))
        self.assertIsNone(self.save("https://doi.org/10.1234/a", title="Third"))
        self.assertEqual(self.save("https://doi.org/10.1234/b"), 2)

    def test_existing_duplicates_and_summaries_survive_upgrade(self):
        self.save("https://www.biorxiv.org/content/10.1101/2025.01.02.12345v1")
        self.save("https://example.org/2", title="Other")
        with closing(db_utils.open_library()) as db, db:
            db.execute("DROP TABLE article_identifiers")
            db.execute("UPDATE articles SET link='https://doi.org/10.1101/2025.01.02.12345' WHERE id=2")
            db.execute("PRAGMA user_version=1")
            before = schema.fingerprint(db)
        history = db_utils.HISTORY_FILE.read_bytes()
        db_utils.check_library()
        self.assertIsNone(self.save("https://example.org/3", "10.1101/2025.01.02.12345", "Later"))
        with closing(db_utils.open_library()) as db:
            self.assertEqual(before, schema.fingerprint(db))
            self.assertEqual(db.execute("SELECT count(doi) FROM article_identifiers").fetchone(), (2,))
        self.assertEqual(history, db_utils.HISTORY_FILE.read_bytes())

    def test_concurrent_insert(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda i: self.save(f"https://example.org/{i}",
                                                        "10.1234/a", str(i)), range(2)))
        self.assertCountEqual(results, [1, None])
        self.assertEqual(len(db_utils.HISTORY_FILE.read_text().splitlines()), 2)

    def test_dates_retain_precision_and_local_calendar_day(self):
        from paper_trackr.core.identifiers import publication_date

        for raw, expected in [("2024-2-9", "2024-02-09"), ("2024-3", "2024-03"),
                              ("2025", "2025"), ("2025-02-29", None), ("", None),
                              ("Tue, 01 Apr 2025 00:00:00 +0300", "2025-04-01"),
                              ("2024-02-29T23:59:00-03:00", "2024-02-29")]:
            self.assertEqual(publication_date(raw), expected)

    def test_repository_links_and_legacy_pmc_lookup(self):
        from paper_trackr.core.identifiers import article_url

        old = "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC123/"
        self.save(old)
        current = article_url(old + "?ref=a")
        self.assertEqual(current, "https://pmc.ncbi.nlm.nih.gov/articles/PMC123/")
        self.assertIsNone(self.save(current, title="Other"))
        self.assertEqual(article_url("http://dx.doi.org/10.1234/A%23B?x"),
                         "https://doi.org/10.1234/a%23b")
        for link in ("javascript:alert(1)", "file:///tmp", "https://user@host/", "https://["):
            self.assertIsNone(article_url(link))
