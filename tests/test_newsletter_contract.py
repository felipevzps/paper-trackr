from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import requests

from paper_trackr.core import actions, db_utils, delivery, enrichment, mailer, newsletter, publications
from paper_trackr.core.pipeline import prepare_newsletter


class NewsletterContractTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = self.root / "database/articles.db"
        self.enterContext(patch.object(db_utils, "DB_FILE", path))
        self.enterContext(patch.object(db_utils, "HISTORY_FILE", path.with_name("history.csv")))
        db_utils.init_db()
        self.db = self.enterContext(closing(db_utils.open_library()))
        self.pre = dict(source="bioRxiv", title="First", date="2026-11-11", author="A",
                        abstract="Private abstract.", keyword=["sensitive"],
                        link="https://www.biorxiv.org/content/10.64898/12345v1")
        self.paper = dict(self.pre, title="Second", date="2025-06-01", source="PubMed",
                          link="https://pubmed.ncbi.nlm.nih.gov/77/", publication_types=["Journal Article"])
        self.readers = ["a@example.invalid", "b@example.invalid"]
        self.account = ("sender", "secret", [{"email": email} for email in self.readers])

    def test_read_only_contract_and_pending_publications(self):
        prepare_newsletter([self.pre, self.paper])
        with patch.object(publications, "lookup", return_value={
                "10.1234/a": ("A", None), "10.1234/b": ("B", "2026-09-02")}):
            publications.refresh(self.db, 1)
        with closing(sqlite3.connect(db_utils.DB_FILE.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            rows = db.execute("SELECT * FROM newsletter_v1").fetchall()
            self.assertEqual(len(rows), 2)
            self.assertNotIn("sensitive", str(rows))
            self.assertNotIn("Private abstract", str(rows))
            self.assertEqual(db.execute("SELECT pmid FROM newsletter_v1 WHERE id=2").fetchone(), ("77",))
            self.assertEqual(db.execute("""SELECT preprint_id,publication_id FROM newsletter_relations_v1
                                          ORDER BY id""").fetchall(), [(1, None), (1, None)])
            self.assertFalse(db.execute("SELECT * FROM newsletter_status_v1").fetchall())

    def test_enrich_by_exact_pmid_and_preserve_original(self):
        prepare_newsletter([dict(self.paper, publication_types=[])])
        before = self.db.execute("SELECT * FROM articles").fetchall()
        xml = ET.fromstring("""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>77</PMID>
            <Article><PublicationTypeList><PublicationType>Journal Article</PublicationType>
            </PublicationTypeList><Journal><Title>Journal</Title><ISSN>1234</ISSN></Journal></Article>
            </MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1234/A</ArticleId>
            </ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>""")
        with patch.object(enrichment.pubmed_request, "fetch_pubmed_metadata", return_value=xml) as get:
            self.assertEqual(enrichment.enrich(self.db, 1), (1, 1))
            self.assertEqual(enrichment.enrich(self.db, 1), (0, 0))
            get.assert_called_once_with(["77"])
        self.assertEqual(self.db.execute("SELECT * FROM articles").fetchall(), before)
        self.assertEqual(self.db.execute("""SELECT publication_type,doi,journal,peer_review_status
                         FROM newsletter_v1""").fetchone(), ("journal_article", "10.1234/a", "Journal", "unverified"))

    def test_wrong_pmid_is_rejected(self):
        prepare_newsletter([self.paper])
        xml = ET.fromstring("<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>88</PMID>"
                            "</MedlineCitation></PubmedArticle></PubmedArticleSet>")
        with patch.object(enrichment.pubmed_request, "fetch_pubmed_metadata", return_value=xml):
            with self.assertRaises(ValueError):
                enrichment.enrich(self.db, 10)
        self.assertEqual(self.db.execute("SELECT count(*) FROM metadata_checks").fetchone(), (0,))

    def test_retry_only_pending_and_order(self):
        prepare_newsletter([self.pre, self.paper], recipients=self.readers)
        send = Mock(side_effect=[SystemExit("authentication failed"), None, None])
        with self.assertRaises(SystemExit):
            delivery.deliver(self.account, "all", False, send)
        self.assertEqual([a["title"] for a in send.call_args.args[0]], ["Second", "First"])
        delivery.deliver(self.account, "all", False, send)
        delivery.deliver(self.account, "all", False, send)
        self.assertEqual([c.args[2] for c in send.call_args_list], self.readers + self.readers[:1])
        self.assertNotIn("example.invalid", str(self.db.execute("SELECT * FROM email_deliveries").fetchall()))

    def test_filter_and_uncertain_acceptance(self):
        prepare_newsletter([self.pre, self.paper], recipients=self.readers[:1], selection="journal_article")
        with patch.object(mailer.smtplib, "SMTP_SSL") as smtp:
            submit = smtp.return_value.__enter__.return_value.sendmail
            submit.side_effect = TimeoutError()
            with self.assertRaises(SystemExit):
                delivery.deliver(self.account, "journal_article", False, mailer.send_email)
            delivery.deliver(self.account, "all", False, mailer.send_email)
            self.assertEqual(submit.call_count, 1)
        self.assertEqual(self.db.execute("SELECT event_id,status FROM email_deliveries").fetchall(),
                         [(2, "uncertain")])

    def test_publication_notified_once_and_merged_with_article(self):
        prepare_newsletter([self.pre, dict(self.paper, doi="10.1234/a")],
                           recipients=self.readers, selection="journal_article")
        with patch.object(publications, "lookup", return_value={"10.1234/a": ("A", None)}):
            publications.refresh(self.db, 1)
        send = Mock()
        for _ in range(2):
            delivery.deliver(self.account, "journal_article", True, send)
        self.assertEqual(send.call_count, 2)
        story, = send.call_args.args[0]
        self.assertTrue(story["publication_notice"])
        self.assertEqual(story["title"], "Second")

    def test_run_states_and_exception(self):
        def state():
            return self.db.execute("SELECT status FROM newsletter_status_v1").fetchone()[0]
        for ok, errors, count, expected in [(1, 0, 1, "complete"), (1, 0, 0, "empty"),
                                             (1, 1, 0, "partial"), (0, 1, 0, "failed")]:
            with newsletter.collection() as run:
                self.assertEqual(state(), "running")
                run.count = count
                if ok:
                    run.record("PubMed", True)
                if errors:
                    run.record("EuropePMC", False)
            self.assertEqual(state(), expected)
        with self.assertRaises(ValueError), newsletter.collection():
            raise ValueError()
        self.assertEqual(state(), "failed")

    def test_partial_defers_email_and_html_until_complete(self):
        query = dict(sources=["bioRxiv", "PubMed"], keywords=[], authors=[])
        with (patch("sys.argv", ["paper-trackr", "--save_html"]),
              patch.object(actions, "load_search_queries", return_value=[query]),
              patch.object(actions, "search_pubmed", side_effect=[requests.Timeout(), []]),
              patch.object(actions, "search_biorxiv", return_value=[self.pre]),
              patch.object(actions.settings, "resolve", return_value=None),
              patch.object(actions, "get_email_config", return_value=self.account),
              patch.object(actions, "send_email") as send,
              patch.object(actions, "save_newsletter_html") as save):
            with self.assertRaises(SystemExit):
                actions.main()
            send.assert_not_called()
            save.assert_not_called()
            actions.main()
            self.assertEqual(send.call_count, 2)
            save.assert_called_once()
            self.assertEqual(save.call_args.args[0][0]["title"], "First")
        self.assertEqual(self.db.execute("SELECT status FROM collection_runs ORDER BY id").fetchall(),
                         [("partial",), ("empty",)])

    def test_publication_event_without_local_paper(self):
        prepare_newsletter([self.pre])
        with patch.object(publications, "lookup", return_value={"10.1234/a": ("New Journal", None)}):
            publications.refresh(self.db, 1)
        send = Mock()
        delivery.deliver(self.account, "preprint", True, send)
        delivery.deliver(self.account, "all", False, send)
        send.assert_not_called()
        delivery.deliver(self.account, "journal_article", True, send)
        story, = send.call_args.args[0]
        self.assertEqual(story["link"], "https://doi.org/10.1234/a")
        self.assertTrue(story["publication_notice"])

    def test_dry_run_does_not_enqueue(self):
        with (patch("sys.argv", ["paper-trackr", "--dry-run"]),
              patch.object(actions, "load_search_queries", return_value=[]),
              patch.object(actions, "run_search", return_value=[self.pre]),
              patch.object(actions.settings, "resolve", return_value=None),
              patch.object(actions, "get_email_config") as account):
            actions.main()
            account.assert_not_called()
        self.assertEqual(self.db.execute("SELECT count(*) FROM email_deliveries").fetchone(), (0,))

    def test_journal_failure_reported(self):
        query = dict(journals=["Nature"], sources=["EuropePMC"], keywords=[], authors=[])
        report = newsletter.Collection()
        with patch("paper_trackr.core.epmc_request._journal_page", side_effect=requests.Timeout()):
            actions.run_search([query], 1, 1, report=report)
        self.assertEqual(report.status, "failed")
        self.assertEqual(report.sources, {"EuropePMC": [0, 1]})

    def test_overlapping_collections_do_not_interleave(self):
        with newsletter.collection():
            with self.assertRaises((SystemExit, sqlite3.OperationalError)), newsletter.collection():
                self.fail("Concurrent collector started")
        self.assertEqual(self.db.execute("SELECT status FROM collection_runs").fetchall(), [("empty",)])
