from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from paper_trackr.core import actions, db_utils, epmc_request, manage_query, pipeline


def paper(journal, number):
    return {"id": str(number), "title": f"Study {number}", "source": "MED",
            "firstPublicationDate": "2025-03-01", "abstractText": "A complete abstract.",
            "authorString": "An Author", "journalInfo": {"journal": {"issn": epmc_request.JOURNALS[journal]}}}


def page(*rows, cursor=None):
    response = Mock()
    response.json.return_value = {"resultList": {"result": list(rows)}, "nextCursorMark": cursor}
    return response


class JournalTests(unittest.TestCase):
    def test_add_repeatable_journal_filter_without_changing_existing_query(self):
        original = {"keywords": ["topic"], "authors": [], "sources": ["PubMed"]}
        with tempfile.TemporaryDirectory() as directory, patch.object(
            manage_query, "SEARCH_QUERIES_FILE", Path(directory) / "queries.yml"
        ), patch.object(actions, "check_library"), patch(
            "sys.argv", ["paper-trackr", "manage", "--add", "--journal", "Nature",
                         "--journal", "Nature Methods", "--journal", "Nature"]
        ), patch("builtins.input", side_effect=["y", "sample", ""]):
            manage_query.save_search_queries([original])
            with self.assertRaises(SystemExit) as result:
                actions.main()
            self.assertEqual(result.exception.code, 0)
            old, new = manage_query.load_search_queries()
            self.assertEqual(old, original)
            self.assertEqual(new["sources"], ["EuropePMC"])
            self.assertEqual(new["journals"], ["Nature", "Nature Methods"])

    @patch("paper_trackr.core.epmc_request.requests.get")
    def test_exact_journal_and_pagination(self, get):
        for journal, issn in epmc_request.JOURNALS.items():
            get.reset_mock()
            first = paper(journal, 1)
            get.side_effect = [page(None, {}, dict(first, abstractText=""), first, cursor="next"),
                               page(first, dict(first, journalInfo=None), paper(journal, 2), cursor="next")]
            results = epmc_request.search_journal(journal, ["topic"], ["Author"], 7, 3)
            self.assertEqual(get.call_count, 2)
            params = get.call_args.kwargs["params"]
            self.assertIn(f"ISSN:{issn}", params["query"])
            self.assertIn('AUTH:"Author"', params["query"])
            self.assertEqual(params["cursorMark"], "next")
            self.assertEqual([a["title"] for a in results], ["Study 1", "Study 2"])
            self.assertEqual(results[0]["journal"], journal)
            self.assertEqual(results[0]["source"], "EuropePMC")

    @patch("paper_trackr.core.epmc_request.requests.get")
    def test_outage_and_duplicate_pubmed_result(self, get):
        get.side_effect = [requests.HTTPError("hidden-query"), page(paper("Nature Methods", 1))]
        query = {"keywords": [], "authors": [], "sources": ["EuropePMC"],
                 "journals": ["Nature", "Nature Methods"]}
        with patch.object(actions, "search_epmc", side_effect=AssertionError):
            articles = actions.run_search([query], 10, 2)
        self.assertEqual(len(articles), 1)
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            db_utils, "DB_FILE", Path(tmp) / "db/articles.db"
        ), patch.object(db_utils, "HISTORY_FILE", Path(tmp) / "db/history.csv"):
            db_utils.init_db()
            duplicate = dict(articles[0], title="A different title", source="PubMed")
            del duplicate["journal"]
            rows = pipeline.prepare_newsletter(articles + [duplicate])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["source"], "Nature Methods (EuropePMC)")

    @patch("paper_trackr.core.epmc_request.time.sleep")
    @patch("paper_trackr.core.epmc_request.requests.get")
    def test_retry_transient_timeout_once(self, get, sleep):
        get.side_effect = [requests.Timeout(), page(paper("Nature", 1))]
        self.assertEqual(len(epmc_request.search_journal("Nature", [], [], 3, 1)), 1)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(1)

    @patch("paper_trackr.core.epmc_request.requests.get")
    def test_late_indexing_keeps_publication_date_and_skips_known_papers(self, get):
        known = dict(paper("Nature", 1), doi="10.1234/old")
        duplicate = dict(known, id="42", title="Updated title")
        late = dict(paper("Nature", 2), firstPublicationDate="2020-02-29")
        get.side_effect = [page(known, duplicate, cursor="next"), page(late), page(late)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            db_utils, "DB_FILE", Path(tmp) / "db/articles.db"
        ), patch.object(db_utils, "HISTORY_FILE", Path(tmp) / "db/history.csv"):
            db_utils.init_db()
            db_utils.save_article("First", "Author", "PubMed", "Abstract.",
                                  "https://pubmed.ncbi.nlm.nih.gov/1/", ["topic"])
            query = dict(journals=["Nature"], keywords=["topic"], authors=[], sources=["EuropePMC"])
            results = actions.run_search([query], 1, 1, accept_journal=db_utils.accept_journal_article)
            self.assertEqual([row["title"] for row in results], ["Study 2"])
            rows = pipeline.prepare_newsletter(results)
            self.assertEqual(rows[0]["publication_date"], "2020-02-29")
            self.assertEqual(actions.run_search([query], 1, 1,
                                                accept_journal=db_utils.accept_journal_article), [])
        search = get.call_args.kwargs["params"]["query"]
        self.assertIn("topic AND (FIRST_PDATE:[", search)
        self.assertIn(" OR FIRST_IDATE:[", search)
        self.assertNotIn("FIRST_IDATE", epmc_request.build_epmc_query(["topic"], [], 1))

    @patch("paper_trackr.core.epmc_request.requests.get")
    def test_skip_invalid_dates_ids_and_incomplete_abstracts_before_limit(self, get):
        row = paper("Nature", 1)
        get.return_value = page(dict(row, firstPublicationDate="2025-02-29"),
                                dict(row, firstPublicationDate="9999-12-31"),
                                dict(row, id=[]), dict(row, abstractText="Incomplete"),
                                paper("Nature", 2))
        results = epmc_request.search_journal("Nature", [], [], 1, 1,
            accept=lambda a: bool(db_utils.clean_and_validate_abstract(a["abstract"])))
        self.assertEqual([a["title"] for a in results], ["Study 2"])

    @patch("paper_trackr.core.epmc_request.requests.get")
    def test_late_abstract_then_correction_preserves_saved_record(self, get):
        from datetime import datetime

        first = paper("Nature", 1)
        get.side_effect = [page(dict(first, abstractText=None)), page(first),
                           page(dict(first, abstractText="Revised."))]
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            db_utils, "DB_FILE", Path(tmp) / "db/articles.db"
        ), patch.object(db_utils, "HISTORY_FILE", Path(tmp) / "db/history.csv"):
            db_utils.init_db()
            provider = Mock()
            provider.summarize.return_value = {1: "Summary."}

            def run():
                results = epmc_request.search_journal("Nature", [], [], 1, 1,
                                                      accept=db_utils.accept_journal_article)
                return pipeline.prepare_newsletter(results, provider)

            self.assertEqual(run(), [])
            provider.summarize.assert_not_called()
            with patch.object(epmc_request, "datetime", wraps=datetime) as clock:
                clock.today.return_value = datetime(2025, 3, 7)
                row, = run()
            self.assertIn("(UPDATE_DATE:[2025-03-06 TO 2025-03-07] AND "
                          "FIRST_IDATE:[2025-02-05 TO 2025-03-07])",
                          get.call_args.kwargs["params"]["query"])
            self.assertEqual((row["journal"], row["issn"], row["provider"]),
                             ("Nature", "0028-0836", "EuropePMC"))
            self.assertEqual(run(), [])
            provider.summarize.assert_called_once()
            self.assertEqual(db_utils.get_articles_by_publication_date([1]), [row])

    def test_unfiltered_sources_keep_labels_and_store_provider(self):
        from xml.etree import ElementTree
        from paper_trackr.core.pubmed_request import parse_pubmed_results

        record = paper("Nature", 1)
        record["journalInfo"]["journal"] = {"title": "Example", "essn": "1234-5678"}
        epmc = epmc_request.parse_epmc_results([record], [])
        xml = ElementTree.fromstring("""<root><PubmedArticle><MedlineCitation><PMID>2</PMID>
          <Article><Journal><Title>Sample</Title><ISSN>5678-1234</ISSN></Journal>
          <ArticleTitle>Another study</ArticleTitle><ArticleDate><Year>2024</Year></ArticleDate>
          <Abstract><AbstractText>Study.</AbstractText></Abstract></Article>
          </MedlineCitation></PubmedArticle></root>""")
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            db_utils, "DB_FILE", Path(tmp) / "db/articles.db"
        ), patch.object(db_utils, "HISTORY_FILE", Path(tmp) / "db/history.csv"):
            db_utils.init_db()
            rows = pipeline.prepare_newsletter(epmc + parse_pubmed_results(xml, []))
            self.assertEqual([(a["source"], a["provider"], a["journal"], a["issn"]) for a in rows],
                             [("MED", "EuropePMC", "Example", "1234-5678"),
                              ("PubMed", "PubMed", "Sample", "5678-1234")])
