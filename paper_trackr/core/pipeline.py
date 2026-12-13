"""Prepare articles once for both email and HTML delivery."""
from paper_trackr.core import db_utils, summary_store
from paper_trackr.summarizers import Summarizer


def prepare_newsletter(articles, summarizer: Summarizer | None = None):
    saved_ids = []
    for art in articles:
        if not art.get("abstract") or not db_utils.is_article_new(art["link"], art["title"]):
            continue
        article_id = db_utils.save_article(
            title=art["title"], author="".join(art["author"]), source=art.get("source", "unknown"),
            publication_date=art.get("date"), tldr=art.get("tldr"), abstract=art["abstract"],
            link=art["link"], keyword=art["keyword"],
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
