"""Run with python -m unittest discover -s tests after installing build and setuptools>=77.0.3."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


LOCKS = {f"paper_trackr/summarizers/scitldr/{name}-linux-64.lock" for name in ("conda", "pip")}


class DistributionTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("build"), "requires the build frontend")
    def test_archives_and_fresh_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            for name in ("pyproject.toml", "MANIFEST.in", "LICENSE", "README.md"):
                shutil.copy(ROOT / name, source)
            # Copy code only. Never put actual user data in the build fixture.
            for path in (ROOT / "paper_trackr").rglob("*.py"):
                target = source / path.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(path, target)

            for lock in LOCKS:
                shutil.copy(ROOT / lock, source / lock)
            template = "paper_trackr/templates/newsletter_template.html"
            (source / template).parent.mkdir(exist_ok=True)
            shutil.copy(ROOT / template, source / template)
            for name in (
                "database/articles.db", "database/history.csv", "config/accounts.yml",
                "config/search_queries.yml", "newsletter/paper-trackr_newsletter.html",
                "scitldr/model/checkpoint.pt", "templates/preview.html",
            ):
                path = source / "paper_trackr" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("synthetic")

            subprocess.run([sys.executable, "-m", "build", "--no-isolation"],
                           cwd=source, check=True, stdout=subprocess.DEVNULL)
            wheel, = (source / "dist").glob("*.whl")
            sdist, = (source / "dist").glob("*.tar.gz")
            with tarfile.open(sdist) as archive:
                names = [n.split("/", 1)[-1] for n in archive.getnames() if archive.getmember(n).isfile()]
                self.check_contents(names, template)
            with zipfile.ZipFile(wheel) as archive:
                self.check_contents(archive.namelist(), template)

            install = root / "installed"
            subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-cache-dir",
                            "--no-deps", "--target", str(install), str(wheel)],
                           cwd=root, check=True, stdout=subprocess.DEVNULL)
            subprocess.run([sys.executable, "-I", "-c", """
import sqlite3, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from paper_trackr.config.global_settings import TEMPLATE_FILE
from paper_trackr.core.db_utils import DB_FILE, init_db
from paper_trackr.core import actions
from paper_trackr.summarizers.scitldr.backend import WORKER
from paper_trackr.summarizers.scitldr.management import handle_models
assert WORKER.is_file() and WORKER.is_relative_to(Path(sys.argv[1]))
assert "torch" not in sys.modules and "fairseq" not in sys.modules
assert TEMPLATE_FILE.is_relative_to(Path(sys.argv[1])) and TEMPLATE_FILE.is_file()
assert DB_FILE == Path(sys.argv[1]).parent / 'home/database/articles.db'
assert not DB_FILE.exists()
init_db()
with sqlite3.connect(DB_FILE) as db:
    assert db.execute('SELECT count(*) FROM articles').fetchone() == (0,)
""", str(install)], cwd=root, check=True,
                env={**os.environ, "PAPER_TRACKR_HOME": str(root / "home")})

    def check_contents(self, names, template):
        self.assertTrue(LOCKS.issubset(names))
        self.assertIn(template, names)
        self.assertIn("paper_trackr/core/actions.py", names)
        for name in names:
            if name.startswith("paper_trackr/") and not name.endswith(".py"):
                self.assertIn(name, LOCKS | {template})
