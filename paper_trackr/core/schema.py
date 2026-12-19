"""Apply ordered SQLite schema changes once, with a verified private backup."""
from paper_trackr.core import classification, newsletter, publications
from paper_trackr.core.identifiers import normalize_doi, canonical_link
from contextlib import closing
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from paper_trackr.config.global_settings import private_directory


def add_summary_history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS summary_versions (
        version INTEGER PRIMARY KEY, article_id INTEGER NOT NULL, abstract_hash TEXT NOT NULL,
        provider TEXT NOT NULL, revision TEXT NOT NULL, settings TEXT NOT NULL,
        summary TEXT NOT NULL, previous_tldr TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("""CREATE INDEX IF NOT EXISTS summary_lookup ON summary_versions
               (article_id, abstract_hash, provider, revision, settings, version)""")


def add_article_identifiers(db):
    # A non-unique index retains all historical rows, even past duplicates.
    db.execute("""CREATE TABLE IF NOT EXISTS article_identifiers (
        article_id INTEGER PRIMARY KEY REFERENCES articles(id),
        doi TEXT, canonical_link TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS article_doi ON article_identifiers(doi)")
    db.execute("CREATE INDEX IF NOT EXISTS article_url ON article_identifiers(canonical_link)")
    rows = db.execute("SELECT id, link FROM articles")
    db.executemany("INSERT OR IGNORE INTO article_identifiers VALUES (?, ?, ?)",
                   ((key, normalize_doi(link), canonical_link(link)) for key, link in rows))


def add_article_sources(db):
    db.execute("""CREATE TABLE IF NOT EXISTS article_sources (
        article_id INTEGER PRIMARY KEY REFERENCES articles(id),
        provider TEXT, journal TEXT, issn TEXT)""")
    # Only decode labels emitted by previous releases. Do not infer a journal
    # from a title or assume every MED record was retrieved through PubMed.
    labels = {
        "Nature (EuropePMC)": ("EuropePMC", "Nature", "0028-0836"),
        "Nature Methods (EuropePMC)": ("EuropePMC", "Nature Methods", "1548-7091"),
        "Nature Communications (EuropePMC)": ("EuropePMC", "Nature Communications", "2041-1723"),
    }
    for provider in ("PubMed", "bioRxiv", "EuropePMC"):
        labels[provider] = (provider, None, None)
    for label, fields in labels.items():
        db.execute("""INSERT OR IGNORE INTO article_sources (article_id, provider, journal, issn)
                      SELECT id, ?, ?, ? FROM articles WHERE source=?""", (*fields, label))


MIGRATIONS = (add_summary_history, add_article_identifiers, add_article_sources, classification.backfill,
              publications.migrate, newsletter.migrate, newsletter.views)


# Compare only tables belonging to the original schema during upgrades.
TABLES_BY_VERSION = (
    ("articles",),
    ("summary_versions",),
    ("article_identifiers",),
    ("article_sources",),
    ("article_classification",),
    ("publication_checks", "article_relations"),
    ("collection_runs", "collection_sources", "email_deliveries", "metadata_checks", "public_topics"),
    (),  # v7 adds only views
)


def original_tables(version):
    return tuple(table for group in TABLES_BY_VERSION[:version + 1] for table in group)


TABLES = original_tables(len(MIGRATIONS))


def fingerprint(db, tables=("articles",)):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise sqlite3.DatabaseError("Library integrity check failed")
    result = hashlib.sha256()
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.DatabaseError("Library foreign key check failed")
    for table in tables:
        if table not in TABLES:
            raise ValueError("Unexpected library table")
        cursor = db.execute(f"SELECT * FROM {table} ORDER BY rowid")
        result.update(repr((table, cursor.description)).encode())
        for row in cursor:
            result.update(repr(tuple(row)).encode("utf-8"))
    return result.digest()


def snapshot(path, history, version):
    root = path.parent.parent / "backups"
    private_directory(root)
    folder = Path(tempfile.mkdtemp(prefix=f"schema-{version}-", dir=root))
    marker = folder / ".incomplete"
    marker.touch(mode=0o600)
    target = folder / path.name
    target.touch(mode=0o600)
    # A separate reader can use the backup API while the upgrader holds the writer lock.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src, \
            closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
        tables = original_tables(version)
        expected = fingerprint(src, tables)
        if fingerprint(dst, tables) != expected:
            raise sqlite3.DatabaseError("Snapshot differs from the library")
    history_digest = None
    if history.exists():
        copy = folder / history.name
        with history.open("rb") as src, copy.open("xb") as dst:
            os.fchmod(dst.fileno(), 0o600)
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        with history.open("rb") as src, copy.open("rb") as dst:
            history_digest = hashlib.file_digest(dst, "sha256").hexdigest()
            if hashlib.file_digest(src, "sha256").hexdigest() != history_digest:
                raise sqlite3.DatabaseError("History changed during backup")
    with target.open("rb") as saved:
        digest = hashlib.file_digest(saved, "sha256").hexdigest()
    with marker.open("a") as manifest:
        manifest.write(f"{digest}  {target.name}\n")
        if history_digest is not None:
            manifest.write(f"{history_digest}  {history.name}\n")
        manifest.flush()
        os.fsync(manifest.fileno())
    marker.rename(folder / "SHA256SUMS")
    return expected


def upgrade(db, path, history, *, fresh=False):
    if db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS):
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if not 0 <= version <= len(MIGRATIONS):
            raise sqlite3.DatabaseError("Unsupported library version")
        if version == len(MIGRATIONS):
            return
        before = None if fresh else snapshot(path, history, version)
        for step in MIGRATIONS[version:]:
            step(db)
        if before is not None and fingerprint(db, original_tables(version)) != before:
            raise sqlite3.DatabaseError("Upgrade changed existing records")
        db.execute(f"PRAGMA user_version={len(MIGRATIONS)}")
