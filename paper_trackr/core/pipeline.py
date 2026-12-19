"""Prepare articles once for both email and HTML delivery."""
from paper_trackr.core import classification, db_utils, summary_store
from paper_trackr.summarizers import Summarizer
from paper_trackr.core.identifiers import article_url, publication_date


def prepare_newsletter(articles, summarizer: Summarizer | None = None, *, recipients=(), selection="all"):
    saved_ids = []
    for art in articles:
        link = article_url(art.get("link"))
        if not link or not art.get("abstract"):
            continue
        source = art.get("source", "unknown")
        provider = art.get("provider") or source
        if art.get("journal") and source == "EuropePMC":
            source = f"{art['journal']} ({source})"
        kind = classification.classify(source, art.get("publication_types", ()))[0]
        article_id = db_utils.save_article(
            title=art["title"], author="".join(art["author"]), source=source,
            publication_date=publication_date(art.get("date")), tldr=art.get("tldr"), abstract=art["abstract"],
            link=link, doi=art.get("doi"), keyword=art["keyword"],
            recipients=recipients if selection in ("all", kind) else (),
            publication_types=art.get("publication_types", ()),
            provider=provider, journal=art.get("journal"), issn=art.get("issn"),
        )
        if article_id is not None:
            saved_ids.append(article_id)
    if not saved_ids:
        return []

    rows = db_utils.get_articles_by_publication_date(saved_ids)
    if summarizer is not None:
        saved, _ = summary_store.update(rows, summarizer)
        if saved:
            # Render exactly what SQLite accepted, including concurrent updates.
            rows = db_utils.get_articles_by_publication_date(saved_ids)
    return rows
