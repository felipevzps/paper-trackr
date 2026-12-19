from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import requests

from paper_trackr.core import actions, db_utils, publications
from paper_trackr.core.identifiers import normalize_doi

PRE = "10.1101/793471"
PUB = "10.1111/1462-2920.14968"
PAIR = dict(preprint_doi=PRE, published_doi=PUB, preprint_platform="bioRxiv",
            published_journal="Environmental Microbiology", published_date="2020-03-02")


class PublicationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(db_utils, "DB_FILE", root / "db/articles.db"))
        self.enterContext(patch.object(db_utils, "HISTORY_FILE", root / "db/history.csv"))
        self.get = self.enterContext(patch.object(publications.requests, "get"))
        self.enterContext(patch.object(publications.time, "sleep"))
        self.get.return_value.json.return_value = {"collection": [PAIR]}
        db_utils.init_db()
        self.db = self.enterContext(closing(db_utils.open_library()))

    def preprint(self, doi=PRE, version=1):
        return db_utils.save_article("Same title", "A", "bioRxiv", "First.",
                                     f"https://www.biorxiv.org/content/{doi}v{version}?rss=1", [])

    def journal(self, doi=PUB):
        return db_utils.save_article("Same title", "A", "PubMed", "Second.",
                                     "https://pubmed.ncbi.nlm.nih.gov/1/", [], doi=doi,
                                     publication_types=["Journal Article"])

    def links(self):
        return self.db.execute("""SELECT article_id, related_article_id, published_doi,
            detected_at, evidence_url FROM article_relations ORDER BY id""").fetchall()

    def test_publication_first_and_recheck(self):
        key, pre = self.journal(), self.preprint()
        self.assertIsNone(self.preprint(version=2))
        self.assertEqual(publications.refresh(self.db, 1), (1, 1, 0))
        link, = self.links()
        self.assertEqual(link[:3], (key, pre, PUB))
        self.assertEqual(link[4], publications.ENDPOINT + PRE)
        self.assertEqual(publications.refresh(self.db, 1), (0, 0, 0))
        self.get.assert_called_once_with(publications.ENDPOINT + PRE, timeout=20)
        with self.db:
            self.db.execute("UPDATE publication_checks SET last_attempt=NULL")
        self.assertEqual(publications.refresh(self.db, 1), (1, 0, 0))
        self.assertEqual(self.links(), [link])

    def test_pending_evidence_and_late_doi(self):
        pre = self.preprint()
        publications.refresh(self.db, 1)
        before, = self.links()
        self.assertEqual(before[:3], (None, pre, PUB))
        key = self.journal(None)
        self.assertIsNotNone(key)
        self.assertEqual(self.links(), [before])
        self.assertIsNone(self.journal())
        self.assertEqual(self.links(), [(key, *before[1:])])

    def test_different_publications_and_multiple_versions(self):
        pre = self.preprint()
        row = {"biorxiv_doi": PRE, "published_doi": "10.1234/other"}
        self.get.return_value.json.return_value = {"collection": [PAIR, PAIR, row]}
        self.assertEqual(publications.refresh(self.db, 1), (1, 2, 0))
        key = self.journal()
        self.assertEqual([item[:3] for item in self.links()], [(key, pre, PUB), (None, pre, "10.1234/other")])

    def test_bad_evidence(self):
        for row in [dict(PAIR, preprint_doi="10.1101/2"), dict(PAIR, published_doi=PRE),
                    dict(PAIR, preprint_platform="other"), {}, dict(PAIR, published_doi=None)]:
            self.get.return_value.json.return_value = {"collection": [PAIR, row]}
            with self.assertRaises(ValueError):
                publications.lookup(PRE)

    def test_rotates_after_timeout_and_empty_is_success(self):
        self.preprint()
        self.preprint("10.64898/2025.12.12.123456")
        self.get.side_effect = requests.Timeout()
        self.assertEqual(publications.refresh(self.db, 1), (0, 0, 1))
        self.get.side_effect = None
        self.get.return_value.json.return_value = {
            "messages": [{"status": "no articles found for published version"}], "collection": []}
        self.assertEqual(publications.refresh(self.db, 1), (1, 0, 0))
        self.assertEqual(self.links(), [])
        self.assertEqual(self.db.execute("SELECT COUNT(last_success) FROM publication_checks").fetchone(), (1,))

    def test_malformed_or_missing_doi(self):
        self.assertEqual(normalize_doi("https://www.biorxiv.org/content/10.1101/10.64898/2025.11.30.691399v1?rss=1"),
                         "10.64898/2025.11.30.691399")
        self.preprint("invalid")
        self.assertEqual(publications.refresh(self.db, 1), (0, 0, 0))
        self.get.assert_not_called()

    def test_command_does_not_send_email(self):
        self.preprint()
        with patch("sys.argv", ["paper-trackr", "publications", "--batch-size", "1"]), \
                patch.object(actions, "send_email") as email, patch.object(actions, "run_search") as search:
            actions.main()
            email.assert_not_called()
            search.assert_not_called()
        self.assertEqual(len(self.links()), 1)

    def test_rate_limit_leaves_remaining_work_eligible(self):
        self.preprint()
        self.preprint("10.1101/555555")
        response = requests.Response()
        response.status_code = 429
        self.get.side_effect = requests.HTTPError(response=response)
        self.assertEqual(publications.refresh(self.db, 2), (0, 0, 1))
        self.assertEqual(self.get.call_count, 1)
        self.assertEqual(self.db.execute("SELECT count(last_attempt) FROM publication_checks").fetchone(), (1,))

    def test_migration_preserves_historical_null_identifier(self):
        link = "https://www.biorxiv.org/content/10.64898/2025.12.12.123456v2?rss=1"
        with self.db:
            self.db.execute("INSERT INTO articles(id,source,link) VALUES(99,'bioRxiv',?)", (link,))
            self.db.execute("INSERT INTO article_identifiers VALUES(99,NULL,?)", (link,))
            self.db.execute("""INSERT INTO article_classification
                (article_id,publication_type,peer_review_status,classification_source)
                VALUES(99,'preprint','unverified','bioRxiv')""")
            publications.migrate(self.db)
            publications.migrate(self.db)
        self.assertEqual(self.db.execute("SELECT doi FROM article_identifiers").fetchall(), [(None,)])
        self.assertEqual(self.db.execute("SELECT preprint_doi FROM publication_checks").fetchall(),
                         [("10.64898/2025.12.12.123456",)])
        self.assertIsNone(self.preprint("10.64898/2025.12.12.123456"))

    def test_invalid_status_is_not_a_success(self):
        self.preprint()
        self.get.return_value.json.return_value = {"messages": [{"status": "error"}], "collection": [PAIR]}
        self.assertEqual(publications.refresh(self.db, 1), (0, 0, 1))
        self.assertEqual(self.links(), [])
