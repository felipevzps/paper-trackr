"""Extract comparable identifiers without making network requests."""
import re
from urllib.parse import quote, unquote, urlsplit


def normalize_doi(value):
    if not isinstance(value, str):
        return None
    value = re.sub(r"^doi:\s*", "", value.strip(), flags=re.I)
    try:
        url = urlsplit(value)
        if url.scheme.lower() in ("http", "https"):
            value = unquote(url.path.lstrip("/"), errors="strict")
            if url.hostname in ("biorxiv.org", "www.biorxiv.org"):
                # Some older RSS links prefixed a 10.64898 DOI with 10.1101/.
                match = re.fullmatch(
                    r"content/(?:10\.1101/(?=10\.64898/))?"
                    r"(10\.(?:1101|64898)/[0-9]+(?:\.[0-9]+)*)"
                    r"(?:v\d+)?(?:\.full(?:\.pdf)?|\.abstract)?/?", value)
                return match[1] if match else None
            if url.hostname not in ("doi.org", "dx.doi.org"):
                return None
    except ValueError:
        return None
    if re.fullmatch(r"10\.[0-9]{4,9}/[^\s\x00-\x1f\x7f]+", value):
        return value.lower()
    return None


def canonical_link(link):
    if not link:
        return None
    match = re.fullmatch(
        r"https?://(?:pubmed\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov/pubmed)"
        r"/([0-9]+)/?(?:[?#].*)?", link, re.I)
    # Use the historical PMC form as the lookup key for existing libraries.
    pmc = re.fullmatch(r"https?://pmc\.ncbi\.nlm\.nih\.gov/articles/(PMC[0-9]+)/?", link, re.I)
    if pmc:
        return f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmc[1].upper()}/"
    return f"https://pubmed.ncbi.nlm.nih.gov/{match[1]}/" if match else link


def publication_date(value):
    """Keep partial dates at their original precision, without inventing dates."""
    from datetime import date, datetime
    from email.utils import parsedate_to_datetime

    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    match = re.fullmatch(r"([0-9]{4})(?:-([0-9]{1,2})(?:-([0-9]{1,2}))?)?", value)
    try:
        if match:
            year, month, day = match.groups()
            parsed = date(int(year), int(month or 1), int(day or 1))
            return parsed.isoformat()[:10 if day else 7 if month else 4]
        if re.match(r"^[0-9]{4}-", value):
            return datetime.fromisoformat(value).date().isoformat()
        return parsedate_to_datetime(value).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def article_url(value):
    """Restrict outgoing links to HTTP(S) and normalize known repositories."""
    if not isinstance(value, str) or re.search(r"[\s\\\x00-\x1f]", value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme not in ("https", "http") or not url.hostname or url.username is not None:
            return None
    except ValueError:
        return None
    if url.hostname in ("doi.org", "dx.doi.org"):
        doi = normalize_doi(value)
        return "https://doi.org/" + quote(doi, safe="/:();") if doi else None
    if url.hostname in ("www.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov"):
        pmc = re.fullmatch(r"/(?:pmc/)?articles/(PMC[0-9]+)/?", url.path, re.I)
        if pmc:
            return f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc[1].upper()}/"
    return canonical_link(value)
