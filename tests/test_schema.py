from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from paper_trackr.core import db_utils, schema


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.root / "database/articles.db"
        self.history = self.db.with_name("history.csv")
        self.enterContext(patch.object(db_utils, "DB_FILE", self.db))
        self.enterContext(patch.object(db_utils, "HISTORY_FILE", self.history))
        db_utils.init_db()
        self.assertFalse((self.root / "backups").exists())
        db_utils.save_article("Title", "Author", "test", "Abstract.", "https://example.org",
                              ["topic"], "2025-01-01", "Summary.")
        with closing(db_utils.open_library()) as db:
            db.execute("DROP TABLE summary_versions")
            db.execute("PRAGMA user_version=0")

    def test_backup_before_schema_change_once(self):
        db_utils.check_library()
        db_utils.check_library()
        folder, = (self.root / "backups").iterdir()
        self.assertFalse((folder / ".incomplete").exists())
        self.assertEqual((folder / "history.csv").read_bytes(), self.history.read_bytes())
        with closing(sqlite3.connect(folder / "articles.db")) as old, closing(db_utils.open_library()) as new:
            self.assertEqual(old.execute("PRAGMA user_version").fetchone(), (0,))
            self.assertEqual(new.execute("PRAGMA user_version").fetchone(), (len(schema.MIGRATIONS),))
            self.assertEqual(schema.fingerprint(old), schema.fingerprint(new))
            self.assertEqual(new.execute("SELECT count(*) FROM summary_versions").fetchone(), (0,))

    def test_damaged_data_rolls_back_ddl_and_rows(self):
        def unsafe(db):
            db.execute("CREATE TABLE unexpected (id INTEGER)")
            db.execute("UPDATE articles SET title='changed'")
        with patch.object(schema, "MIGRATIONS", (unsafe,)), self.assertRaises(SystemExit):
            db_utils.check_library()
        with closing(db_utils.open_library()) as db:
            self.assertEqual(db.execute("SELECT title FROM articles").fetchone(), ("Title",))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='unexpected'").fetchone())

    def test_disk_full_stops_migration(self):
        with patch.object(schema.shutil, "copyfileobj", side_effect=OSError(28, "disk full")):
            with self.assertRaises(SystemExit):
                db_utils.check_library()
        folder, = (self.root / "backups").iterdir()
        self.assertTrue((folder / ".incomplete").exists())
        with closing(db_utils.open_library()) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))
        db_utils.check_library()
        self.assertEqual(len(list((self.root / "backups").iterdir())), 2)

    def test_newer_version_is_not_downgraded(self):
        with closing(db_utils.open_library()) as db:
            db.execute("PRAGMA user_version=999")
        with self.assertRaises(SystemExit):
            db_utils.check_library()
        with closing(db_utils.open_library()) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (999,))

    def test_backfill_only_known_journal_labels(self):
        with closing(db_utils.open_library()) as db, db:
            db.execute("CREATE TABLE summary_versions (version INTEGER PRIMARY KEY)")
            db.execute("DROP TABLE article_sources")
            db.execute("UPDATE articles SET source='Nature Methods (EuropePMC)'")
            db.execute("INSERT INTO articles (title, source, link) VALUES ('Other', 'MED', 'other')")
            db.execute("PRAGMA user_version=2")
            before = schema.fingerprint(db)
        db_utils.check_library()
        with closing(db_utils.open_library()) as db:
            self.assertEqual(schema.fingerprint(db), before)
        known, unknown = sorted(db_utils.get_articles_by_publication_date([1, 2]), key=lambda a: a["id"])
        self.assertEqual((known["provider"], known["journal"], known["issn"]),
                         ("EuropePMC", "Nature Methods", "1548-7091"))
        self.assertIsNone(unknown["provider"])
        self.assertIsNone(unknown["journal"])

    def test_metadata_damage_rolls_back_and_backup_can_be_restored(self):
        with closing(db_utils.open_library()) as db, db:
            schema.add_summary_history(db)
            db.execute("DROP TABLE article_classification")
            db.execute("PRAGMA user_version=3")
            expected = schema.fingerprint(db, schema.TABLES[:4])

        def corrupt(db):
            schema.classification.backfill(db)
            db.execute("UPDATE article_sources SET provider='wrong'")

        steps = (*schema.MIGRATIONS[:3], corrupt)
        with patch.object(schema, "MIGRATIONS", steps), self.assertRaises(SystemExit):
            db_utils.check_library()
        folder, = (self.root / "backups").iterdir()
        self.assertEqual(len((folder / "SHA256SUMS").read_text().splitlines()), 2)
        with closing(sqlite3.connect(folder / "articles.db")) as saved, \
                closing(sqlite3.connect(":memory:")) as restored, closing(db_utils.open_library()) as db:
            saved.backup(restored)
            for library in (db, restored):
                self.assertEqual(library.execute("PRAGMA user_version").fetchone(), (3,))
                self.assertEqual(schema.fingerprint(library, schema.TABLES[:4]), expected)
                self.assertIsNone(library.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='article_classification'").fetchone())

    def test_bad_snapshot_stops_before_first_migration(self):
        with patch.object(schema, "fingerprint", side_effect=[b"source", b"bad copy"]), \
                self.assertRaises(SystemExit):
            db_utils.check_library()
        folder, = (self.root / "backups").iterdir()
        self.assertTrue((folder / ".incomplete").exists())
        with closing(db_utils.open_library()) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))
            self.assertIsNone(db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='summary_versions'").fetchone())

    def test_interruption_rolls_back_schema(self):
        def interrupt(db):
            schema.add_summary_history(db)
            raise KeyboardInterrupt

        with patch.object(schema, "MIGRATIONS", (interrupt,)), self.assertRaises(KeyboardInterrupt):
            db_utils.check_library()
        with closing(db_utils.open_library()) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))
            self.assertIsNone(db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='summary_versions'").fetchone())
