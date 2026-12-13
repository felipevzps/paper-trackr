"""Version article summaries without holding a database lock during inference."""
from contextlib import closing
import hashlib

from . import db_utils
from .generate_tldr import generate_summaries


def _key(row, identity):
    digest = hashlib.sha256(row["abstract"].encode("utf-8")).hexdigest()
    return (row["id"], digest, *identity)


def _lookup(rows, identity):
    hits = {}
    with closing(db_utils.open_library()) as db:
        for row in rows:
            result = db.execute("""
                SELECT summary FROM summary_versions
                WHERE article_id=? AND abstract_hash=? AND provider=? AND revision=? AND settings=?
                ORDER BY version DESC LIMIT 1
            """, _key(row, identity)).fetchone()
            if result:
                hits[row["id"]] = result[0]
    return hits


def _save(rows, identity, hits, generated):
    saved = 0
    with closing(db_utils.open_library()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for row in rows:
            key = row["id"]
            text = generated.get(key) or hits.get(key)
            if not text:
                continue
            # Reject changes to the article or summary made while the model ran.
            changed = db.execute("""UPDATE articles SET tldr=?
                WHERE id=? AND link IS ? AND abstract IS ? AND tldr IS ?""",
                (text, key, row["link"], row["abstract"], row["tldr"]))
            if not changed.rowcount:
                continue
            if key in generated:
                db.execute("""INSERT INTO summary_versions
                    (article_id, abstract_hash, provider, revision, settings, summary, previous_tldr)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""", (*_key(row, identity), text, row["tldr"]))
            saved += 1
    return saved


def update(rows, summarizer, *, regenerate=False):
    candidates = [r for r in rows if (r.get("abstract") or "").strip()
                  and (regenerate or not r.get("tldr"))]
    if not candidates:
        return 0, 0
    identity = getattr(summarizer, "cache_identity", None)
    if not isinstance(identity, tuple):
        # Providers without a stable model identity keep the original missing-only behavior.
        if regenerate:
            raise ValueError("Regeneration requires a versioned summarizer")
        summaries = generate_summaries(candidates, summarizer)
        if summaries:
            db_utils.save_summaries(summaries)
        return len(summaries), len(candidates)
    hits = {} if regenerate else _lookup(candidates, identity)
    pending = [dict(r, tldr=None) for r in candidates if r["id"] not in hits]
    generated = generate_summaries(pending, summarizer)
    if not hits and not generated:
        return 0, len(candidates)
    return _save(candidates, identity, hits, generated), len(candidates)
