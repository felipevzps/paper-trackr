"""Durable per-recipient mail queue independent of the website date window."""
from contextlib import closing
import hashlib
import sqlite3
from urllib.parse import quote

from paper_trackr.core.mailer import UncertainDelivery


def recipient_key(email):
    return hashlib.sha256(email.strip().encode("utf-8")).hexdigest()


def enqueue(db, article_id, recipients):
    db.executemany("""INSERT INTO email_deliveries(recipient_key, kind, event_id)
        VALUES (?, 'article', ?) ON CONFLICT DO NOTHING""",
        ((recipient_key(email), article_id) for email in recipients))


def claim(db, key, selection, notify):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if notify and selection != "preprint":
            db.execute("""INSERT INTO email_deliveries(recipient_key,kind,event_id)
                SELECT ?, 'publication', id FROM article_relations WHERE 1
                ON CONFLICT DO NOTHING""", (key,))
        events = []
        stories = {}
        for row in db.execute("""SELECT a.*, s.journal, c.publication_type, c.published_at
            FROM email_deliveries d JOIN articles a ON a.id=d.event_id
            JOIN article_classification c ON c.article_id=a.id
            LEFT JOIN article_sources s ON s.article_id=a.id
            WHERE d.recipient_key=? AND d.status='pending' AND d.kind='article'
            AND (?='all' OR c.publication_type=?)""", (key, selection, selection)):
            story = dict(row)
            story["publication_date"] = row["published_at"]
            events.append(("article", row["id"]))
            stories[row["id"]] = story
        if notify and selection != "preprint":
            for row in db.execute("""SELECT r.*, a.title AS original_title FROM email_deliveries d
                JOIN article_relations r ON r.id=d.event_id
                JOIN articles a ON a.id=r.related_article_id
                WHERE d.recipient_key=? AND d.status='pending' AND d.kind='publication'""", (key,)):
                events.append(("publication", row["id"]))
                target = row["article_id"] or -row["id"]
                if target not in stories:
                    stories[target] = dict(
                        title=row["original_title"], journal=row["published_journal"],
                        publication_type="journal_article", publication_date=row["published_at"],
                        link="https://doi.org/" + quote(row["published_doi"], safe="/:();"))
                stories[target]["publication_notice"] = True
        mark(db, key, events, "sending")
    ordered = sorted(stories.values(), key=lambda a: a["publication_date"] or "", reverse=True)
    ordered.sort(key=lambda a: {"journal_article": 0, "preprint": 1}.get(a["publication_type"], 2))
    return events, ordered


def mark(db, key, events, state):
    db.executemany("""UPDATE email_deliveries SET status=?, updated_at=CURRENT_TIMESTAMP
        WHERE recipient_key=? AND kind=? AND event_id=?""",
        ((state, key, kind, event) for kind, event in events))


def deliver(account, selection, notify, send):
    from paper_trackr.core.db_utils import open_library

    sender, password, receivers = account
    failed = False
    with closing(open_library()) as db:
        db.row_factory = sqlite3.Row
        for email in dict.fromkeys(r["email"] for r in receivers):
            key = recipient_key(email)
            events, stories = claim(db, key, selection, notify)
            if not events:
                continue
            try:
                send(stories, sender, email, password)
            except UncertainDelivery:
                state = "uncertain"
            except (SystemExit, OSError):
                state = "pending"
            else:
                state = "sent"
            with db:
                mark(db, key, events, state)
            failed |= state != "sent"
    if failed:
        raise SystemExit("Email delivery failed. Check pending and uncertain deliveries before retrying.")
