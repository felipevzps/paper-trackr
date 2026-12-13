import json
import unittest
from unittest.mock import Mock, patch

from paper_trackr.core.generate_tldr import run_scitldr_inference
from paper_trackr.summarizers.scitldr.worker import decode, decode_requests
from paper_trackr.summarizers.scitldr.backend import SciTLDRSummarizer


class SciTLDRTests(unittest.TestCase):
    def test_retry_only_incomplete(self):
        bart = Mock()
        bart.sample.side_effect = [["Done.", "Cut", "Missing"], ["Finished.", "Still cut"]]
        self.assertEqual(decode(bart, ["a", "b", "c"]), ["Done.", "Finished.", ""])
        first, retry = bart.sample.call_args_list
        self.assertEqual(first.kwargs, dict(beam=2, lenpen=1, max_len_b=60,
                                           min_len=10, no_repeat_ngram_size=3))
        self.assertEqual(retry.args, (["b", "c"],))
        self.assertEqual(retry.kwargs, dict(first.kwargs, max_len_b=96))

    @patch("paper_trackr.summarizers.scitldr.backend.subprocess.run")
    @patch.dict("os.environ", {"PRIVATE_CANARY": "sensitive", "SCITLDR_DIR": "/example"})
    def test_keep_article_order(self, run):
        rows = [dict(abstract="A"), dict(abstract="B", tldr="Existing."), {},
                dict(abstract="C")]
        run.return_value.stdout = '[{"id":3,"text":"Last."},{"id":0,"text":"First."}]'
        run_scitldr_inference(rows)
        self.assertNotIn("PRIVATE_CANARY", run.call_args.kwargs["env"])
        self.assertEqual(run.call_args.kwargs["env"]["SCITLDR_DIR"], "/example")
        self.assertEqual(json.loads(run.call_args.kwargs["input"]),
                         [{"id": 0, "abstract": "A"}, {"id": 3, "abstract": "C"}])
        self.assertEqual([a.get("tldr") for a in rows], ["First.", "Existing.", None, "Last."])

    @patch("paper_trackr.summarizers.scitldr.backend.subprocess.run")
    def test_invalid_batch(self, run):
        run.return_value.stdout = '["Only one."]'
        rows = [dict(abstract="A"), dict(abstract="B")]
        run_scitldr_inference(rows)
        self.assertFalse(any("tldr" in row for row in rows))

    @patch("paper_trackr.summarizers.scitldr.backend.subprocess.run")
    def test_partial_unordered_and_ambiguous_results(self, run):
        run.return_value.stdout = json.dumps([
            {"id": 12, "text": "  Valid.  "}, {"id": 81, "text": "Duplicate."},
            {"id": 81, "text": "Other."}, {"id": True, "text": "Bool."},
            {"id": 99, "text": "Unknown."}, {"id": 25, "text": 7}, None,
        ])
        self.assertEqual(SciTLDRSummarizer().summarize(
            {81: "A", 12: "B", 1: "C", 25: "D", 50: "Missing"}), {12: "Valid."})

    @patch("paper_trackr.summarizers.scitldr.backend.subprocess.run")
    def test_malformed_output(self, run):
        for payload in ("invalid JSON", "{}", "null", '["Legacy response."]'):
            with self.subTest(payload=payload):
                run.return_value.stdout = payload
                self.assertEqual(SciTLDRSummarizer().summarize({93: "Test."}), {})

    def test_failed_batch_does_not_shift_later_ids(self):
        bart = Mock()
        bart.sample.side_effect = [RuntimeError(), ["Complete.", "Cut"], ValueError()]
        requests = [{"id": 200 + i, "abstract": "Document."} for i in range(34)]
        self.assertEqual(decode_requests(bart, requests), [{"id": 232, "text": "Complete."}])
