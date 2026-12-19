"""Opt-in, bounded PubMed metadata refresh by exact stored PMID."""
from contextlib import closing
import re

from paper_trackr.core import classification, publications, pubmed_request


def enrich(db, limit):
    if not 1 <= limit <= 100:
        raise ValueError("Batch size must be between 1 and 100")
    rows = db.execute("""SELECT n.id,n.pmid FROM newsletter_v1 n
        LEFT JOIN metadata_checks m ON n.id=m.article_id
        WHERE n.pmid IS NOT NULL AND (n.publication_type='unknown' OR n.doi IS NULL
              OR n.journal IS NULL OR n.issn IS NULL)
        AND (m.last_attempt IS NULL OR m.last_attempt <= datetime('now','-1 day'))
        ORDER BY m.last_attempt,n.id LIMIT ?""", (limit,))
    wanted = {}
    for key, pmid in rows:
        if re.fullmatch("[0-9]+", pmid):
            wanted.setdefault(pmid, []).append(key)
    if not wanted:
        return 0, 0
    root = pubmed_request.fetch_pubmed_metadata(list(wanted))
    if root.tag != "PubmedArticleSet" or root.find(".//ERROR") is not None:
        raise ValueError("Unexpected PubMed response")
    found = {}
    for article in root.findall("./PubmedArticle"):
        pmid = article.findtext("./MedlineCitation/PMID")
        if pmid not in wanted or pmid in found:
            raise ValueError("Unexpected or duplicate PMID")
        found[pmid] = article

    count = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        for pmid, keys in wanted.items():
            for key in keys:
                db.execute("""INSERT INTO metadata_checks VALUES (?,CURRENT_TIMESTAMP)
                    ON CONFLICT(article_id) DO UPDATE SET last_attempt=CURRENT_TIMESTAMP""", (key,))
                if pmid not in found:
                    continue
                article = found[pmid]
                types = [node.text for node in article.findall(
                    "./MedlineCitation/Article/PublicationTypeList/PublicationType")]
                kind, status, evidence = classification.classify("PubMed", types)
                doi = pubmed_request._article_doi(article)
                stored, = db.execute("SELECT doi FROM article_identifiers WHERE article_id=?", (key,)).fetchone()
                if stored and doi and stored != doi:
                    continue
                if kind != "unknown":
                    db.execute("""UPDATE article_classification SET publication_type=?,
                        peer_review_status=?,classification_source=?,updated_at=CURRENT_TIMESTAMP
                        WHERE article_id=? AND publication_type='unknown'""", (kind, status, evidence, key))
                if doi and not stored:
                    db.execute("UPDATE article_identifiers SET doi=? WHERE article_id=?", (doi, key))
                    publications.on_identifier(db, key, doi)
                journal = article.findtext("./MedlineCitation/Article/Journal/Title") or None
                issn = article.findtext("./MedlineCitation/Article/Journal/ISSN") or None
                db.execute("""INSERT INTO article_sources(article_id,provider,journal,issn)
                    VALUES (?,NULL,?,?) ON CONFLICT(article_id) DO UPDATE SET
                    journal=COALESCE(article_sources.journal, excluded.journal),
                    issn=COALESCE(article_sources.issn, excluded.issn)""", (key, journal, issn))
                count += 1
    return sum(map(len, wanted.values())), count


def run(limit):
    from paper_trackr.core.db_utils import open_library
    import requests

    try:
        with closing(open_library()) as db:
            requested, matched = enrich(db, limit)
    except (requests.RequestException, ValueError):
        raise SystemExit("Cannot verify PubMed metadata. No changes applied.") from None
    print(f"Matched {matched} of {requested} stored records.")
    if matched != requested:
        raise SystemExit("Some records were missing or had conflicting identifiers.")
