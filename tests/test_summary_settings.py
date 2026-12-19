import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from paper_trackr.core import actions
from paper_trackr.summarizers.scitldr import settings, worker


class SummarySettingsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = root / "config/summaries.json"
        self.enterContext(patch.object(settings, "SETTINGS", self.file))
        self.enterContext(patch.object(actions, "check_library"))
        self.enterContext(patch.object(actions.newsletter, "collection"))
        self.enterContext(patch.object(actions, "configure_email_accounts", side_effect=AssertionError))
        self.enterContext(patch.object(actions, "get_email_config", side_effect=AssertionError))
        self.enterContext(patch.object(actions, "load_search_queries", return_value=[]))
        self.enterContext(patch.object(actions, "run_search", return_value=[]))
        self.pipeline = self.enterContext(patch.object(actions, "prepare_newsletter", return_value=[]))

    def cli(self, *args):
        with patch("sys.argv", ["paper-trackr", *args]):
            actions.main()

    def test_opt_in_override_disable(self):
        self.cli("--dry-run")
        self.assertIsNone(self.pipeline.call_args.args[1])
        self.assertFalse(self.file.exists())
        self.cli("configure", "--tldr", "--tldr-device", "cpu", "--tldr-batch-size", "4")
        self.assertEqual(self.file.stat().st_mode & 0o077, 0)
        self.cli("--dry-run", "--tldr-beam", "3")
        self.assertEqual(self.pipeline.call_args.args[1].options,
                         dict(worker.DEFAULTS, device="cpu", batch_size=4, beam=3))
        self.cli("--no-tldr", "--dry-run")
        self.assertIsNone(self.pipeline.call_args.args[1])
        self.cli("--dry-run")
        self.assertEqual(self.pipeline.call_args.args[1].options["beam"], 2)
        self.cli("configure", "--no-tldr")
        self.assertFalse(settings.load()[0])
        self.cli("--tldr", "--dry-run")
        self.assertEqual(self.pipeline.call_args.args[1].options["batch_size"], 4)
        self.assertFalse(settings.load()[0])

    def test_invalid_override_or_mixed_email_flags_preserve_file(self):
        self.cli("configure", "--tldr")
        before = self.file.read_bytes()
        for invalid in (("--tldr-batch-size", "0"), ("--tldr-min-len", "60"),
                        ("--tldr-max-len", "97"), ("--tldr-lenpen", "nan"),
                        ("--tldr", "--check")):
            with self.subTest(invalid=invalid), patch("sys.stderr"), self.assertRaises(SystemExit):
                self.cli("configure", *invalid)
            self.assertEqual(self.file.read_bytes(), before)

    def test_corrupt_preferences_fail_closed_without_leaking_content(self):
        self.file.parent.mkdir()
        self.file.write_text('{"tldr":true,"secret":"private-canary"}')
        with patch("sys.stderr") as errors:
            self.cli("--dry-run")
            self.assertIsNone(self.pipeline.call_args.args[1])
            with self.assertRaises(SystemExit):
                self.cli("configure", "--tldr")
            self.assertNotIn("private-canary", str(errors.mock_calls))
        self.assertIn("private-canary", self.file.read_text())

    def test_worker_decodes_custom_batches_and_retries(self):
        model = Mock()
        model.sample.side_effect = [["Cut"], ["Done."], ["Also done."]]
        options = worker.validate(dict(batch_size=1, beam=3, min_len=5, max_len=50,
                                       retry_len=80, lenpen=1.5, no_repeat_ngram_size=2))
        rows = [{"id": 10, "abstract": "A"}, {"id": 11, "abstract": "B"}]
        self.assertEqual(worker.decode_requests(model, rows, options),
                         [{"id": 10, "text": "Done."}, {"id": 11, "text": "Also done."}])
        self.assertEqual([c.kwargs["max_len_b"] for c in model.sample.call_args_list], [50, 80, 50])
        model.sample.assert_called_with(["B"], beam=3, min_len=5, max_len_b=50,
                                        lenpen=1.5, no_repeat_ngram_size=2)

    def test_only_validated_options_reach_the_worker(self):
        with patch("paper_trackr.summarizers.scitldr.backend.subprocess.run") as run:
            run.return_value.stdout = '[{"id":3,"text":"Done."}]'
            actions.SciTLDRSummarizer(options={"batch_size": 2}).summarize({3: "Sample"})
            self.assertEqual(json.loads(run.call_args.args[0][-1]), dict(worker.DEFAULTS, batch_size=2))
            with self.assertRaises(ValueError):
                actions.SciTLDRSummarizer(options={"private": "canary"})
            self.assertEqual(run.call_count, 1)
