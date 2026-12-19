"""Publication metadata shared by historical imports and new discoveries."""
import sqlite3

from paper_trackr.core.identifiers import publication_date


def classify(source, types=()):
    if isinstance(types, str):
        types = [types]
    labels = {value.strip().casefold() for value in types if isinstance(value, str)}
    if source in ("bioRxiv", "PPR"):
        return "preprint", "unverified", source
    if "preprint" in labels:
        return "preprint", "unverified", "Preprint"
    for label in ("editorial", "letter", "comment", "published erratum",
                  "retraction of publication", "retracted publication", "news"):
        if label in labels:
            return "other", "unknown", label
    if "journal article" in labels:
        return "journal_article", "unverified", "Journal Article"
    if "conference proceedings" in labels:
        return "other", "unknown", "conference proceedings"
    return "unknown", "unknown", "insufficient_metadata"


def record(db, article_id, source, date, types=()):
    # SQLite DATE affinity can store year-only values as integers.
    normalized = publication_date(str(date)) if date is not None else None
    precision = {4: "year", 7: "month", 10: "day"}.get(len(normalized or ""))
    db.execute("""INSERT INTO article_classification
        (article_id, publication_type, peer_review_status, classification_source,
         published_at, date_precision) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(article_id) DO NOTHING""",
        (article_id, *classify(source, types), normalized, precision))


def backfill(db):
    db.execute("""CREATE TABLE IF NOT EXISTS article_classification (
        article_id INTEGER PRIMARY KEY REFERENCES articles(id),
        publication_type TEXT NOT NULL CHECK(publication_type IN
            ('journal_article', 'preprint', 'other', 'unknown')),
        peer_review_status TEXT NOT NULL CHECK(peer_review_status IN
            ('confirmed', 'unverified', 'unknown')),
        classification_source TEXT NOT NULL,
        published_at TEXT, date_precision TEXT,
        classified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    for row in db.execute("SELECT id, source, publication_date FROM articles"):
        record(db, *row)
    if db.execute("""SELECT 1 FROM articles a LEFT JOIN article_classification c
                     ON c.article_id=a.id WHERE c.article_id IS NULL LIMIT 1""").fetchone():
        raise sqlite3.DatabaseError("Missing publication classification")
