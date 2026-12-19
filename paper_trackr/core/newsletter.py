"""Collection state and the versioned, read-only website contract."""
from contextlib import closing, contextmanager
import os
import sqlite3


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS collection_runs (
        id INTEGER PRIMARY KEY, started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        finished_at TEXT, status TEXT NOT NULL DEFAULT 'running'
        CHECK(status IN ('running','complete','empty','partial','failed')),
        new_articles INTEGER NOT NULL DEFAULT 0, previous_id INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_sources (
        run_id INTEGER NOT NULL REFERENCES collection_runs(id), source TEXT NOT NULL,
        successes INTEGER NOT NULL, failures INTEGER NOT NULL,
        PRIMARY KEY(run_id,source))""")
    db.execute("""CREATE TABLE IF NOT EXISTS email_deliveries (
        recipient_key TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('article','publication')),
        event_id INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN ('pending','sending','sent','uncertain')),
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(recipient_key,kind,event_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS metadata_checks (
        article_id INTEGER PRIMARY KEY REFERENCES articles(id), last_attempt TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS public_topics (
        article_id INTEGER NOT NULL REFERENCES articles(id), topic TEXT NOT NULL,
        PRIMARY KEY(article_id, topic))""")


def views(db):
    # Never expose saved search terms, account data, or the private abstract here.
    db.execute("""CREATE VIEW IF NOT EXISTS newsletter_v1 AS
        SELECT a.id, a.title, a.author AS authors, a.link AS url,
            COALESCE(i.doi,p.preprint_doi) AS doi,
            CASE WHEN i.canonical_link LIKE 'https://pubmed.ncbi.nlm.nih.gov/%/'
                THEN trim(substr(i.canonical_link,length('https://pubmed.ncbi.nlm.nih.gov/')+1),'/')
                END AS pmid,
            c.publication_type, c.peer_review_status, s.journal, s.issn, s.provider,
            c.published_at, c.date_precision, a.date_added AS discovered_at,
            c.updated_at, a.tldr,
            (SELECT group_concat(topic, ', ') FROM public_topics WHERE article_id=a.id) AS topics
        FROM articles a JOIN article_classification c ON c.article_id=a.id
        LEFT JOIN article_identifiers i ON i.article_id=a.id
        LEFT JOIN article_sources s ON s.article_id=a.id
        LEFT JOIN publication_checks p ON p.preprint_id=a.id""")
    db.execute("""CREATE VIEW IF NOT EXISTS newsletter_relations_v1 AS
        SELECT r.id, r.relation_type, r.article_id AS publication_id,
            r.related_article_id AS preprint_id, p.preprint_doi, r.published_doi,
            r.published_journal, r.published_at, r.evidence_source, r.evidence_url, r.detected_at
        FROM article_relations r JOIN publication_checks p ON p.preprint_id=r.related_article_id""")
    db.execute("""CREATE VIEW IF NOT EXISTS newsletter_status_v1 AS
        SELECT id, started_at, finished_at, status, new_articles
        FROM collection_runs ORDER BY id DESC LIMIT 1""")
    for view in ("newsletter_v1", "newsletter_relations_v1", "newsletter_status_v1"):
        db.execute(f"SELECT * FROM {view} LIMIT 0")


class Collection:
    def __init__(self):
        self.sources = {}
        self.count = 0

    def record(self, name, success):
        totals = self.sources.setdefault(name, [0, 0])
        totals[0 if success else 1] += 1

    @property
    def status(self):
        if any(errors for _, errors in self.sources.values()):
            return "partial" if self.count or any(ok for ok, _ in self.sources.values()) else "failed"
        return "complete" if self.count else "empty"


@contextmanager
def _exclusive(directory):
    # The kernel releases this directory lock if the collector is killed.
    if os.name != "posix":
        yield False
        return
    import fcntl

    fd = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Collection already in progress.") from None
        yield True
    finally:
        os.close(fd)


@contextmanager
def collection():
    from paper_trackr.core import db_utils

    run = Collection()
    with _exclusive(db_utils.DB_FILE.parent) as locked, closing(db_utils.open_library()) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if locked:
                db.execute("""UPDATE collection_runs SET status='failed', finished_at=CURRENT_TIMESTAMP
                              WHERE status='running'""")
            elif db.execute("SELECT 1 FROM collection_runs WHERE status='running'").fetchone():
                raise sqlite3.OperationalError("An unfinished collection already exists")
            last = db.execute("SELECT status,previous_id FROM collection_runs ORDER BY id DESC LIMIT 1").fetchone()
            run.previous_id = last[1] if last and last[0] in ("failed", "partial") else None
            baseline = run.previous_id
            if baseline is None:
                baseline = db.execute("SELECT COALESCE(max(id),0) FROM articles").fetchone()[0]
            key = db.execute("INSERT INTO collection_runs(previous_id) VALUES (?)", (baseline,)).lastrowid
        status = "failed"
        try:
            yield run
            status = run.status
        finally:
            with db:
                db.executemany("INSERT INTO collection_sources VALUES (?,?,?,?)",
                               ((key, name, *counts) for name, counts in run.sources.items()))
                db.execute("""UPDATE collection_runs SET status=?, finished_at=CURRENT_TIMESTAMP,
                              new_articles=? WHERE id=?""", (status, run.count, key))
