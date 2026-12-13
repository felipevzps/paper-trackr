"""Select eligible articles and keep the existing in-memory SciTLDR API."""
from paper_trackr.summarizers import Summarizer
from paper_trackr.summarizers.scitldr.backend import SciTLDRSummarizer


def generate_summaries(articles, summarizer: Summarizer) -> dict[int, str]:
    pending = {}
    for article in articles:
        abstract = (article.get("abstract") or "").replace("\n", " ").strip()
        if abstract and not article.get("tldr"):
            pending[article["id"]] = abstract
    if not pending:
        return {}
    results = summarizer.summarize(pending)
    return {key: text.strip() for key, text in results.items()
            if type(key) is int and key in pending and isinstance(text, str) and text.strip()}


def run_scitldr_inference(articles):
    """Compatibility wrapper for callers with unsaved rows lacking database IDs."""
    indexed = [dict(article, id=i) for i, article in enumerate(articles)]
    for index, summary in generate_summaries(indexed, SciTLDRSummarizer()).items():
        articles[index]["tldr"] = summary
    return articles
