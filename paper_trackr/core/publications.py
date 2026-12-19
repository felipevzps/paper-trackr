"""Explicit bioRxiv publication evidence. No title-based linking or email delivery."""
from contextlib import closing
import re
import time

import requests

from paper_trackr.core.identifiers import normalize_doi, publication_date

ENDPOINT = "https://api.biorxiv.org/pubs/biorxiv/"
BIO_DOI = re.compile(r"10\.(?:1101|64898)/[0-9]+(?:\.[0-9]+)*")


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS publication_checks (
        preprint_doi TEXT PRIMARY KEY NOT NULL,
        preprint_id INTEGER UNIQUE NOT NULL REFERENCES articles(id),
        last_attempt TEXT, last_success TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS article_relations (
        id INTEGER PRIMARY KEY,
        article_id INTEGER REFERENCES articles(id),
        related_article_id INTEGER NOT NULL REFERENCES articles(id),
        relation_type TEXT NOT NULL CHECK(relation_type='published_version_of'),
        published_doi TEXT NOT NULL, published_journal TEXT, published_at TEXT,
        evidence_source TEXT NOT NULL, evidence_url TEXT NOT NULL,
        detected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK(article_id IS NULL OR article_id<>related_article_id),
        UNIQUE(related_article_id, published_doi))""")
    db.execute("CREATE INDEX IF NOT EXISTS publication_doi ON article_relations(published_doi)")
    rows = db.execute("""SELECT a.id, a.link, i.doi FROM articles a
        JOIN article_classification c ON c.article_id=a.id
        LEFT JOIN article_identifiers i ON i.article_id=a.id
        WHERE a.source='bioRxiv' AND c.publication_type='preprint' ORDER BY a.id""")
    for key, link, doi in rows:
        enqueue(db, key, link, doi)


def enqueue(db, key, link, doi):
    derived = normalize_doi(link)
    if derived and doi and derived != doi:
        return
    value = doi or derived
    if value and BIO_DOI.fullmatch(value):
        db.execute("""INSERT INTO publication_checks(preprint_doi, preprint_id)
                      VALUES (?,?) ON CONFLICT DO NOTHING""", (value, key))


def resolve(db, doi):
    """Attach the local paper only for an unambiguous, compatible DOI."""
    matches = db.execute("""SELECT i.article_id, c.publication_type FROM article_identifiers i
        JOIN article_classification c USING(article_id) WHERE i.doi=? LIMIT 2""", (doi,)).fetchall()
    if len(matches) == 1 and matches[0][1] in ("journal_article", "unknown"):
        db.execute("""UPDATE article_relations SET article_id=?
            WHERE published_doi=? AND article_id IS NULL AND related_article_id<>?""",
            (matches[0][0], doi, matches[0][0]))


def on_identifier(db, key, doi):
    if not doi:
        return
    source, link = db.execute("SELECT source, link FROM articles WHERE id=?", (key,)).fetchone()
    if source == "bioRxiv":
        enqueue(db, key, link, doi)
    else:
        resolve(db, doi)


def lookup(doi):
    if not BIO_DOI.fullmatch(doi):
        raise ValueError("Invalid bioRxiv identifier")
    response = requests.get(ENDPOINT + doi, timeout=20)
    response.raise_for_status()
    data = response.json()
    rows = data.get("collection") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Invalid publication response")
    messages = data.get("messages")
    if messages is not None or not rows:
        if not isinstance(messages, list) or not messages or not isinstance(messages[0], dict):
            raise ValueError("Missing publication status")
        status = str(messages[0].get("status")).lower()
        if status != "ok" and (rows or not status.startswith("no articles found")):
            raise ValueError("Unconfirmed publication response")
    publications = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid publication record")
        identifiers = [normalize_doi(row[k]) for k in ("preprint_doi", "biorxiv_doi") if k in row]
        published = normalize_doi(row.get("published_doi"))
        platform = row.get("preprint_platform", "bioRxiv")
        if (set(identifiers) != {doi} or not published or published == doi
                or not isinstance(platform, str) or platform.casefold() != "biorxiv"):
            raise ValueError("Mismatched publication evidence")
        journal = row.get("published_journal")
        publications[published] = (journal if isinstance(journal, str) else None,
                                   publication_date(row.get("published_date")))
    return publications


def refresh(db, limit):
    """One independently committed check per DOI. Failed attempts rotate too."""
    if not 1 <= limit <= 100:
        raise ValueError("Batch size must be between 1 and 100")
    rows = db.execute("""SELECT preprint_id, preprint_doi FROM publication_checks
        WHERE last_attempt IS NULL OR last_attempt <= datetime('now','-1 day')
        ORDER BY last_attempt, preprint_id LIMIT ?""", (limit,)).fetchall()
    added = failed = checked = 0
    for index, (key, doi) in enumerate(rows):
        if index:
            time.sleep(1)
        with db:
            claimed = db.execute("""UPDATE publication_checks SET last_attempt=CURRENT_TIMESTAMP
                WHERE preprint_id=? AND (last_attempt IS NULL OR last_attempt <= datetime('now','-1 day'))""",
                (key,)).rowcount
        if not claimed:
            continue
        try:
            results = lookup(doi)
        except (requests.RequestException, ValueError) as exc:
            failed += 1
            if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code == 429:
                break
            continue
        with db:
            for published, (journal, date) in results.items():
                added += db.execute("""INSERT INTO article_relations
                    (related_article_id, relation_type, published_doi, published_journal,
                     published_at, evidence_source, evidence_url)
                    VALUES (?, 'published_version_of', ?, ?, ?, 'bioRxiv', ?)
                    ON CONFLICT(related_article_id, published_doi) DO NOTHING""",
                    (key, published, journal, date, ENDPOINT + doi)).rowcount
                resolve(db, published)
            db.execute("UPDATE publication_checks SET last_success=CURRENT_TIMESTAMP WHERE preprint_id=?", (key,))
        checked += 1
    return checked, added, failed


def run(limit):
    from paper_trackr.core.db_utils import open_library

    with closing(open_library()) as db:
        checked, added, failed = refresh(db, limit)
    print(f"Checked {checked} preprints. New publication links: {added}. Failed checks: {failed}.")
    if failed:
        raise SystemExit(1)
