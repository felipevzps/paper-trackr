from paper_trackr.core.identifiers import normalize_doi
import requests
from paper_trackr.core.search_response import result_list
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"

# build query for the last N days
def build_pubmed_query(keywords, authors, days):
    today = datetime.today()
    days_ago = today - timedelta(days)

    # format date in the pubmed format 
    start_date = days_ago.strftime("%Y/%m/%d")
    end_date = today.strftime("%Y/%m/%d")
    
    # create query with keyword and author fields
    keyword_query = " AND ".join(keywords)
    author_query = " AND ".join([f"{author}[AU]" for author in authors])

    full_query_parts = []
    if keyword_query:
        full_query_parts.append(keyword_query)
    if author_query:
        full_query_parts.append(author_query)
    
    # filter date using PDAT (published date)
    full_query_parts.append(f'("{start_date}"[PDAT] : "{end_date}"[PDAT])')
    return " AND ".join(full_query_parts)

# fetch entrez API using esearch
def fetch_pubmed_results(full_query, retmax=10):
    params = {
        "db": "pubmed",
        "term": full_query,
        "retmode": "json",
        "retmax": retmax
    }
    response = requests.get(ESEARCH_URL, params=params, timeout=20)
    response.raise_for_status()
    return result_list(response, "esearchresult", "idlist", str)

# fetch papers metadata using efetch
def fetch_pubmed_metadata(results):
    params = {
        "db": "pubmed",
        "id": ",".join(results),
        "retmode": "xml"
    }
    response = requests.get(EFETCH_URL, params=params, timeout=20)
    response.raise_for_status()
    try:
        return ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise requests.RequestException("Invalid PubMed XML", response=response) from exc

def _article_doi(article):
    # Restrict the search to this article, excluding IDs in its references.
    for path in ("./PubmedData/ArticleIdList/ArticleId[@IdType='doi']",
                 "./MedlineCitation/Article/ELocationID[@EIdType='doi']"):
        for node in article.findall(path):
            if node.get("ValidYN") != "N" and (doi := normalize_doi(node.text)):
                return doi
    return None


# parse entrez API results and extract paper abstract and link
def parse_pubmed_results(root, keywords):
    articles = []
    for article in root.findall(".//PubmedArticle"):
        title = article.findtext(".//ArticleTitle", default="")
        abstract = article.findtext(".//Abstract/AbstractText", default="")
        pmid = article.findtext(".//PMID", default="")

        # get published date (YYYY-MM-DD)
        pub_date_elem = article.find(".//Article/ArticleDate")
        if pub_date_elem is None:
            continue # skip paper if no date

        year = pub_date_elem.findtext("Year", default="")
        month = pub_date_elem.findtext("Month", default="")
        day = pub_date_elem.findtext("Day", default="")
        
        date = "-".join(filter(None, [year, month, day if month else ""])) if year else ""
        if not date: 
            continue # skip paper if date is incomplete

        authors = [] 
        for author in article.findall(".//AuthorList/Author"):
            first = author.findtext("ForeName", default="")
            last = author.findtext("LastName", default="")
            full_name = f"{first} {last}".strip()
            if full_name:
                authors.append(full_name)
        
        articles.append({
            "title": title,
            "doi": _article_doi(article),
            "author": ", ".join(authors),
            "source": "PubMed",
            "publication_types": [node.text for node in article.findall(
                "./MedlineCitation/Article/PublicationTypeList/PublicationType")],
            "journal": article.findtext("./MedlineCitation/Article/Journal/Title"),
            "issn": article.findtext("./MedlineCitation/Article/Journal/ISSN"),
            "date": date, 
            "abstract": abstract,
            "link": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "keyword": keywords,
        })
    return articles

# search papers from the last N days using entrez API
def search_pubmed(keywords, authors, days):
    query = build_pubmed_query(keywords, authors, days)
    results = fetch_pubmed_results(query)

    if not results:
        return []

    xml_root = fetch_pubmed_metadata(results)
    return parse_pubmed_results(xml_root, keywords)
