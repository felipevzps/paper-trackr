import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from paper_trackr.config.global_settings import write_private



class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "new"
        self.env = {"HOME": str(self.root), "PAPER_TRACKR_HOME": str(self.home),
                    "PATH": os.environ.get("PATH", "")}

    def run_python(self, *args, check=True):
        return subprocess.run([sys.executable, "-B", *args], capture_output=True,
                              text=True, env=self.env, check=check)

    def cli(self, *args, check=True):
        return self.run_python("-m", "paper_trackr.main", *args, check=check)

    def test_init_refuses_an_interrupted_migration(self):
        self.home.mkdir(mode=0o700)
        (self.home / ".migration-incomplete").touch()
        self.assertNotEqual(self.cli("init", check=False).returncode, 0)
        self.assertFalse((self.home / "database").exists())

    def test_missing_database_never_silently_replaced(self):
        self.assertNotEqual(self.cli("--dry-run", check=False).returncode, 0)
        self.assertFalse(self.home.exists())
        self.cli("init")
        db = self.home / "database/articles.db"
        self.assertTrue(db.is_file())
        self.assertNotEqual(self.cli("init", check=False).returncode, 0)
        db.unlink()
        self.assertNotEqual(self.cli("--dry-run", check=False).returncode, 0)
        self.assertFalse(db.exists())

    def test_private_write_failure_preserves_previous_file(self):
        config = self.home / "accounts.yml"
        write_private(config, "example")
        with patch("os.fsync", side_effect=OSError(28, "No space")):
            with self.assertRaises(OSError):
                write_private(config, "incomplete")
        self.assertEqual(config.read_text(), "example")
        self.assertEqual(list(self.home.iterdir()), [config])
        if os.name == "posix":
            self.assertEqual(config.stat().st_mode & 0o077, 0)

    def test_default_user_paths(self):
        self.env.pop("PAPER_TRACKR_HOME")
        self.run_python("-c", """
from pathlib import Path
from paper_trackr.config.global_settings import *
for path in (DB_FILE, HISTORY_FILE, CONFIG_DIR, NEWSLETTER_OUTPUT, CACHE_DIR):
    assert path.is_relative_to(Path.home())
    assert not path.is_relative_to(BASE_DIR)
""")
