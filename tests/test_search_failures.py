import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import requests

from paper_trackr.core.actions import run_search


def response(body, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = body
    return result


def query(*sources):
    return {"keywords": ["private-term"], "authors": [], "sources": sources}


RSS = b'<rss version="2.0"><channel><item><title>First</title></item></channel></rss>'
PMC = b'{"resultList":{"result":[{"title":"Last","source":"MED"}]}}'


@patch("requests.get")
class SearchFailureTests(unittest.TestCase):
    def test_empty_json_keeps_previous_results_and_next_query(self, get):
        get.side_effect = [response(RSS), response(b""), response(PMC)]
        with redirect_stdout(io.StringIO()) as log:
            rows = run_search([query("bioRxiv", "EuropePMC"), query("EuropePMC")], 10, 1)
        self.assertEqual([a["title"] for a in rows], ["First", "Last"])
        self.assertIn("EuropePMC unavailable (JSONDecodeError, HTTP 200)", log.getvalue())
        self.assertNotIn("private-term", log.getvalue())
        self.assertEqual(get.call_count, 3)

    def test_timeout_and_http_error_keep_next_source(self, get):
        get.side_effect = [requests.Timeout("private-term"), response(b"<html>", 503), response(PMC)]
        with redirect_stdout(io.StringIO()) as log:
            rows = run_search([query("bioRxiv", "PubMed", "EuropePMC")], 10, 1)
        self.assertEqual([a["title"] for a in rows], ["Last"])
        self.assertIn("bioRxiv unavailable (Timeout)", log.getvalue())
        self.assertIn("PubMed unavailable (HTTPError, HTTP 503)", log.getvalue())
        self.assertNotIn("private-term", log.getvalue())

    def test_invalid_feed_xml_and_json_structure(self, get):
        get.side_effect = [response(b"not RSS"), response(b'{"esearchresult":{"idlist":["1"]}}'),
                           response(b"<broken"), response(b'{"resultList":null}')]
        with redirect_stdout(io.StringIO()) as log:
            rows = run_search([query("bioRxiv", "PubMed", "EuropePMC")], 10, 1)
        self.assertEqual(rows, [])
        self.assertEqual(log.getvalue().count("[WARNING]"), 3)
        self.assertEqual(get.call_count, 4)
        for call in get.call_args_list:
            self.assertEqual(call.kwargs["timeout"], 20)
