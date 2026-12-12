from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from paper_trackr.core import actions
from paper_trackr.summarizers.scitldr import backend, management


class ModelTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = root / "models/scitldr"
        self.source = root / "original.pt"
        self.source.write_bytes(b"test checkpoint")
        self.enterContext(patch.dict(os.environ, {"HOME": str(root)}, clear=True))
        self.enterContext(patch.object(backend, "MANAGED", self.target))
        self.enterContext(patch.object(management, "MANAGED", self.target))
        self.enterContext(patch.object(actions, "check_library", side_effect=AssertionError))
        self.stage = self.enterContext(patch.object(management, "stage_assets"))
        self.build = self.enterContext(patch.object(management, "build_environment"))
        self.smoke = self.enterContext(patch.object(management, "smoke_test"))

    def cli(self, *args):
        out = StringIO()
        with patch("sys.argv", ["paper-trackr", "models", *args]), redirect_stdout(out):
            actions.main()
        return out.getvalue()

    def install(self):
        return self.cli("install", "scitldr", "--checkpoint", str(self.source))

    def test_lifecycle_without_library_or_real_accounts(self):
        self.assertIn("not installed", self.cli("list"))
        self.assertIn("verified", self.install())
        self.assertIn("managed", self.cli("list"))
        self.assertIn("already installed", self.install())
        self.build.assert_called_once_with(self.target / "env")
        self.assertIn("verified", self.cli("doctor"))
        self.smoke.assert_called_with(self.target / "env/bin/python", self.target)
        self.assertEqual(self.smoke.call_count, 2)
        self.cli("remove", "scitldr")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), b"test checkpoint")

    def test_fresh_install_uses_public_checkpoint(self):
        self.cli("install", "scitldr")
        self.stage.assert_called_once_with(self.target, None, None,
                                           hub_repo="felipevzps/scitldr-bart-xsum-ao-fairseq")

    def test_existing_local_checkpoint_takes_priority(self):
        local = Path.home() / "scitldr/model" / management.CHECKPOINT
        local.parent.mkdir(parents=True)
        local.write_bytes(b"local")
        self.cli("install", "scitldr")
        self.stage.assert_called_once_with(self.target, local, None, hub_repo=None)

    def test_missing_explicit_checkpoint_never_downloads(self):
        with self.assertRaises(SystemExit):
            self.cli("install", "scitldr", "--checkpoint", str(self.source.with_suffix(".missing")))
        self.stage.assert_not_called()
        self.build.assert_not_called()

    def test_failed_install_has_no_active_runtime_and_can_retry(self):
        for mock, error in ((self.stage, ValueError("hash mismatch")),
                            (self.build, subprocess.CalledProcessError(1, "conda")),
                            (self.smoke, ValueError("inference failed"))):
            mock.side_effect = error
            with self.assertRaises(SystemExit):
                self.install()
            self.assertFalse(self.target.exists())
            self.assertTrue(self.source.exists())
            mock.side_effect = None
        self.install()
        self.assertTrue(backend.managed_ready())

    def test_refuse_unmanaged_directory(self):
        self.target.mkdir(parents=True)
        with self.assertRaises(SystemExit):
            self.install()
        with self.assertRaises(SystemExit):
            self.cli("remove", "scitldr")
        self.assertTrue(self.target.is_dir())

    def test_preserve_unexpected_files(self):
        self.install()
        extra = self.target / "extra"
        extra.touch()
        with self.assertRaises(SystemExit):
            self.cli("remove", "scitldr")
        self.assertTrue(extra.exists())

    def test_explicit_overrides_take_precedence(self):
        self.install()
        with patch.dict(os.environ, {"SCITLDR_PYTHON": "/custom/python", "SCITLDR_DIR": "/assets"}):
            self.cli("doctor", "scitldr")
            self.smoke.assert_called_with(Path("/custom/python"), Path("/assets"))

    def test_explicit_hub_overrides_default(self):
        self.cli("install", "scitldr", "--from-hub", "example/scitldr")
        self.stage.assert_called_once_with(self.target, None, None, hub_repo="example/scitldr")
        self.smoke.assert_called_once()

    def test_reject_mixed_sources(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            self.cli("install", "scitldr", "--checkpoint", str(self.source),
                     "--from-hub", "example/scitldr")
        self.stage.assert_not_called()

    def test_interruption_preserves_contents_and_does_not_run_external_model(self):
        self.target.mkdir(parents=True)
        keep = self.target / "unknown"
        keep.write_bytes(b"private")
        for data in (None, b"partial", b"\xff"):
            if data is not None:
                (self.target / ".ready").write_bytes(data)
            self.assertIn("incomplete", self.cli("list"))
            for action in ("doctor", "install", "remove"):
                with self.assertRaisesRegex(SystemExit, "Preserve it") as err:
                    self.cli(action, "scitldr")
                self.assertNotIn(str(self.target), str(err.exception))
                self.assertEqual(keep.read_bytes(), b"private")
        self.stage.assert_not_called()
        self.smoke.assert_not_called()

    def test_dangling_symlink_is_not_an_install_destination(self):
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(self.target.parent / "missing")
        with self.assertRaisesRegex(SystemExit, "symlinks"):
            self.install()
        self.assertTrue(self.target.is_symlink())
        self.stage.assert_not_called()
