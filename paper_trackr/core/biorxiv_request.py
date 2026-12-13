from paper_trackr.core.identifiers import normalize_doi
import feedparser
import requests
from io import BytesIO

# bioRxiv return feeds for the most recent 30 papers across subject categories, so I don't have to filter by the last 30 days: https://www.biorxiv.org/alertsrss

# build query
def build_biorxiv_query(keywords):
    subject = "+".join([kw.replace(" ", "_") for kw in keywords])
    return f"http://connect.biorxiv.org/biorxiv_xml.php?subject={subject}"

# fetch bioRxiv results
def fetch_biorxiv_results(url):
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    feed = feedparser.parse(BytesIO(response.content))
    if not feed.entries and (feed.bozo or not feed.version):
        raise requests.RequestException("Invalid RSS feed", response=response)
    return feed

# parse bioRxiv results
def parse_biorxiv_results(feed, authors, keywords):
    articles = []

    for entry in feed.entries:
        title = entry.get("title", "")
        author = entry.get("author", "")
        date = entry.get("date", "")
        abstract = entry.get("description", "")
        link = entry.get("link", "")

        author_match = not authors or any(a.lower() in author.lower() for a in authors)

        if author_match:
            articles.append({
                "title": title,
                "author":  author,
                "source": "bioRxiv",
                "date": date,
                "abstract": abstract,
                "link": link,
                "doi": normalize_doi(entry.get("doi")) or normalize_doi(link),
                "keyword": keywords,
            })

    return articles

# search papers from the last 30 days using bioRxiv RSS
def search_biorxiv(keywords, authors):
    url = build_biorxiv_query(keywords)
    feed = fetch_biorxiv_results(url)
    return parse_biorxiv_results(feed, authors, keywords)
