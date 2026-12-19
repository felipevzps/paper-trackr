from paper_trackr.core.identifiers import normalize_doi
from urllib.parse import quote
import time

import requests
from paper_trackr.core.search_response import result_list
from datetime import date, datetime, timedelta

# API source: https://europepmc.org/RestfulWebService
EPMC_API_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

# build query for the last N days
def build_epmc_query(keywords, authors, days, *, include_indexed=False):
    today = datetime.today()
    days_ago = today - timedelta(days)
    start_str = days_ago.strftime("%Y-%m-%d")
    end_str = today.strftime("%Y-%m-%d")

    query_parts = []

    if keywords:
        query_parts += keywords
    
    for author in authors:
        query_parts.append(f'AUTH:"{author}"')
    
    window = f"[{start_str} TO {end_str}]"
    if include_indexed:
        # Delayed indexing must not change the publication date shown to readers.
        recent = (today - timedelta(days=30)).date().isoformat()
        query_parts.append(
            f"(FIRST_PDATE:{window} OR FIRST_IDATE:{window} OR "
            f"(UPDATE_DATE:{window} AND FIRST_IDATE:[{recent} TO {end_str}]))"
        )
    else:
        query_parts.append(f"FIRST_PDATE:{window}")

    return " AND ".join(query_parts)

# fetch Europe PMC API 
def fetch_epmc_results(query):
    params = {
        "query": query,
        "format": "json",
        "pageSize": 10,
        "resultType": "core" # returns full metadata
    }
    response = requests.get(EPMC_API_URL, params=params, timeout=20)
    response.raise_for_status()
    return result_list(response, "resultList", "result", dict)

# parse Europe PMC API results
def parse_epmc_results(results, keywords):
    articles = []

    for result in results:
        article_id = result.get("id", "")
        title = result.get("title", "")
        author = result.get("authorString", "")
        source = result.get("source", "")
        date = result.get("firstPublicationDate", "")
        abstract = result.get("abstractText", "")
        doi = normalize_doi(result.get("doi"))
        info = result.get("journalInfo")
        journal = info.get("journal") if isinstance(info, dict) else None
        if not isinstance(journal, dict):
            journal = {}
        title_field = journal.get("title")
        issn = journal.get("issn") or journal.get("essn")

        if source == "MED":
            link = f"https://pubmed.ncbi.nlm.nih.gov/{article_id}/"
        elif source == "PMC":
            link = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{article_id}/"
        elif doi:
            link = "https://doi.org/" + quote(doi, safe="/:();")
        else:
            link = ""

        metadata = result.get("pubTypeList")
        types = metadata.get("pubType") if isinstance(metadata, dict) else None
        articles.append({
            "publication_types": types if isinstance(types, (list, str)) else (),
            "title": title,
            "author": author,
            "source": source,
            "provider": "EuropePMC",
            "journal": title_field.strip() if isinstance(title_field, str) else None,
            "issn": issn.strip() if isinstance(issn, str) else None,
            "date": date,
            "abstract": abstract,
            "link": link,
            "doi": doi,
            "keyword": keywords,
        })

    return articles

# search papers from the last N days using Europe PMC API
def search_epmc(keywords, authors, days):
    query = build_epmc_query(keywords, authors, days)
    results = fetch_epmc_results(query)
    return parse_epmc_results(results, keywords)


# Europe PMC indexes these titles by print ISSN or, for online-only journals, eISSN.
JOURNALS = {
    "Nature": "0028-0836",
    "Nature Communications": "2041-1723",
    "Nature Methods": "1548-7091",
}


def _journal_page(params):
    for attempt in range(2):
        try:
            response = requests.get(EPMC_API_URL, params=params, timeout=(5, 20))
            if attempt or response.status_code not in (502, 503, 504) or "Retry-After" in response.headers:
                response.raise_for_status()
                return response.json()
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
        time.sleep(1)


def search_journal(journal, keywords, authors, days, limit, *, accept=None, on_failure=None):
    """Search one journal. Bound pagination even when the API repeats a cursor."""
    if journal not in JOURNALS or limit <= 0:
        return []
    issn = JOURNALS[journal]
    terms = build_epmc_query(keywords, authors, days, include_indexed=True)
    query = f"({terms}) AND ISSN:{issn}"
    cursor = "*"
    seen = set()
    articles = []
    for _ in range(5):
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
        params = {"query": query, "format": "json", "resultType": "core",
                  "pageSize": min(100, max(10, limit)), "cursorMark": cursor}
        try:
            data = _journal_page(params)
            rows = data["resultList"]["result"]
            if not isinstance(rows, list):
                raise ValueError
        except (requests.RequestException, KeyError, TypeError, ValueError):
            if on_failure:
                on_failure()
            print(f"Europe PMC unavailable for {journal}. Keeping other results.")
            break
        for result in rows:
            if not isinstance(result, dict):
                continue
            info = result.get("journalInfo")
            item = info.get("journal") if isinstance(info, dict) else None
            if not isinstance(item, dict) or issn not in (item.get("issn"), item.get("essn")):
                continue
            if not all(isinstance(result.get(k), str) and result[k].strip()
                       for k in ("title", "abstractText", "firstPublicationDate")):
                continue
            if result.get("authorString") is not None and not isinstance(result["authorString"], str):
                continue
            identifier = result.get("id")
            if not isinstance(identifier, str) or not identifier.strip():
                continue
            try:
                published = date.fromisoformat(result["firstPublicationDate"])
            except ValueError:
                continue
            if published > datetime.today().date():
                continue
            article, = parse_epmc_results([result], keywords)
            article["date"] = published.isoformat()
            if not article["link"]:
                continue
            if any(a["link"] == article["link"] or
                   (a["doi"] == article["doi"] if a["doi"] and article["doi"]
                    else a["title"] == article["title"]) for a in articles):
                continue
            article.update(journal=journal, issn=issn, source="EuropePMC",
                           author=article["author"] or "")
            if accept is not None and not accept(article):
                continue
            articles.append(article)
            if len(articles) >= limit:
                return articles
        cursor = data.get("nextCursorMark")
        if not rows or not isinstance(cursor, str):
            break
    return articles
