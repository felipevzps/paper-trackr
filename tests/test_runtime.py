import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from paper_trackr.summarizers.scitldr import runtime, worker


class RuntimeTests(unittest.TestCase):
    def test_lock_files_require_hashes(self):
        header, *packages = runtime.CONDA_LOCK.read_text().splitlines()
        self.assertEqual(header, "@EXPLICIT")
        self.assertTrue(packages)
        for package in packages:
            self.assertRegex(package, r"^https://conda\.anaconda\.org/conda-forge/\S+#[a-f0-9]{64}$")
        pip = runtime.PIP_LOCK.read_text().splitlines()
        self.assertTrue(pip)
        for package in pip:
            self.assertRegex(package, r" --hash=sha256:[a-f0-9]{64}$")

    def test_bad_size_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "test.pt"
            file.write_bytes(b"bad")
            for size in (2, 3):
                with self.assertRaises(ValueError):
                    worker.verify_asset(file, (size, hashlib.sha256(b"new").hexdigest()))

    def test_copy_only_expected_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "original.pt"
            source.write_bytes(b"test")
            (base / "dict.txt").write_bytes(b"test")
            (base / "accounts.yml").write_bytes(b"private")
            info = (4, hashlib.sha256(b"test").hexdigest())
            assets = {"model/" + worker.CHECKPOINT: info, "SciTLDR-Data/dict.txt": info}
            dest = base / "dest"
            with patch.object(runtime, "ASSETS", assets), patch.object(worker, "ASSETS", assets):
                runtime.stage_assets(dest, source, base)
                with self.assertRaises(FileExistsError):
                    runtime.stage_assets(dest, source, base)
            self.assertEqual(source.read_bytes(), b"test")
            self.assertEqual({str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file()},
                             set(assets))

    def test_reduced_local_and_download_use_same_pinned_bytes(self):
        from io import BytesIO
        spec = (4, hashlib.sha256(b"good").hexdigest())
        name = "model/" + worker.CHECKPOINT
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(runtime, "ASSETS", {name: worker.ASSETS[name]}),
            patch.object(worker, "ASSETS", runtime.ASSETS),
            patch.object(runtime, "REDUCED", spec),
            patch.object(worker, "REDUCED", spec),
            patch.object(runtime, "urlopen", return_value=BytesIO(b"good")) as get,
        ):
            path = Path(tmp)
            runtime.stage_assets(path / "hub", None, None, hub_repo="example/scitldr")
            get.assert_called_once_with("https://huggingface.co/example/scitldr/resolve/main/" + worker.CHECKPOINT,
                                        timeout=120)
            runtime.stage_assets(path / "local", path / "hub" / name, None)
            worker.verify_assets(path / "local")
            (path / "local" / name).write_bytes(b"evil")
            with self.assertRaisesRegex(ValueError, "checksum"):
                worker.verify_assets(path / "local")

    def test_download_rejects_corruption_and_invalid_repository(self):
        from io import BytesIO
        spec = (4, hashlib.sha256(b"good").hexdigest())
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(runtime, "REDUCED", spec),
            patch.object(runtime, "urlopen") as get,
        ):
            for repo in ("../test", "https://example.org", "a/b?token", "a/b/c", ""):
                with self.assertRaises(ValueError):
                    runtime.open_checkpoint(repo)
            get.assert_not_called()
            for i, data in enumerate((b"fail", b"bad", b"large")):
                get.return_value = BytesIO(data)
                with self.assertRaises(ValueError):
                    runtime.stage_assets(Path(tmp) / str(i), None, None, hub_repo="example/scitldr")

    def test_default_download_pins_validated_revision(self):
        with patch.object(runtime, "urlopen") as get:
            runtime.open_checkpoint(runtime.DEFAULT_REPO)
        self.assertRegex(runtime.DEFAULT_REVISION, r"^[0-9a-f]{40}$")
        get.assert_called_once_with(
            f"https://huggingface.co/{runtime.DEFAULT_REPO}/resolve/{runtime.DEFAULT_REVISION}/{worker.CHECKPOINT}",
            timeout=120,
        )
