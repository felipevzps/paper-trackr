"""Apply ordered SQLite schema changes once, with a verified private backup."""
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


MIGRATIONS = (add_summary_history,)


def fingerprint(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise sqlite3.DatabaseError("Library integrity check failed")
    result = hashlib.sha256()
    for row in db.execute("SELECT * FROM articles ORDER BY id"):
        result.update(repr(row).encode("utf-8"))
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
        expected = fingerprint(dst)
    if history.exists():
        copy = folder / history.name
        with history.open("rb") as src, copy.open("xb") as dst:
            os.fchmod(dst.fileno(), 0o600)
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        with history.open("rb") as src, copy.open("rb") as dst:
            if hashlib.file_digest(src, "sha256").digest() != hashlib.file_digest(dst, "sha256").digest():
                raise sqlite3.DatabaseError("History changed during backup")
    marker.unlink()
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
        if before is not None and fingerprint(db) != before:
            raise sqlite3.DatabaseError("Upgrade changed existing articles")
        db.execute(f"PRAGMA user_version={len(MIGRATIONS)}")
